# Canonical evidence plan

1. Pure deterministic versioned cleanup, no network/model/file side effects. Complete raw-text span
   partition covers retained body, extracted header metadata and exact duplicate proof references.
2. Recognize only complete top envelopes; preserve original header text/searchability. Match quoted
   blocks and explicit forwarded tails against independently supplied exact source lines, keeping
   edited/unknown/ambiguous content. Exact same-sender known signature metadata remains searchable;
   substantive terms after a signature delimiter stay in body.
3. Expose distinct cleaned body, metadata-inclusive search text and full source-framed evidence union.
   Do not feed cleaned body alone into factual extraction without following supporting references.
4. Add first-class attachment catalog: SHA256 byte identity, verified existing artifact pointers,
   immutable inventory/message/ordinal delivery edges, no original writes or business-event inference.
5. Explicit operator-only catalog migration and shape/checksum verification. Integrate optional
   schema in existing private PostgreSQL recovery fingerprint/restore boundary; no pools/services.
6. Independent golden/adversarial retention QA plus attachment unit/disposable-PG tests, original
   reconstruction/provenance, atomic retry/concurrency/conflict and schema/recovery checks.
7. Run required lint/pytest/Gitleaks, create issue-linked PR and require completed exact-head CI/Codex.
   No live backfill/deployment or current index mutation in this delivery.

Public source/tests are synthetic. Existing private mail/export/settings/runtime remain untouched.
No third-party parser/model dependency is necessary for this conservative evidence representation.
