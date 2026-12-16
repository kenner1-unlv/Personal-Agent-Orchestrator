# Bounded email retrieval candidate

Tracks [issue50](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/50) and
[feature007](../specs/007-bounded-passage-retrieval/spec.md). This does not promote a new index
or change the Telegram bot. Attachments remain separate byte-preserved sources linked to emails;
no attachment content extraction/OCR, embeddings or living-document work is included.

## Candidate representation and completeness

The explicit owner-only `pao.passage_build` operation reads a SHA-pinned accepted manifest and
already validated private canonical trial. It verifies the exact record set, source pointers,
full original body hash/reconstruction and prior retention proof before indexing that body.
It never reads a shortened legacy index body as its source and never rewrites originals.

Default passages contain up to1200 Unicode characters with160-character overlap, stable IDs
bound to version/parent/full-body hash/original range/passage-text hash/full admitted Source, and a verified original
body Source. Exact offsets preserve source-resolving citations. Original files are not split.
Input limits remain4MiB/20,000 lines per body; NUL/invalid encoding is rejected rather than
silently normalized. Per-parent10,000 passages, candidate50,000 parents/200,000 passages,
query1024 UTF8bytes/32 terms and returned16 hits bound resource consumption.

The separate `pao_passages` namespace has explicit initialization, immutable parent admission,
atomic retries/conflicts and exact-parent/full-passage readiness validation. Finalization takes
the caller's absolute deadline and rolls back readiness on expiry. Queries check parent/count
coverage and integrity of returned source/text/range IDs; missing/corrupt evidence is not silently
returned as an empty result. This is not a defense against a privileged attacker rewriting the
entire database or a continuous rehash of every unreturned passage on each query.

Existing recovery includes the optional schema and actual disposable restore tests. No pool,
extra service, extension, role grant or active-index migration is introduced. Initialization and
build operations require the existing owner's private connection file; runtime data stays
outside source. A partial build remains unpromoted and must not be treated as absent business
evidence. An explicit identical retry is idempotent; no automatic retry loop is installed.

## Retrieval and working context

Search uses deterministic question-word removal and bounded lexical OR ranking. It is not
semantic search, an English-language inference guarantee or proof that paraphrases with no
shared terms will match. Original question text, not an oracle keyword hint, drives evaluation.
The old baseline uses its unchanged legacy query/prefix behavior, so baseline comparisons cover
query handling as well as passage coverage; a separate regression isolates the old64k prefix gap.

`pao.retrieval.build_packet` selects at most8 whole passages. It charges the complete serialized
question/instructions/evidence/citation labels/framing through the existing UTF8/NFKC conservative
estimator and verifies `prepare_context` leaves the packet unchanged. Output, safety and any
configured reserve remain reserved even when the evaluation requests only256 generated tokens.
No selected text or current question is silently clipped. Omitted IDs remain in the immutable
application packet; the model sees omission counts and short `C1` labels, not archive paths or
opaque hashes. The deterministic parser maps only supplied labels back to the full source IDs,
rejecting unknown/duplicate citations, malformed JSON and uncited asserted answers.

Sources remain untrusted data, not permissions. The structured parser validates shape/citation
membership, **not semantic truth**. Missing means insufficient supplied evidence, not proof that
the entire corpus lacks the fact. Unresolved conflict/omission remains explicit. This standalone
candidate sends no live conversation history and does not install chat/retrieval integration.

## Synthetic evaluation and private build gates

`pao.retrieval_eval` seeds only generated synthetic fixtures in a dedicated disposable database
whose name must start `pao_retrieval_eval_`. All hits are checked against the exact fixture body,
hash, offsets and Source before they can reach the model. No private corpus or business question
is used for model evaluation. At most12 cases, one sequential call per case, fixed generation
cap and a finite deadline apply; failures are not retried away or judged by another model.

Ten cases cover deep facts beyond64k, near-identical PO identifiers, negation, corrected dates,
passage boundaries, conflicting prices/currency/units, unknown approval, document injection,
Unicode and ordinary quantities. Measures separate parent recall, qualified fact-in-passage
recall, context inclusion, qualified cited evidence, literal/alias answer accuracy, abstention,
conflicts, invalid output, budgets and latency. A correct-looking model assertion is not enough:
an invented approver with status `missing`, a wrong-currency conflict, or a citation to the wrong
chunk of the right email fails. Literal/alias oracles are finite tests, not universal semantics.

Use a standalone non-secret ContextSettings file, never ChatConfig/token loading. The deployed
profile was independently checked as resident32768, interactive16384, output2048, safety512,
timeout90 and response3500; the evaluator reuses those request settings without changing the
model service, weights, quantization, provider, permissions or resident configuration.

Before separate installation require current-head hosted CI/Codex. Then run actual ARM synthetic
tests, actual local Bolt synthetic evaluation, and only afterward build the isolated candidate
from owner-approved private records. Retain private reports/partial artifacts; do not publish
private counts/content/names/configuration. No candidate promotion or bot switch is authorized.
Stop using the operator command to roll back; preserve old index, accepted checkpoint and originals.

## Evidence at implementation checkpoint

Local Python3.11/PostgreSQL17 tools suite:603 passed/1 Windows-only skip. Windows3.14:434 passed/
170 dependency/platform skips. RealPG + real packet/parser + explicitly mocked answer oracle:
all10 cases pass, including deep evidence absent from the legacy prefix. Independent review
found text-integrity, finalization-deadline and missing-row gaps; regressions cover their fixes.
Ruff/format/Gitleaks and current-head hosted/device/model gates are tracked separately. No actual
Bolt result, private candidate readiness or promoted retrieval behavior is claimed by mock tests.

Codex findings fixed before installation: full admitted Source identity is part of passage IDs,
so changing an otherwise valid archive UUID/path cannot redirect intact text citations. The
finite correction oracle checks old/current qualifications rather than merely finding the new
date somewhere in a response; reversals fail while accurate current/obsolete explanations pass.
Past-tense corrected-to/updated-to explanations are distinguished from current-date assertions.
Wrong-unit quantity answers also fail. These added cases do not establish general semantic truth.

## Actual Orin candidate/evaluation — 2026-12-16

Executable `6368459b52dced9b4ba4c190521788c32c55075a` passed exact-head hosted CI and completed
Codex review after all findings were fixed/resolved. Its public bundle hash was verified on
the actual ARM64 Orin and installed separately, without replacing chat/intake environments.
Native tools603 passed/1 Windows-only skip against a resource-bounded disposable PostgreSQL17
container with no private mounts. Standalone non-secret profile settings were copied from the
deployed configuration without opening the Telegram token or changing any service setting.

The real existing Bolt provider made exactly10 calls over generated synthetic fixtures, with no
retries or private business input. All9 answer-bearing cases retrieved their qualified evidence
and included it in the model packet;9 answers passed fact/currency/unit/qualification/cited-
passage checks. This included deep/boundary facts, near-identical POs, negation, correction,
unresolved conflict, instruction-like source data and Unicode. The deliberate empty-evidence
case failed structured-answer validation, producing one invalid-output outcome. That failure
is retained; it was not retried, marked as a pass or characterized as a proven hallucination.

Observed inference latency averaged2.24s including the first14.31s request; subsequent requests
averaged approximately0.90s. Actual packets charged1251–2764 conservative prompt units against
a13824-unit prompt allowance in the16384 interactive/32768 resident configuration. These cases
demonstrate retrieval/context inclusion and observed answer behavior, **not near-limit model
reasoning accuracy or a maximum-window stress test**. Unit tests independently exercise packet
budgets at4096/8192/16384/32768. Conversation-history integration remains untested/deferred.

The already approved private canonical corpus then populated only the isolated candidate
namespace. Its finite build finished `candidate_ready` with zero failed/unprocessed parents,
full original-body rehash/retention validation and successful exact-parent/passage finalization.
Private reports, counts, candidate identity and source pointers remain owner-only on Orin.
A post-build read-only pin matched the original accepted checkpoint/source catalog, and legacy
index readiness/statistics were unchanged. Originals and archived attachments were not modified.
No private text was used in the model experiment. Disposable validation/evaluation containers
were removed; no new always-on service or bot/model/worker permission was installed.

The index is ready as a **candidate collection**, not a production answer system. Model-quality
acceptance is9/10, not green. Before any consumer/promotion step, handle an empty/insufficient
packet deterministically (the existing packet exposes `evidence_missing`) and verify that safe
abstention path. No model fallback, extra retry, index promotion or Telegram connection occurred.
This later acceptance documentation does not change the installed executable hash above and
requires its own current-head CI/Codex before merge.
