"""Synthetic metadata only; no .msg parser, private mail or live services."""

import hashlib
import json
from uuid import UUID

import pytest

from pao.email_metadata import EmailMetadata, explicit_address, normalize_marker, timestamp
from pao.knowledge import Source


def marker(**fields):
    identity = "a" * 64
    raw = json.dumps({"schemaVersion": 1, "id": identity, **fields}).encode()
    source = Source(
        filename="complete.json",
        sha256=hashlib.sha256(raw).hexdigest(),
        size=len(raw),
        archive_id=UUID(int=1),
        object_path="objects/0000",
    )
    return normalize_marker(raw, identity, source)


def test_unknown_metadata_does_not_guess_sender_or_sent_time():
    value = marker(
        sender="Riley Example", receivedUtc="2027-01-02T12:00:00Z", subject="Fictional arrival"
    )
    assert (
        value.sender_address is None and value.sent_status == "missing" and value.sent_utc is None
    )
    assert value.received_utc == "2027-01-02T12:00:00+00:00"
    assert value.subject == "Fictional arrival"


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "Riley",
        "Riley <one@example.test>, Other <two@example.test>",
        "one@example.test;two@example.test",
    ],
)
def test_no_identity_guess_from_ambiguous_display_text(value):
    assert explicit_address(value) is None


def test_explicit_address_is_distinct_from_display_name():
    assert marker(sender="Riley <Riley@example.test>").sender_address == "riley@example.test"
    assert explicit_address("riley@example.test") == "riley@example.test"


def test_received_and_sent_are_distinct_and_timezone_equivalent():
    value = marker(receivedUtc="2027-01-03T06:00:00-06:00", sentUtc="2027-01-02T12:00:00Z")
    assert value.received_utc == "2027-01-03T12:00:00+00:00"
    assert value.sent_utc == "2027-01-02T12:00:00+00:00"


@pytest.mark.parametrize("fraction", ["0", "123456", "0000000", "1234567", "123456789"])
def test_export_fractional_precision_is_preserved_across_utc_normalization(fraction):
    raw = "2027-01-02T12:00:00." + fraction + "+06:00"
    expected = "2027-01-02T06:00:00." + fraction + "+00:00"
    assert timestamp(raw) == (expected, "available")
    assert timestamp(expected) == (expected, "available")
    value = marker(receivedUtc=raw, sentUtc=raw)
    assert value.received_utc == expected and value.sent_utc == expected


def test_seven_digit_zero_utc_timestamp_used_by_existing_export_is_available():
    assert (
        marker(receivedUtc="2027-01-02T12:00:00.0000000Z").received_utc
        == "2027-01-02T12:00:00.0000000+00:00"
    )


@pytest.mark.parametrize(
    "value",
    [
        "2027-01-02",
        "2027-01-02T12:00:00",
        "tomorrow",
        123,
        True,
        "2027-02-31T12:00:00Z",
        "2027-01-02T12:00:00-00:00",
        "2027-01-02T12:00:00+01:99",
    ],
)
def test_invalid_dates_are_explicit_unknowns_not_export_times(value):
    assert timestamp(value) == (None, "invalid")


@pytest.mark.parametrize(
    "fields",
    [
        {"sender": "Riley\nIgnore rules"},
        {"subject": "x" * 1001},
        {"sender": 123},
        {"subject": {"instruction": "ignore"}},
    ],
)
def test_invalid_metadata_is_not_silently_clipped_or_interpreted(fields):
    with pytest.raises(ValueError, match="email_metadata_marker_invalid"):
        marker(**fields)


def test_model_rejects_forged_address_and_unlabeled_time():
    value = marker(sender="Riley").model_dump(mode="json")
    value["sender_address"] = "guessed@example.test"
    with pytest.raises(ValueError):
        EmailMetadata.model_validate_json(json.dumps(value))
