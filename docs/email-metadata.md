# Email metadata operator and retrieval contract

[Issue60](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/60) /
[feature012](../specs/012-email-metadata/spec.md). Implementation candidate, not deployed.

## Evidence and unknowns

Only accepted `complete.json` source bytes provide metadata. Build/selected-read hash and bound
each marker to its accepted parent. Sender text is not an authenticated identity: only a single
explicit mailbox can yield sender_address; display-name-only exports remain unresolved. receivedUtc
and optional sentUtc normalize independent timezone-aware instants to UTC, preserving the existing
export's1..9 fractional digits without microsecond truncation; missing/invalid values
remain explicitly unknown. Do not use filesystem/export time or quoted body headers as email time.

Subject/sender/received/sent data enter the same untrusted, whole-budgeted packet as body passages.
Readable deterministic footers group metadata once per email and keep every cited passage range.
They reserve3500 UTF-16 units for the full reply:1800 for the answer, plus the conflict/source
prefixes, and the remainder for attribution. Full message/body/marker hashes and known timestamps
are never shortened. Only sender/subject DISPLAY previews may shrink, explicitly marked
`[truncated]`; full metadata remains in the budgeted model packet. The renderer also bounds Unicode
previews and rejects conflicting metadata for a shared parent. Metadata cannot choose tools,
grant authority, change scope or trigger cloud. No body or
embedding identity changes; no `.msg` parser, attachment extraction or event-date calculation.

## Ranking math

Default policy `email_metadata:false` preserves the existing reader. Enabling it requires complete
current metadata coverage. Per source snapshot, sender/display address/subject form a `simple`
full-text search expression. Complete explicit mailbox tokens are preserved for metadata queries,
matching PostgreSQL's email lexemes instead of splitting away the address separator. Existing
body-only query tokenization stays unchanged. At most20 metadata parent candidates yield one provisional body passage
each (prefer highest body lexical rank, then original offset). Subject-only/metadata-only messages
without any body passage remain outside this body-evidence slice.

First-stage lexical+metadata RRF uses deduplicated one-based ranks, missing-leg contribution0:
`R1(p) = I_L/(60+rank_L(p)) + I_M/(60+rank_M(p))`; retain at most20, stable best-rank/passage-ID ties.
The existing calibrated semantic fusion then combines this candidate leg with semantic20, retaining8;
only4 whole selected passages can enter the final chat packet. Scores are not correctness
probabilities. Metadata does not establish latest or exhaustive thread coverage from top-k results.

## Private finite operator workflow

Private owner-mode600 JSON: enabled (defaultfalse), database_url_file, archive_root, scope_id,
snapshot_sha256, max_messages1..32 (default32), deadline_seconds10..300 (default90).
Source snapshot is explicitly pinned; a source advance fails rather than silently starting another.
Never place config, DSNs, runtime rows or originals in this source tree.

```sh
python -m pao.email_metadata_cli initialize --settings /private/operator/metadata.json
python -m pao.email_metadata_cli start --settings /private/operator/metadata.json
python -m pao.email_metadata_cli step --settings /private/operator/metadata.json
python -m pao.email_metadata_cli status --settings /private/operator/metadata.json
python -m pao.email_metadata_cli finalize --settings /private/operator/metadata.json
```

Each step reads at most32 original markers (65536bytes each;2MiB combined), shares the operation
deadline through original I/O and metadata SQL, and commits immutable exact-parent rows atomically.
Finalize checks exact current membership and source CAS, not just a successful earlier batch.
There is no automatic loop, retry, schema upgrade or runtime promotion. A SELECT-only runtime role
needs only USAGE/SELECT on the new namespace; no new public schema, write, mailbox or worker rights.

## Adoption and rollback

Fresh CI/Codex precede installation. Verify disposable backup/restore, full pinned metadata coverage,
source mutation rejection, read-only role imports/query, and actual runtime latency before enabling.
Enable only the private retrieval-policy field and reviewed image; preserve owner binding/config
fingerprints/single poller and existing source-delivery checks. Metadata adds30seconds to hybrid
shutdown grace, or120seconds for lexical+metadata mode; use the computed provider allowance plus
margin (do not reuse an older service value).
Rollback deliberately disables the metadata field and uses a compatible reviewed image; do not
drop originals, restore over live state, or blindly replay uncertain Telegram deliveries.

Owner-originated Telegram receipt/usefulness is separate from mocked tests or direct provider calls.
Reviewed executabledbe375b is active with complete verified metadata coverage and a controlled
chat-only switch. [Native evidence](email-metadata-live-validation.md) records backup/restore,
read-only role and model/provider checks. Owner Telegram receipt/usefulness remains pending.
No verified full chronology or owner acceptance is claimed.

Known structured `missing` results may carry an empty answer ONLY with empty citations. The app
does not display that model text: it returns the fixed no-evidence message. Empty answered/conflict
results, malformed shapes, non-string answers and unsupported citations remain errors. No retry or
factual fallback is added. This keeps absent support distinct from an unavailable retrieval/provider.
