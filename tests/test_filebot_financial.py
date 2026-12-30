"""Filing only: no live mail, credentials, vendors, uploads or accounting actions."""

import hashlib
import json

import pytest

from pao.filebot_financial import FilingIdentity, SupplierRoute, identify, new_reference

ROUTES = (
    SupplierRoute(supplier="Example Glass", card_id="abc"),
    SupplierRoute(supplier="Example Caps", card_id="def"),
)


def check(text, kind="invoice", routes=ROUTES, card="abc", name="source.txt"):
    raw = text.encode()
    return identify(routes, card, kind, raw, name, hashlib.sha256(raw).hexdigest())


@pytest.mark.parametrize(
    "kind,label",
    [
        ("invoice", "Invoice No."),
        ("purchase_order", "PO #"),
        ("receipt", "Receipt:"),
        ("statement", "Statement number"),
    ],
)
def test_explicit_supplier_and_reference(kind, label):
    assert check("Example Glass\n" + label + " INV-1234", kind) == FilingIdentity(
        "Example Glass", "INV-1234"
    )


@pytest.mark.parametrize(
    "extra",
    [
        "\nDraft",
        "\nPlease approve",
        "\nREVISED",
        "\nRev 2",
        "\nExample Caps",
        "\nInvoice: 999",
        "\nInvoice # TBD",
        "\ncredit memo",
        "\nCancelled",
    ],
)
def test_conflicts_and_risk_remain_held(extra):
    assert check("Example Glass\nInvoice: 1001" + extra) is None


def test_no_inference_of_authority_from_text_or_filename():
    text = "Example Glass\nInvoice: 1001"
    assert check(text, routes=()) is None
    assert check(text, card="def") is None
    assert check(text, name="1001_rev2.txt") is None
    assert check("Invoice: 1001", name="Example Glass.txt") is None
    assert check("Example Glass", name="Invoice 1001.txt") is None
    assert check("Ship to Example Glass\nInvoice: 1001") is None
    assert check("Vendor: Example Glass\nInvoice: 1001") is not None
    assert check(text, kind="business_document") is None
    assert identify(ROUTES, "abc", "invoice", text.encode(), "file.txt", "0" * 64) is None


@pytest.mark.parametrize(
    "ref,allowed",
    [("Invoice INV 101", False), ("INV-101", False), ("unknown", False), ("INV-102", True)],
)
def test_ledger_history_is_read_only_and_ambiguity_blocks(tmp_path, ref, allowed):
    path = tmp_path / "ledger.json"
    sha = "a" * 64
    raw = json.dumps(
        {
            "bySha256": {
                sha: {
                    "sha256": sha,
                    "supplier": "Example Glass",
                    "cardId": "abc",
                    "attachmentId": "remote",
                    "reference": ref,
                }
            },
            "observedRemoteAttachments": {},
        }
    ).encode()
    path.write_bytes(raw)
    path.chmod(0o600)
    identity = FilingIdentity("Example Glass", "INV-101")
    assert new_reference(path, identity, "abc", "b" * 64) is allowed
    assert not new_reference(path, identity, "abc", sha)
    assert path.read_bytes() == raw
