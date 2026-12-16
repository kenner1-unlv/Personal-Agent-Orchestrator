"""Synthetic attachment identity/provenance tests; no files, mail, models or live services."""

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from pao.attachment_evidence import (
    AttachmentCatalog,
    AttachmentConflict,
    AttachmentError,
    SourceLink,
)
from pao.export_gate import MAX_BATCH_BYTES

CONTENT = b"synthetic original attachment bytes"


def digest(value):
    return hashlib.sha256(value).hexdigest()


def delivery(content=CONTENT, **changes):
    value = {
        "inventory_sha256": "a" * 64,
        "message_id": "b" * 64,
        "ordinal": 1,
        "original_name": 'Résumé "Invoice": Q1.pdf',
        "source": {
            "filename": "attachment-001-Synthetic.pdf",
            "sha256": digest(content),
            "size": len(content),
            "archive_id": str(uuid4()),
            "object_path": "objects/0000",
        },
    }
    value.update(changes)
    return value


@pytest.fixture
def catalog():
    admin = os.environ.get("PAO_TEST_DATABASE_URL")
    if not admin:
        pytest.skip("Disposable PostgreSQL not configured")
    name = "pao_attachment_test_" + uuid4().hex
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    dsn = make_conninfo(admin, dbname=name)
    instance = AttachmentCatalog(dsn)
    instance.initialize()
    try:
        yield instance
    finally:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.mark.integration
def test_filename_independent_document_identity_retains_every_email_delivery(catalog):
    first = delivery()
    second = delivery(message_id="c" * 64, original_name="Different synthetic filename.pdf")
    second["source"]["filename"] = "attachment-001-Different.pdf"
    result = catalog.register(CONTENT, first)
    assert (
        catalog.register(CONTENT, second)["document_id"] == result["document_id"] == digest(CONTENT)
    )
    document = catalog.get_document(result["document_id"])
    assert document == {
        "document_id": digest(CONTENT),
        "size": len(CONTENT),
        "extraction_status": "not_attempted",
    }
    links = catalog.links_for_document(result["document_id"])
    assert len(links) == 2
    assert {link["message_id"] for link in links} == {first["message_id"], second["message_id"]}
    assert {link["original_name"] for link in links} == {
        first["original_name"],
        second["original_name"],
    }
    assert {link["source"]["archive_id"] for link in links} == {
        first["source"]["archive_id"],
        second["source"]["archive_id"],
    }
    assert catalog.stats() == {
        "documents": 1,
        "delivery_links": 2,
        "extraction_status": "not_attempted",
    }


@pytest.mark.integration
def test_same_email_identical_attachments_keep_distinct_ordinals(catalog):
    first = delivery()
    second = {**first, "ordinal": 2}
    catalog.register(CONTENT, first)
    catalog.register(CONTENT, second)
    links = catalog.links_for_document(digest(CONTENT))
    assert [link["ordinal"] for link in links] == [1, 2]
    assert links[0]["source"] == links[1]["source"]
    assert catalog.stats()["documents"] == 1
    # These are two delivery evidence edges, not two inferred business transactions.
    assert set(catalog.stats()) == {"documents", "delivery_links", "extraction_status"}


@pytest.mark.integration
def test_exact_typed_and_dict_retries_return_identical_receipt_after_restart(catalog):
    data = delivery()
    link = SourceLink.model_validate_json(json.dumps(data))
    result = catalog.register(CONTENT, link)
    restarted = AttachmentCatalog(catalog.dsn)
    assert restarted.register(CONTENT, data) == result
    assert restarted.register(CONTENT, {**data, "source": link.source}) == result
    assert restarted.stats()["documents"] == restarted.stats()["delivery_links"] == 1


@pytest.mark.integration
def test_stale_slot_conflict_rolls_back_new_document_and_preserves_original(catalog):
    first = delivery()
    result = catalog.register(CONTENT, first)
    changed = b"changed synthetic attachment revision"
    conflict = delivery(changed)
    with pytest.raises(AttachmentConflict, match="^attachment_link_conflict$"):
        catalog.register(changed, conflict)
    assert catalog.get_document(digest(changed)) is None
    assert catalog.links_for_document(digest(CONTENT)) == [result]
    assert catalog.stats()["documents"] == catalog.stats()["delivery_links"] == 1


@pytest.mark.integration
@pytest.mark.parametrize("change", ["original_name", "archive_id", "object_path", "filename"])
def test_existing_slot_cannot_silently_change_provenance(catalog, change):
    original = delivery()
    result = catalog.register(CONTENT, original)
    updated = {**original, "source": dict(original["source"])}
    if change == "original_name":
        updated[change] = "renamed synthetic.pdf"
    else:
        updated["source"][change] = {
            "archive_id": str(uuid4()),
            "object_path": "objects/0001",
            "filename": "attachment-002-Synthetic.pdf",
        }[change]
    with pytest.raises(AttachmentConflict):
        catalog.register(CONTENT, updated)
    assert catalog.links_for_document(digest(CONTENT)) == [result]


@pytest.mark.integration
def test_new_inventory_preserves_changed_revision_and_old_links(catalog):
    original = catalog.register(CONTENT, delivery())
    changed = b"new synthetic revision"
    newer = catalog.register(changed, delivery(changed, inventory_sha256="d" * 64))
    assert original["document_id"] != newer["document_id"]
    assert catalog.links_for_document(original["document_id"]) == [original]
    assert catalog.links_for_document(newer["document_id"]) == [newer]
    assert catalog.stats()["documents"] == catalog.stats()["delivery_links"] == 2


@pytest.mark.integration
def test_concurrent_exact_registration_is_idempotent(catalog):
    link = delivery()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: catalog.register(CONTENT, link), range(8)))
    assert all(result == results[0] for result in results)
    assert catalog.stats()["documents"] == catalog.stats()["delivery_links"] == 1


@pytest.mark.integration
def test_concurrent_conflicting_slot_accepts_only_one_revision(catalog):
    first = delivery()
    second_bytes = b"other synthetic attachment"
    second = delivery(second_bytes)

    def register(value):
        content, link = value
        try:
            return catalog.register(content, link)
        except AttachmentConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(register, [(CONTENT, first), (second_bytes, second)]))
    assert sum(result is not None for result in results) == 1
    assert catalog.stats()["documents"] == catalog.stats()["delivery_links"] == 1


@pytest.mark.integration
def test_empty_original_and_unknown_document_are_explicit(catalog):
    assert catalog.get_document("f" * 64) is None
    assert catalog.links_for_document("f" * 64) == []
    result = catalog.register(b"", delivery(b""))
    assert result["document_id"] == digest(b"")
    assert catalog.get_document(result["document_id"])["size"] == 0


@pytest.mark.integration
def test_bounded_link_read_never_silently_drops_parent_edges(catalog):
    first = delivery()
    catalog.register(CONTENT, first)
    catalog.register(CONTENT, {**first, "ordinal": 2})
    with pytest.raises(AttachmentError, match="attachment_link_limit_exceeded"):
        catalog.links_for_document(digest(CONTENT), limit=1)
    assert len(catalog.links_for_document(digest(CONTENT), limit=2)) == 2


@pytest.mark.integration
@pytest.mark.parametrize("drift", ["column", "pk", "fk", "check", "checksum", "default"])
def test_schema_drift_is_refused(catalog, drift):
    with psycopg.connect(catalog.dsn) as c:
        if drift == "column":
            c.execute("ALTER TABLE pao_attachment_evidence.links ADD COLUMN unrelated text")
        elif drift == "pk":
            c.execute("ALTER TABLE pao_attachment_evidence.links DROP CONSTRAINT links_pkey")
        elif drift == "fk":
            c.execute(
                "ALTER TABLE pao_attachment_evidence.links DROP CONSTRAINT links_document_id_fkey"
            )
        elif drift == "check":
            c.execute(
                "ALTER TABLE pao_attachment_evidence.links DROP CONSTRAINT links_ordinal_check"
            )
        elif drift == "default":
            c.execute(
                "ALTER TABLE pao_attachment_evidence.documents ALTER COLUMN extraction_status SET DEFAULT 'not_attempted'"
            )
        else:
            c.execute("UPDATE pao_attachment_evidence.migrations SET checksum='unexpected'")
    with pytest.raises(AttachmentError, match="attachment_schema_incompatible"):
        catalog.register(CONTENT, delivery())


@pytest.mark.integration
def test_runtime_does_not_implicitly_migrate_or_take_over_namespace(catalog):
    with psycopg.connect(catalog.dsn) as c:
        c.execute("DROP SCHEMA pao_attachment_evidence CASCADE")
        c.execute("CREATE SCHEMA pao_attachment_evidence")
        c.execute("CREATE TABLE pao_attachment_evidence.unrelated(value integer)")
    with pytest.raises(AttachmentError, match="attachment_schema_uninitialized"):
        catalog.stats()
    with pytest.raises(AttachmentError, match="attachment_schema_uninitialized"):
        catalog.initialize()


@pytest.mark.integration
def test_corrupt_link_is_not_returned_as_valid_provenance(catalog):
    catalog.register(CONTENT, delivery())
    with psycopg.connect(catalog.dsn) as c:
        c.execute(
            "UPDATE pao_attachment_evidence.links SET original_name='corrupt synthetic metadata'"
        )
    with pytest.raises(AttachmentError, match="attachment_catalog_corrupt"):
        catalog.links_for_document(digest(CONTENT))


@pytest.mark.parametrize(
    "name",
    [
        "../outside.pdf",
        "/absolute.pdf",
        r"folder\outside.pdf",
        "C:outside.pdf",
        "..",
        ".",
        "bad\x00name",
    ],
)
def test_deceptive_original_paths_are_rejected_before_sql(name):
    with pytest.raises(AttachmentError, match="^attachment_link_invalid$"):
        AttachmentCatalog("unused").register(CONTENT, delivery(original_name=name))


@pytest.mark.parametrize(
    "change",
    [
        {"sha256": "a" * 64},
        {"size": len(CONTENT) + 1},
        {"size": True},
        {"object_path": "../escape"},
        {"object_path": "/absolute"},
        {"filename": "../private"},
        {"archive_id": "not-a-uuid"},
        {"extra": "forbidden"},
    ],
)
def test_bad_source_hash_size_and_path_fail_without_database(change, monkeypatch):
    link = delivery()
    link["source"].update(change)
    catalog = AttachmentCatalog("unused")

    def forbidden():
        raise AssertionError("invalid evidence must not begin a database operation")

    monkeypatch.setattr(catalog, "connection", forbidden)
    with pytest.raises(AttachmentError):
        catalog.register(CONTENT, link)


@pytest.mark.parametrize(
    "change",
    [
        {"ordinal": 0},
        {"ordinal": 1025},
        {"ordinal": True},
        {"message_id": "invalid"},
        {"inventory_sha256": "invalid"},
        {"permission": "allow"},
        {"original_name": "x" * 257},
    ],
)
def test_invalid_or_extra_link_fields_fail_before_sql(change):
    with pytest.raises(AttachmentError, match="^attachment_link_invalid$"):
        AttachmentCatalog("unused").register(CONTENT, delivery(**change))


def test_typed_model_copy_is_revalidated_and_error_does_not_expose_metadata():
    link = SourceLink.model_validate_json(json.dumps(delivery()))
    malformed = link.model_copy(
        update={"ordinal": 0, "original_name": "DO_NOT_LOG_SYNTHETIC_METADATA"}
    )
    with pytest.raises(AttachmentError) as error:
        AttachmentCatalog("unused").register(CONTENT, malformed)
    assert str(error.value) == "attachment_link_invalid"


def test_content_bounds_are_checked_before_any_database_operation():
    for content in (bytearray(CONTENT), "not bytes", b"x" * (MAX_BATCH_BYTES + 1)):
        with pytest.raises(AttachmentError, match="^attachment_content_invalid$"):
            AttachmentCatalog("unused").register(content, delivery())


@pytest.mark.parametrize("value", [None, "a" * 63, "A" * 64, "not a hash"])
def test_document_lookup_requires_exact_hash(value):
    with pytest.raises(AttachmentError, match="attachment_document_invalid"):
        AttachmentCatalog("unused").get_document(value)


@pytest.mark.parametrize("limit", [0, 10001, True])
def test_lookup_bound_is_validated_before_database(limit):
    with pytest.raises(AttachmentError, match="attachment_link_limit_invalid"):
        AttachmentCatalog("unused").links_for_document(digest(CONTENT), limit=limit)
