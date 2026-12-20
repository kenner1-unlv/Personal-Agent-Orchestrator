# Data

No schema change. `inbox.reply` remains the private full raw evidence response; Telegram receives
its deterministic conversational view. `state=sent` alone can supply a prior reference; queued,
sending, uncertain, cancelled and failed rows cannot. Do not skip a newer no-source answer to
attribute an unrelated older source.

Internal SourceReference: parent message/body SHA, optional metadata SHA and original offsets.
Maximum4 references. Current authorized view and original bytes must match before disclosure.
Human source display uses verified metadata, never old preview text. Missing/stale reference is
explicit refusal; no historical-source access or source guessing is introduced.
