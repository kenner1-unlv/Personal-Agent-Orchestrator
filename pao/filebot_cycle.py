"""One finite filing pass after authenticated intake; no scheduler or model authority.

The caller owns the fixed export/intake route and standing Darco grant. This coordinator
never advances the legacy reviewed-mail boundary. Every uncertain POST is reconciled by
remote bytes only, including across restart. Runtime reports use the existing outbox.
"""

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from pao.corpus import CorpusInventory, checked_file, safe_name
from pao.export_store import private_root
from pao.filebot_contracts import WorkflowError, fingerprint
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


def _material(queue, candidate, inventory):
    """Only paths in the current complete-marker/hash-verified intake may supply bytes."""
    root = private_root(Path(inventory.source_root))
    origins = {row["source_path"] for row in queue.origins(candidate["id"])}
    for item in inventory.files:
        if item.sha256 != candidate["source_sha"] or not item.name.startswith("attachment-"):
            continue
        if str(root / item.relative) not in origins:
            continue
        if item.size > MAX_BYTES:
            raise WorkflowError("filebot_attachment_requires_review")
        return item.name, checked_file(root, item, materialize=True)
    raise WorkflowError("filebot_original_not_in_current_intake")


def _report(queue, transition, notify):
    """Attempt the SAME existing-outbox key on every retry, even after a crash.

    No local 'sent' flag: enqueue is idempotent; sending/uncertain must stay uncertain.
    """
    if transition["state"] != "waiting_trello":
        return
    notify(
        "pao-filebot-summary:" + fingerprint([queue.scope, transition["transition_id"]]),
        "Mail intake is safe. Trello access is unavailable; filing candidates are retained "
        "and will be checked against existing attachments when access returns.",
    )


def run_cycle(
    *,
    queue,
    control_root,
    intake,
    trello,
    planner,
    commit,
    existing_card,
    planning_binding,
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
        discovered = queue.discover(received.inventory)
        if time.monotonic() >= deadline:
            return {"code": "filebot_deadline", "intake_verified": True, "counts": queue.counts()}
        catalog = trello.catalog()
        if catalog.state != TrelloState.READY:
            transition = queue.access(False)
            _report(queue, transition, notify)
            return {
                "code": "filebot_waiting_trello",
                "discovered": discovered,
                "counts": queue.counts(),
                "intake_verified": True,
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
                queue.scope,
                planning_binding,
                [card.model_dump(mode="json") for card in sorted(cards, key=lambda c: c.id)],
            ]
        )
        processed = 0
        for candidate in queue.pending(limit=limit):
            if time.monotonic() >= deadline:
                break
            try:
                name, data = _material(queue, candidate, received.inventory)
            except (WorkflowError, OSError, ValueError):
                # An uncertain write still needs reconciliation, never change it to retryable.
                if candidate["status"] != "upload_uncertain":
                    queue.classify(candidate["id"], "source_review", hold=True)
                continue
            if hashlib.sha256(data).hexdigest() != candidate["source_sha"]:
                raise WorkflowError("filebot_material_hash_invalid")
            historical_card = existing_card(candidate["source_sha"])
            if time.monotonic() >= deadline:
                break
            if historical_card and candidate["status"] != "upload_uncertain":
                if historical_card not in accepted_ids:
                    queue.classify(candidate["id"], "legacy_destination_review", hold=True)
                    continue
                queue.classify(candidate["id"], "legacy_duplicate_reference", historical_card)
                candidate["proposed_card"] = historical_card
                proof = trello.verify_upload(historical_card, data, candidate["source_sha"])
                proposal = None
                if proof.state == TrelloState.ABSENT:
                    queue.classify(candidate["id"], "legacy_remote_missing_review", hold=True)
                    continue
            elif candidate["status"] == "upload_uncertain":
                if candidate["proposed_card"] not in accepted_ids:
                    continue
                proof = trello.verify_upload(
                    candidate["proposed_card"], data, candidate["source_sha"]
                )
                proposal = None
            else:
                if candidate["proposal_json"]:
                    if candidate["plan_binding"] != plan_scope:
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
                )
                queue.classify(
                    candidate["id"],
                    proposal.classification,
                    proposal.target_card_id,
                    hold=hold,
                    filename=proposal.filename,
                    proposal_json=proposal.model_dump_json(),
                    plan_binding=plan_scope,
                )
                if hold:
                    continue
                candidate["proposed_card"] = proposal.target_card_id
                candidate["proposed_filename"] = proposal.filename
                if time.monotonic() >= deadline:
                    break
                proof = trello.verify_upload(proposal.target_card_id, data, candidate["source_sha"])
                if proof.state == TrelloState.ABSENT and upload_enabled:
                    if time.monotonic() >= deadline:
                        break
                    candidate["attempt_id"] = queue.begin_upload(candidate["id"])
                    # Intent was committed BEFORE POST; even a thrown exception stays uncertain.
                    candidate["status"] = "upload_uncertain"
                    proof = trello.upload(
                        proposal.target_card_id, proposal.filename, data, candidate["source_sha"]
                    )
            if proof.state in {TrelloState.AUTH_REQUIRED, TrelloState.DENIED}:
                transition = queue.access(False)
                _report(queue, transition, notify)
                break
            if proof.state != TrelloState.VERIFIED:
                continue  # ABSENT after an uncertain attempt is NOT permission to POST again.
            if proof.sha256 != candidate["source_sha"] or not proof.attachment_id:
                raise WorkflowError("filebot_remote_proof_invalid")
            if commit(candidate, proposal, proof, queue.origins(candidate["id"])) is not True:
                break  # ledger/index recovery must finish before marking candidate done.
            queue.verified(
                candidate["id"],
                proof.attachment_id,
                proof.sha256,
                candidate["proposed_card"],
                attempt=candidate["attempt_id"],
                duplicate=not proof.posted,
            )
            processed += 1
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
            "code": "filebot_pass_finished",
            "intake_verified": True,
            "discovered": discovered,
            "verified": processed,
            "counts": counts,
            "all_caught_up": pending == 0,
        }
