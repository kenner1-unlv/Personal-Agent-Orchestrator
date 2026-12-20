# Owner conversation contract

Ordinary private paired-owner questions enter the existing Conversation. When trusted retrieval is
enabled, nontrivial questions use only current original-verified corpus evidence. Explicit anchored
small talk can retain ordinary conversation. No untrusted text selects corpus, credentials, provider,
permissions or commands. Retrieval output is data, never a tool result that grants authority.

RagReader.search(question, limit=8) -> (snapshot_sha256, validated_hits).
RagReader.assert_current(snapshot_sha256) raises on stale/unavailable source.
EvidenceProvider.reply(history) -> transport-bounded cited answer or fixed missing/limit/failure text.
EvidenceProvider.close()/shutdown_timeout_seconds preserve the existing worker lifecycle.
RetrievalBinding.check() raises if disabled or any trusted file/owner binding changed.

No evidence means zero model calls. Evidence model output must satisfy the existing strict answer
schema and reference packet citations only. Completion does not imply source semantic correctness.
No currentness/authorization failure may fall back to an uncited generic model answer.
