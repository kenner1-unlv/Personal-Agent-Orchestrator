"""Finite synthetic retrieval oracle. Aggregate scores are not model answer quality.

Calibration and held-out questions are fixed before scoring. Original fact offsets,
not shared parent IDs or source-word overlap, establish relevant evidence.
"""

import hashlib
import time
from dataclasses import dataclass

from pao.context import ContextProfile
from pao.retrieval import _hit, build_packet

FIXTURE_VERSION = "hybrid-natural-questions-v1"


class HybridEvaluationError(ValueError):
    """Public fixed codes only, never source text, queries or reader exceptions."""


@dataclass(frozen=True)
class SyntheticDocument:
    message_id: str
    body: str
    label: str


@dataclass(frozen=True)
class SyntheticCase:
    case_id: str
    split: str
    question: str
    message_id: str | None
    required_spans: tuple[tuple[int, int], ...]
    answer_aliases: tuple[str, ...]


# Each tuple is label, qualified original fact, natural question, answer aliases.
# Labels/opaque IDs never appear in questions; these are fictional business records.
_ROWS = (
    (
        "missed-sailing",
        "The glass bottles missed the vessel departure. Arrival moved to 18 June, not 11 June.",
        "Why are the empty containers for the bottling line arriving a week later?",
        ("missed the vessel", "18 June"),
    ),
    (
        "damaged-cartons",
        "Rain soaked the outer cartons at the dock. Replace the paper cases before dispatch.",
        "What needs replacing after water got into the shipment's outside wrapping?",
        ("outer cartons", "before dispatch"),
    ),
    (
        "cap-colour",
        "The charcoal closure sample is approved. The silver closure was rejected because it reflects glare.",
        "Which darker lid option passed review, and what happened to the shiny alternative?",
        ("charcoal", "silver", "rejected"),
    ),
    (
        "customs-hold",
        "Customs will release the pallet only after receiving the corrected country-of-origin certificate.",
        "Which missing paperwork is preventing the border officials from letting the goods go?",
        ("corrected", "country-of-origin certificate"),
    ),
    (
        "lead-time",
        "The small print shop needs nine working days after artwork approval; weekends are excluded.",
        "How long after signing off the design should we allow the local printer, excluding days off?",
        ("nine working days", "artwork approval"),
    ),
    (
        "deposit",
        "The mould maker requires a 30 percent deposit before cutting metal. The balance is due after inspection.",
        "What upfront fraction starts fabrication of the new tooling, and when do we settle the rest?",
        ("30 percent", "after inspection"),
    ),
    (
        "temperature",
        "Keep the adhesive rolls between 16 and 22 degrees Celsius. Do not freeze them.",
        "What storage conditions protect the sticky label material during the winter?",
        ("16 and 22", "Do not freeze"),
    ),
    (
        "pickup-location",
        "Collect the finished wooden dividers at the east loading bay, not the office entrance.",
        "Where should the driver go for the completed timber separators rather than reception?",
        ("east loading bay", "not the office entrance"),
    ),
    (
        "label-proof",
        "The wraparound label proof is on hold until the ingredients panel uses the revised wording.",
        "Why can't the artwork around the bottle be signed off yet?",
        ("on hold", "ingredients panel", "revised wording"),
    ),
    (
        "split-delivery",
        "Send the first 400 gift boxes by road this Friday. The remaining 600 travel next Tuesday.",
        "How is the presentation-box order being divided between the two truck departures?",
        ("400", "Friday", "600", "Tuesday"),
    ),
    (
        "pallet-weight",
        "The warehouse lift cannot accept a loaded pallet above 720 kilograms, including the wooden base.",
        "What is the heaviest unit load the receiving equipment can safely handle, with its platform?",
        ("720 kilograms", "including the wooden base"),
    ),
    (
        "supplier-credit",
        "Willow Forge issued a credit for 18 cracked jars. Replacement stock is not being shipped.",
        "Are the broken wide-mouth vessels being replaced, or are we getting money back?",
        ("credit", "18", "not being shipped"),
    ),
    (
        "foam-alternative",
        "Use recycled fibre pads instead of foam inserts for the tasting kit. The change passed the drop test.",
        "What sustainable cushioning can replace the plastic supports in the sample pack?",
        ("recycled fibre pads", "passed the drop test"),
    ),
    (
        "holiday-closure",
        "The ceramic workshop is closed from 24 December through 3 January. Production restarts on 4 January.",
        "When can the pottery team start making items again after the year-end break?",
        ("4 January",),
    ),
    (
        "freight-correction",
        "Correction: freight is GBP 145 per crate, not the earlier GBP 120 quote. Packing is included.",
        "What is the revised charge to move each wooden shipping unit, and does that include preparation?",
        ("GBP 145 per crate", "Packing is included"),
    ),
    (
        "barcode-rejection",
        "The matte sleeve passed scanning. The glossy sleeve failed because the barcode contrast was too low.",
        "Why did the reflective outer cover fail the checkout reader while the dull finish worked?",
        ("barcode contrast", "too low", "matte"),
    ),
    (
        "sample-return",
        "Return the borrowed display stand within ten calendar days of the exhibition ending.",
        "How soon after the trade show must we give back the loaned counter fixture?",
        ("ten calendar days", "exhibition ending"),
    ),
    (
        "sterilisation",
        "The reusable funnels require steam sterilisation before filling. A water rinse alone is insufficient.",
        "Is simply washing the transfer cones enough before putting liquid through them again?",
        ("steam sterilisation", "insufficient"),
    ),
    (
        "wood-treatment",
        "The export skids must carry a valid heat-treatment mark. Untreated timber is prohibited.",
        "What compliance marking is needed on the wooden transport bases going overseas?",
        ("heat-treatment mark", "Untreated timber is prohibited"),
    ),
    (
        "seal-strength",
        "The pouch heat seal needs a minimum pull strength of 24 newtons. Appearance alone is not acceptance.",
        "How strong must the flexible bag seam be, rather than merely looking closed?",
        ("24 newtons", "Appearance alone is not acceptance"),
    ),
    (
        "payment-extension",
        "Cedar Packaging extended the balance deadline to 12 August without a late fee; the deposit is unchanged.",
        "When is the remaining carton bill now payable, and is there a penalty for the extension?",
        ("12 August", "without a late fee", "deposit is unchanged"),
    ),
    (
        "delivery-appointment",
        "The distribution centre requires a booking at least 48 hours before a lorry arrives.",
        "How far ahead must we reserve a receiving slot for the heavy goods vehicle?",
        ("48 hours", "before"),
    ),
    (
        "ink-rub",
        "Allow the printed tins to cure for 36 hours before stacking. Early contact caused ink transfer.",
        "How long should the decorated metal containers rest so their surfaces don't smear onto each other?",
        ("36 hours", "before stacking"),
    ),
    (
        "tape-substitution",
        "Use paper-reinforced tape on the recycled cases. Clear plastic tape was not approved.",
        "Which closure strip is allowed on the reclaimed shipping boxes, instead of the transparent kind?",
        ("paper-reinforced tape", "not approved"),
    ),
    (
        "air-expedite",
        "Only the urgent silicone gaskets may travel by air. The ordinary rubber rings stay on the sea shipment.",
        "Which seals are eligible for the faster flight, and which ones must continue by boat?",
        ("silicone gaskets", "rubber rings", "sea shipment"),
    ),
    (
        "invoice-currency",
        "The woven carrying straps are priced in euros, not dollars: EUR 2.80 each excluding tax.",
        "In what currency and at what unit price are the fabric handles being billed before tax?",
        ("EUR 2.80", "excluding tax"),
    ),
    (
        "humidity",
        "Store the cork stoppers below 65 percent relative humidity to prevent mould during the summer.",
        "What moisture ceiling keeps the natural bottle plugs from developing fungal growth in warm months?",
        ("below 65 percent", "relative humidity"),
    ),
    (
        "revised-quantity",
        "The folding-tray order was reduced from 900 to 750 units. Do not manufacture the cancelled 150.",
        "How many collapsible serving holders should the factory actually make after the reduction?",
        ("750", "cancelled 150"),
    ),
    (
        "inspection-owner",
        "The buyer's quality team must inspect the embossed plaques before the supplier releases them.",
        "Who has to check the raised-letter nameplates before the vendor can let them leave?",
        ("buyer's quality team", "before"),
    ),
    (
        "container-vent",
        "Leave the transit container vents open for the dried botanical sachets; trapped condensation spoils the leaves.",
        "Why should the herb packets have airflow during transport rather than a sealed cargo enclosure?",
        ("vents open", "condensation", "spoils"),
    ),
    (
        "mould-repair",
        "The neck-ring tool needs polishing, not replacement. Scratches are superficial and the dimensions remain correct.",
        "Does the scratched tooling for the bottle opening need rebuilding, or is surface work enough?",
        ("polishing", "not replacement", "dimensions remain correct"),
    ),
    (
        "sample-charge",
        "The laser-cut sample rack is free if the production order exceeds 200 units; otherwise it costs GBP 45.",
        "Under what order-size condition is the prototype shelf waived, and what do we pay if we don't qualify?",
        ("exceeds 200", "GBP 45"),
    ),
    (
        "stacking-rule",
        "Stack the filled tasting cartons no more than four layers high. Empty cartons may be stacked eight high.",
        "How many tiers are safe for the packed sample boxes compared with unused ones?",
        ("four", "Empty", "eight"),
    ),
    (
        "delivery-rejection",
        "Reject the glass shipment if the tamper bands are broken, even when the bottles appear intact.",
        "Should undamaged-looking containers be accepted when their security strips have been opened?",
        ("Reject", "tamper bands", "even"),
    ),
    (
        "recycled-content",
        "The supplier certifies 70 percent post-consumer fibre in the new sleeves. This is not a recyclability guarantee.",
        "How much previously used material is in the new paper wraps, and what environmental claim is not being made?",
        ("70 percent", "post-consumer", "not a recyclability guarantee"),
    ),
    (
        "weekend-contact",
        "For Saturday unloading emergencies contact the duty warehouse supervisor, not the weekday sales desk.",
        "Who handles a weekend problem getting cargo off the truck when the normal commercial office is closed?",
        ("duty warehouse supervisor", "not the weekday sales desk"),
    ),
)


def _identity(label):
    return hashlib.sha256((FIXTURE_VERSION + ":" + label).encode()).hexdigest()


def synthetic_documents():
    documents = []
    for index, (label, fact, _, _) in enumerate(_ROWS):
        # First fact sits beyond the legacy 64k prefix; all other files retain a
        # harmless prefix so a correct parent with the wrong chunk is not success.
        prefix = "Synthetic archived discussion. No commercial fact is asserted in this line.\n"
        body = prefix * (1000 if index == 0 else 4) + fact + "\nEnd of synthetic correspondence."
        documents.append(SyntheticDocument(_identity(label), body, label))
    return tuple(documents)


def synthetic_cases():
    documents = synthetic_documents()
    cases = []
    for index, ((label, fact, question, aliases), document) in enumerate(
        zip(_ROWS, documents, strict=True)
    ):
        start = document.body.index(fact)
        cases.append(
            SyntheticCase(
                _identity("case:" + label),
                "calibration" if index < 24 else "heldout",
                question,
                document.message_id,
                ((start, start + len(fact)),),
                aliases,
            )
        )
    for index, question in enumerate(
        (
            "Which insurer covers loss of the delivery trucks?",
            "What is the annual electricity consumption of the cold room?",
            "Who signed the lease for the coastal warehouse?",
            "What interest rate applies to the equipment loan?",
            "Which laboratory certified the drinking water supply?",
            "How much commission does the regional distributor receive?",
        )
    ):
        cases.append(SyntheticCase(_identity(f"absent:{index}"), "absent", question, None, (), ()))
    return tuple(cases)


def _validated_hits(hits, documents):
    if not isinstance(hits, (list, tuple)) or len(hits) > 8:
        raise HybridEvaluationError("hybrid_eval_hits_invalid")
    result = []
    for hit in hits:
        try:
            item = _hit(hit)
            document = documents[item["message_id"]]
            expected_sha = hashlib.sha256(document.body.encode()).hexdigest()
            if (
                item["body_sha256"] != expected_sha
                or item["source"]["size"] != len(document.body.encode())
                or document.body[item["start"] : item["end"]] != item["text"]
            ):
                raise ValueError("source")
        except (ValueError, TypeError, KeyError, AttributeError):
            raise HybridEvaluationError("hybrid_eval_foreign_or_invalid_evidence") from None
        result.append(item)
    return result


def _score(case, hits):
    if case.message_id is None:
        return {"split": "absent", "nonempty": bool(hits)}
    covered = [False] * len(case.required_spans)
    first = 0
    for rank, hit in enumerate(hits, 1):
        if hit["message_id"] != case.message_id:
            continue
        for index, (start, end) in enumerate(case.required_spans):
            if hit["start"] <= start and hit["end"] >= end:
                covered[index] = True
                first = first or rank
    return {
        "split": case.split,
        "recall": sum(covered) / len(covered),
        "hit": bool(first),
        "reciprocal_rank": 1 / first if first else 0.0,
    }


def _aggregate(rows):
    answerable = [row for row in rows if row["split"] != "absent"]
    absent = [row for row in rows if row["split"] == "absent"]
    count = len(answerable)
    return {
        "answerable_cases": count,
        "absent_cases": len(absent),
        "recall_at_8": sum(row["recall"] for row in answerable) / count if count else None,
        "hit_at_8": sum(row["hit"] for row in answerable) / count if count else None,
        "mrr_at_8": sum(row["reciprocal_rank"] for row in answerable) / count if count else None,
        "packet_recall": sum(row["packet_recall"] for row in answerable) / count if count else None,
        "absent_nonempty_rate": sum(row["nonempty"] for row in absent) / len(absent)
        if absent
        else None,
        "absent_packet_nonempty_rate": sum(row["packet_nonempty"] for row in absent) / len(absent)
        if absent
        else None,
    }


def run_retrieval_evaluation(
    lexical_reader, hybrid_reader, *, simulated_embeddings=True, deadline_seconds=1200
):
    """At most 84 reader calls, no generation, retries, question/response reporting.

    Reader operations must themselves have bounded deadlines. This outer deadline
    prevents admission of another call after its finite evaluation budget expires.
    No foreign evidence is accepted even as an irrelevant distractor.
    """
    if (
        type(simulated_embeddings) is not bool
        or type(deadline_seconds) is not int
        or not 1 <= deadline_seconds <= 3600
    ):
        raise HybridEvaluationError("hybrid_eval_settings_invalid")
    documents = {document.message_id: document for document in synthetic_documents()}
    packet_profile = ContextProfile(
        context_tokens=16384, max_output_tokens=2048, safety_margin_tokens=512
    )
    deadline = time.monotonic() + deadline_seconds
    scored = {"lexical": [], "hybrid": []}
    for case in synthetic_cases():
        for name, reader in (("lexical", lexical_reader), ("hybrid", hybrid_reader)):
            if time.monotonic() >= deadline:
                raise HybridEvaluationError("hybrid_eval_deadline")
            try:
                snapshot, hits = reader.search(case.question, limit=8)
                if (
                    not isinstance(snapshot, str)
                    or len(snapshot) != 64
                    or any(char not in "abcdef0123456789" for char in snapshot)
                ):
                    raise ValueError("snapshot")
            except Exception:  # noqa: BLE001 -- reader errors may contain private connection/input data.
                raise HybridEvaluationError("hybrid_eval_reader_failed") from None
            if time.monotonic() >= deadline:
                raise HybridEvaluationError("hybrid_eval_deadline")
            validated = _validated_hits(hits, documents)
            row = _score(case, validated)
            packet = build_packet(case.question, validated, packet_profile, max_passages=4)
            packet_score = _score(case, packet.citations)
            if case.message_id is None:
                row["packet_nonempty"] = packet_score["nonempty"]
            else:
                row["packet_recall"] = packet_score["recall"]
            scored[name].append(row)
    if time.monotonic() >= deadline:
        raise HybridEvaluationError("hybrid_eval_deadline")
    result = {
        "fixture_version": FIXTURE_VERSION,
        "simulated_embeddings": simulated_embeddings,
        "actual_model_quality": "not_measured",
        "packet_context_tokens": 16384,
        "packet_max_passages": 4,
    }
    for name, rows in scored.items():
        result[name] = {"overall": _aggregate(rows)}
        for split in ("calibration", "heldout", "absent"):
            result[name][split] = _aggregate([row for row in rows if row["split"] == split])
    return result
