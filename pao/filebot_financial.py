"""Narrow operator-enrolled financial *filing* checks. No accounting or payment actions."""

import hashlib
import re
import unicodedata
from dataclasses import dataclass

from pydantic import Field

from pao.export_gate import ExportContract
from pao.filebot_planner import extract_attachment_text
from pao.filebot_verified_commit import _legacy_identity, _read_ledger


class SupplierRoute(ExportContract):
    card_id: str = Field(pattern=r"^[a-zA-Z0-9]{1,64}$")
    supplier: str = Field(min_length=4, max_length=120)


@dataclass(frozen=True)
class FilingIdentity:
    supplier: str
    reference: str


_LABELS = {
    "invoice": r"(?:invoice|inv\.?)",
    "purchase_order": r"(?:purchase\s+order|p\.?o\.?)",
    "receipt": r"receipt",
    "statement": r"statement",
}
_RISK = re.compile(
    r"\b(?:rev(?:ision|ised)?\s*\d*|correct(?:ion|ed)|amend(?:ed|ment)|replac(?:ed|ement)|"
    r"supersed\w*|updated|void(?:ed)?|cancel(?:led|ed)?|credit memo|pro[ -]?forma|"
    r"approval required|please approve|draft|conflict\w*)\b",
    re.IGNORECASE,
)


def _words(text):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def _key(value):
    return _words(value).replace(" ", "")


def identify(routes, card, kind, data, filename, sha):
    """Only explicit, unique reference lines in the verified original count."""
    label = _LABELS.get(kind)
    if not label or not routes or hashlib.sha256(data).hexdigest() != sha:
        return None
    text = unicodedata.normalize("NFKC", extract_attachment_text(data, filename)).replace(
        "\r\n", "\n"
    )
    if _RISK.search((filename + "\n" + text).replace("_", " ")):
        return None
    # Mentions in notes or shipping instructions alone are not a supplier binding.
    lines = {_words(line) for line in text.splitlines()}
    words = " " + _words(text) + " "
    matches = [
        route
        for route in routes
        if len(_key(route.supplier)) >= 4 and " " + _words(route.supplier) + " " in words
    ]
    if len(matches) != 1 or matches[0].card_id != card:
        return None
    supplier = _words(matches[0].supplier)
    if not any(prefix + supplier in lines for prefix in ("", "supplier ", "vendor ", "from ")):
        return None
    pattern = rf"^[ \t]*{label}[ \t]*(?:number|no\.?|#|:)[ \t]*[:#]?[ \t]*([A-Z0-9][A-Z0-9./-]{{2,47}})[ \t]*$"
    refs = set(re.findall(pattern, text, re.IGNORECASE | re.MULTILINE | re.ASCII))
    if (
        len(refs) != 1
        or len(re.findall(rf"\b{label}[ \t]*(?:number|no\.?|#|:)", text, re.IGNORECASE)) != 1
    ):
        return None
    ref = refs.pop()
    if not re.search(r"\d", ref) or len(_key(ref)) < 3 or not ref[-1].isalnum():
        return None
    return FilingIdentity(matches[0].supplier, ref)


def new_reference(path, identity, card, sha):
    """Conservative ledger comparison. A collision never means 'replace' or 'paid'."""
    _, ledger = _read_ledger(path)
    key = _key(identity.reference)
    for digest, row in ledger["bySha256"].items():
        if (
            not re.fullmatch(r"[a-f0-9]{64}", digest)
            or digest == sha
            or not isinstance(row, dict)
            or row.get("sha256") != digest
        ):
            return False
        ref = row.get("reference")
        supplier = row.get("supplier")
        if not isinstance(ref, str) or not isinstance(supplier, str):
            return False
        # Match decorated prior references too (e.g. "Invoice: INV-1042").
        if key in _key(ref) or key in _key(str(row.get("name", ""))):
            return False
        prior_card, _, _ = _legacy_identity(row.get("cardId"), row.get("attachmentId"))
        if (prior_card == card or _key(supplier) == _key(identity.supplier)) and (
            _key(ref) in {"", "unknown", "na", "none"} or _key(ref) in key
        ):
            return False
    return True
