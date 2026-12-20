"""Original-bound email metadata. Private evidence, never authority or diagnostic text."""

import hashlib
import json
import re
import time
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pao.cleanup_trial import _Budget, _read_source
from pao.knowledge import Source

VERSION = "email-metadata-v1"
DIGEST = r"^[a-f0-9]{64}$"
ADDRESS = r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?"


class EmailMetadataError(ValueError):
    """Fixed public-safe code only; no source, address, subject or parser exceptions."""


class MetadataBudget(_Budget):
    def __init__(self, limits, deadline):
        super().__init__(limits)
        self.deadline = deadline

    def check(self):
        super().check()
        if time.monotonic() >= self.deadline:
            raise EmailMetadataError("email_metadata_deadline")


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def timestamp(value):
    if value is None or value == "":
        return None, "missing"
    if not isinstance(value, str) or len(value) > 64:
        return None, "invalid"
    try:
        if not re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?(?:Z|[+-]\d\d:\d\d)", value
        ):
            raise ValueError()
        if value.endswith("-00:00") or (
            not value.endswith("Z") and (int(value[-5:-3]) > 23 or int(value[-2:]) > 59)
        ):
            raise ValueError()
        parsed = datetime.fromisoformat(value)
        utc = parsed.astimezone(UTC).replace(microsecond=0).isoformat()
        fraction = re.search(r"\.(\d{1,9})(?:Z|[+-]\d\d:\d\d)$", value)
        # Python datetime truncates beyond microseconds. Preserve the ORIGINAL fractional
        # digits while converting the integral UTC second, rather than losing source precision.
        if fraction:
            utc = utc[:-6] + "." + fraction[1] + "+00:00"
        return utc, "available"
    except (ValueError, OverflowError):
        return None, "invalid"


def text(value, maximum):
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > maximum or any(ord(c) < 32 for c in value):
        raise EmailMetadataError("email_metadata_field_invalid")
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise EmailMetadataError("email_metadata_field_invalid") from None
    return value


def explicit_address(sender):
    if not sender:
        return None
    # Only an explicit single mailbox; never resolve a name or a body mention.
    value = sender.strip()
    match = re.fullmatch(ADDRESS, value)
    if match:
        return value.casefold()
    match = re.fullmatch(r"[^<>@,;\r\n]*<(" + ADDRESS + r")>", value)
    return match[1].casefold() if match else None


class EmailMetadata(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    version: Literal["email-metadata-v1"] = VERSION
    message_id: str = Field(pattern=DIGEST)
    source: Source
    sender_text: str | None = Field(default=None, max_length=512)
    sender_address: str | None = Field(default=None, max_length=512)
    subject: str | None = Field(default=None, max_length=1000)
    received_utc: str | None = None
    received_status: Literal["available", "missing", "invalid"] = "missing"
    sent_utc: str | None = None
    sent_status: Literal["available", "missing", "invalid"] = "missing"

    @model_validator(mode="after")
    def exact_shape(self):
        if self.source.filename != "complete.json" or self.source.size > 65536:
            raise ValueError("email_metadata_source_invalid")
        text(self.sender_text, 512)
        text(self.subject, 1000)
        if self.sender_address != explicit_address(self.sender_text):
            raise ValueError("email_metadata_address_invalid")
        for value, status in (
            (self.received_utc, self.received_status),
            (self.sent_utc, self.sent_status),
        ):
            if (status == "available" and timestamp(value) != (value, "available")) or (
                status != "available" and value is not None
            ):
                raise ValueError("email_metadata_time_invalid")
        return self

    def evidence(self):
        return self.model_dump(mode="json", exclude={"source", "message_id", "version"})


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise EmailMetadataError("email_metadata_duplicate_key")
        result[key] = value
    return result


def normalize_marker(raw, message_id, source):
    try:
        if (
            not isinstance(raw, bytes)
            or len(raw) > 65536
            or not isinstance(source, Source)
            or (source.sha256, source.size) != (hashlib.sha256(raw).hexdigest(), len(raw))
        ):
            raise ValueError()
        marker = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_pairs)
        if (
            not isinstance(marker, dict)
            or type(marker.get("schemaVersion")) is not int
            or marker["schemaVersion"] != 1
            or marker.get("id") != message_id
        ):
            raise ValueError()
        sender = text(marker.get("sender"), 512)
        received, received_status = timestamp(marker.get("receivedUtc"))
        sent, sent_status = timestamp(marker.get("sentUtc"))
        return EmailMetadata(
            message_id=message_id,
            source=source,
            sender_text=sender,
            sender_address=explicit_address(sender),
            subject=text(marker.get("subject"), 1000),
            received_utc=received,
            received_status=received_status,
            sent_utc=sent,
            sent_status=sent_status,
        )
    except (ValueError, TypeError, KeyError, UnicodeError):
        raise EmailMetadataError("email_metadata_marker_invalid") from None


def read_metadata(archive, message, budget):
    sources = [s for s in message.sources if s.filename == "complete.json"]
    if len(sources) != 1 or sources[0].size > 65536:
        raise EmailMetadataError("email_metadata_source_invalid")
    raw = _read_source(archive, sources[0], budget, keep=True, maximum=65536)
    return normalize_marker(raw, message.message_id, sources[0])
