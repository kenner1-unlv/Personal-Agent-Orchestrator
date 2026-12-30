"""One finite filing pass after authenticated intake; no scheduler or model authority.

The caller owns the fixed export/intake route and standing Darco grant. This coordinator
never advances the legacy reviewed-mail boundary. Every uncertain POST is reconciled by
remote bytes only, including across restart. Runtime reports use the existing outbox.
"""

import hashlib
import json
import time
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from pao.corpus import CorpusInventory, checked_file, safe_name
from pao.export_store import private_root
from pao.filebot_contracts import WorkflowError, fingerprint
from pao.filebot_notify_wire import REPORT_CARD_LIMIT
from pao.filebot_planner import MAX_BYTES, FilingProposal, PlannerCard
from pao.intake_models import inventory_sha
from pao.intake_worker import worker_lock
from pao.trello_client import TrelloState


@dataclass(frozen=True)
class CycleIntake:
    run_id: UUID
    inventory: CorpusInventory
    receipt: dict

    def validate(self):
        # The callback must obtain this receipt through the authenticated intake client,
        # not from delegated/model content. Incomplete/gapped receipts cannot admit filing.
        if (
            not isinstance(self.run_id, UUID)
            or self.receipt.get("code") not in {"intake_ready", "no_observed_changes"}
            or self.inventory.incomplete_messages
            or not isinstance(self.receipt.get("snapshot_sha256"), str)
            or len(self.receipt["snapshot_sha256"]) != 64
            or any(c not in "0123456789abcdef" for c in self.receipt["snapshot_sha256"])
            or self.receipt["snapshot_sha256"] != inventory_sha(self.inventory)
        ):
            raise WorkflowError("filebot_canonical_intake_required")


def _material(queue, candidate, inventory, eligible_message_ids=None):
    """Only paths in the current complete-marker/hash-verified intake may supply bytes."""
    root = private_root(Path(inventory.source_root))
    origins = {row["source_path"] for row in queue.origins(candidate["id"])}
    markers = {f.message_id: f for f in inventory.files if f.name == "complete.json"}
    material, first_name, names, unknown, examined = None, None, set(), False, 0
    for item in inventory.files:
        if eligible_message_ids is not None and item.message_id not in eligible_message_ids:
            continue
        if item.sha256 != candidate["source_sha"] or not item.name.startswith("attachment-"):
            continue
        if str(root / item.relative) not in origins:
            continue
        examined += 1
        if examined > 32:
            unknown = True
            break  # Bound duplicate-origin work; only read-only historical reconciliation remains.
        if item.size > MAX_BYTES:
            raise WorkflowError("filebot_attachment_requires_review")
        marker = markers.get(item.message_id)
        if marker is None or marker.size > 65536:
            raise WorkflowError("filebot_completion_metadata_required")
        record = json.loads(checked_file(root, marker, materialize=True).decode("utf-8-sig"))
        attachments = record.get("attachments")
        if (
            record.get("schemaVersion") != 1
            or record.get("id") != item.message_id
            or not isinstance(attachments, list)
        ):
            raise WorkflowError("filebot_completion_metadata_invalid")
        matches = [a for a in attachments if isinstance(a, dict) and a.get("file") == item.name]
        if len(matches) != 1 or matches[0].get("sha256") != item.sha256:
            raise WorkflowError("filebot_attachment_metadata_mismatch")
        original = matches[0].get("originalName")
        if original is not None:
            original = safe_name(original)
            names.add(original.casefold())
        else:
            unknown = True
        if material is None:
            first_name = original
            material = checked_file(root, item, materialize=True)
        else:
            checked_file(root, item)
    if material is not None:
        return first_name if not unknown and len(names) == 1 else None, material
    raise WorkflowError("filebot_original_not_in_current_intake")


def _report(queue, transition, notify):
    """Attempt the SAME existing-outbox key on every retry, even after a crash.

    No local 'sent' flag: enqueue is idempotent; sending/uncertain must stay uncertain.
    """
    if transition["state"] != "waiting_trello":
        return
    key = "pao-filebot-summary:" + fingerprint([queue.scope, transition["transition_id"]])
    notify(
        key,
        "Mail intake is safe. Trello access is unavailable; filing candidates are retained "
        "and will be checked against existing attachments when access returns.",
    )
    return key


def _history(queue, run_id, limit):
    rows = queue.run_results(run_id)
    cards = {}
    if len(rows) > limit:
        raise WorkflowError("filebot_run_budget_mismatch")
    for row in rows:
        card = row["card_id"]
        if card not in cards:
            cards[card] = {"card_id": card, "name": row["card_name"], "count": 0}
            if row["card_url"]:
                cards[card]["url"] = row["card_url"]
        cards[card]["count"] += 1
    if len(cards) > REPORT_CARD_LIMIT:
        raise WorkflowError("filebot_run_budget_mismatch")
    return [row["source_sha"] for row in rows], cards


def run_cycle(
    *,
    queue,
    control_root,
    intake,
    trello,
    planner,
    commit,
    existing_identity,
    planning_binding,
    financial_comparison=None,
    upload_guard=None,
    before_action=lambda: None,
    eligible_message_ids=None,
    notify,
    allowed_board_ids,
    upload_enabled=False,
    limit=25,
    seconds=600,
):
    """Dependency boundaries are deterministic adapters, never callbacks supplied by an LLM.

    intake() returns CycleIntake after the real Orin receipt; planner(bytes,name,sha,catalog)
    returns a validated FilingProposal in a fresh finite no-tools worker. commit(candidate,
    proposal,proof,origins) durably records EXISTING ledger/index, returning True only after
    both are durable. notify(key,text) enqueues into the EXISTING owner outbox, not direct send.
    """
    if (
        type(limit) is not int
        or not 1 <= limit <= 25
        or type(seconds) is not int
        or not 30 <= seconds <= 1800
        or not allowed_board_ids
        or type(upload_enabled) is not bool
        or not isinstance(planning_binding, str)
        or len(planning_binding) != 64
        or any(c not in "0123456789abcdef" for c in planning_binding)
    ):
        raise WorkflowError("filebot_cycle_bounds_invalid")
    root = private_root(Path(control_root))
    with worker_lock(root, filename=".filebot-cycle.lock"):
        deadline = time.monotonic() + seconds
        received = intake()  # ALWAYS before probing Trello, including outages.
        received.validate()
        discovered = queue.discover(received.inventory, message_ids=eligible_message_ids)
        processed_sources, report_cards = _history(queue, received.run_id, limit)
        prior_completed = len(processed_sources)
        if time.monotonic() >= deadline:
            return {"code": "filebot_deadline", "intake_verified": True, "counts": queue.counts()}
        before_action()
        catalog = trello.catalog()
        if catalog.state != TrelloState.READY:
            transition = queue.access(False)
            report_key = _report(queue, transition, notify)
            return {
                "code": "filebot_waiting_trello",
                "discovered": discovered,
                "counts": queue.counts(),
                "intake_verified": True,
                "owner_report_key": report_key,
                "source_refs": tuple(processed_sources)
                if processed_sources
                else queue.references(),
                "verified": prior_completed,
                "verified_this_pass": 0,
                "report_cards": tuple(report_cards.values()),
            }
        if any(card.board_id not in allowed_board_ids for card in catalog.cards):
            raise WorkflowError("filebot_catalog_scope_mismatch")
        transition = queue.access(True)
        cards = tuple(
            PlannerCard(
                id=card.id,
                board_id=card.board_id,
                name=card.name,
                list_id=card.list_id,
                list_name=card.list_name,
            )
            for card in catalog.cards
        )
        accepted_ids = {card.id for card in cards}
        plan_scope = fingerprint(
            [
                "verified-original-name-v2",
                queue.scope,
                planning_binding,
                [card.model_dump(mode="json") for card in sorted(cards, key=lambda c: c.id)],
            ]
        )
        processed = prior_completed
        waiting_key = None
        remaining = limit - prior_completed
        for candidate in queue.pending(limit=remaining) if remaining else ():
            if time.monotonic() >= deadline:
                break
            queue.visit(candidate["id"])
            if eligible_message_ids is not None and not any(
                origin["message_id"] in eligible_message_ids
                for origin in queue.origins(candidate["id"])
            ):
                continue  # Retain backlog; this export cannot authorize another profile's source.
            try:
                name, data = _material(queue, candidate, received.inventory, eligible_message_ids)
            except (WorkflowError, OSError, ValueError):
                # An uncertain write still needs reconciliation, never change it to retryable.
                if candidate["status"] != "upload_uncertain":
                    queue.classify(candidate["id"], "source_review", hold=True)
                continue
            if hashlib.sha256(data).hexdigest() != candidate["source_sha"]:
                raise WorkflowError("filebot_material_hash_invalid")
            historical = existing_identity(candidate["source_sha"])
            historical_card = historical[0] if historical else None
            if time.monotonic() >= deadline:
                break
            before_action()
            if historical_card:
                if historical_card not in accepted_ids:
                    if candidate["status"] != "upload_uncertain":
                        queue.classify(candidate["id"], "legacy_destination_review", hold=True)
                    continue
                if (
                    candidate["status"] == "upload_uncertain"
                    and candidate["proposed_card"] != historical_card
                ):
                    continue
                if candidate["status"] != "upload_uncertain":
                    queue.classify(candidate["id"], "legacy_duplicate_reference", historical_card)
                candidate["proposed_card"] = historical_card
                if historical_card not in report_cards and len(report_cards) >= REPORT_CARD_LIMIT:
                    continue
                proof = trello.verify_attachment(
                    historical_card, historical[1], data, candidate["source_sha"]
                )
                proposal = None
                if proof.state == TrelloState.ABSENT:
                    if candidate["status"] != "upload_uncertain":
                        queue.classify(candidate["id"], "legacy_remote_missing_review", hold=True)
                    continue
            elif candidate["status"] == "upload_uncertain":
                if candidate["proposed_card"] not in accepted_ids:
                    continue
                if (
                    candidate["proposed_card"] not in report_cards
                    and len(report_cards) >= REPORT_CARD_LIMIT
                ):
                    continue
                proof = trello.verify_upload(
                    candidate["proposed_card"], data, candidate["source_sha"]
                )
                proposal = None
            else:
                if name is None:
                    queue.classify(candidate["id"], "original_name_review", hold=True)
                    continue
                candidate_plan_scope = fingerprint([plan_scope, name])
                if candidate["proposal_json"]:
                    if candidate["plan_binding"] != candidate_plan_scope:
                        queue.classify(candidate["id"], "changed_plan_scope_review", hold=True)
                        continue
                    proposal = FilingProposal.model_validate_json(candidate["proposal_json"])
                else:
                    proposal = planner(data, name, candidate["source_sha"], cards)
                if (
                    not isinstance(proposal, FilingProposal)
                    or proposal.source_sha256 != candidate["source_sha"]
                ):
                    raise WorkflowError("filebot_proposal_invalid")
                proposal = FilingProposal.model_validate_json(proposal.model_dump_json())
                safe_name(proposal.filename)
                hold = (
                    proposal.decision != "attach"
                    or proposal.financial_revision
                    or proposal.approval_required
                    or proposal.ambiguous
                    or not proposal.company_matches_scope
                    or proposal.target_card_id not in accepted_ids
                    or proposal.classification in {"unknown", "unrelated"}
                    or (
                        (
                            proposal.financial_comparison_required
                            or proposal.classification
                            in {"invoice", "purchase_order", "statement", "receipt"}
                        )
                        and (
                            financial_comparison is None
                            or financial_comparison(candidate, proposal, data, name) is not True
                        )
                    )
                )
                queue.classify(
                    candidate["id"],
                    proposal.classification,
                    proposal.target_card_id,
                    hold=hold,
                    filename=proposal.filename,
                    proposal_json=proposal.model_dump_json(),
                    plan_binding=candidate_plan_scope,
                )
                if hold:
                    continue
                candidate["proposed_card"] = proposal.target_card_id
                candidate["proposed_filename"] = proposal.filename
                if (
                    proposal.target_card_id not in report_cards
                    and len(report_cards) >= REPORT_CARD_LIMIT
                ):
                    continue
                if time.monotonic() >= deadline:
                    break
                before_action()
                proof = trello.verify_upload(proposal.target_card_id, data, candidate["source_sha"])
                if proof.state == TrelloState.ABSENT and upload_enabled:
                    if time.monotonic() >= deadline:
                        break
                    before_action()
                    guard = upload_guard(candidate, proposal) if upload_guard else nullcontext(True)
                    with guard as permitted:
                        if permitted is not True:
                            continue  # Another writer changed the ledger; reconcile on next scan.
                        if time.monotonic() >= deadline:
                            break
                        candidate["attempt_id"] = queue.begin_upload(candidate["id"])
                        # Intent was committed BEFORE POST; even a thrown exception stays uncertain.
                        candidate["status"] = "upload_uncertain"
                        proof = trello.upload(
                            proposal.target_card_id,
                            proposal.filename,
                            data,
                            candidate["source_sha"],
                        )
            if proof.state in {TrelloState.AUTH_REQUIRED, TrelloState.DENIED}:
                transition = queue.access(False)
                waiting_key = _report(queue, transition, notify)
                break
            if proof.state != TrelloState.VERIFIED:
                continue  # ABSENT after an uncertain attempt is NOT permission to POST again.
            if proof.sha256 != candidate["source_sha"] or not proof.attachment_id:
                raise WorkflowError("filebot_remote_proof_invalid")
            if commit(candidate, proposal, proof, queue.origins(candidate["id"])) is not True:
                break  # ledger/index recovery must finish before marking candidate done.
            observed_url = getattr(proof, "card_url", None) or getattr(
                next(c for c in catalog.cards if c.id == candidate["proposed_card"]),
                "card_url",
                None,
            )
            queue.verified(
                candidate["id"],
                proof.attachment_id,
                proof.sha256,
                candidate["proposed_card"],
                attempt=candidate["attempt_id"],
                duplicate=not proof.posted,
                run_id=received.run_id,
                card_name=next(c.name for c in cards if c.id == candidate["proposed_card"])[:120],
                card_url=observed_url,
            )
            processed += 1
            processed_sources.append(candidate["source_sha"])
            card_id = candidate["proposed_card"]
            if card_id not in report_cards:
                report_cards[card_id] = {
                    "card_id": card_id,
                    "name": next(c.name for c in cards if c.id == card_id)[:120],
                    "count": 0,
                }
                if observed_url:
                    report_cards[card_id]["url"] = observed_url
            report_cards[card_id]["count"] += 1
        # No 'all caught up' assertion while held/pending/uncertain candidates exist.
        counts = queue.counts()
        pending = sum(
            counts.get(s, 0)
            for s in (
                "discovered",
                "classified",
                "waiting_trello",
                "upload_uncertain",
                "held_review",
            )
        )
        return {
            "code": "filebot_waiting_trello" if waiting_key else "filebot_pass_finished",
            "intake_verified": True,
            "discovered": discovered,
            "verified": processed,
            "verified_this_pass": processed - prior_completed,
            "counts": counts,
            "all_caught_up": pending == 0,
            "source_refs": tuple(processed_sources),
            "report_cards": tuple(report_cards.values()),
            "owner_report_key": waiting_key,
        }
