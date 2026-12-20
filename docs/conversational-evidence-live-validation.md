# Conversational evidence supervised trial — 2026-12-18

[PR64](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/pull/64) /
[issue63](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/63).
No private questions, source subjects/addresses, facts, corpus identifiers or answers appear here.

Reviewed executable9580a88 passed all current-head CI (including both architecture/vector jobs)
and completed clean Codex; token-budget and inherited-limitation review threads were resolved.
Full local disposable PostgreSQL/vector1193 passed/1 platform skip; Windows902 passed/292 skips.
Ruff/format, directory scan and commit Gitleaks passed. Evidence-only follow-up requires fresh checks.

## Synthetic native evaluation

- Actual Bolt, mocked reader/archive: explicit component follow-up with seven related-item
  distractors selected/cited the requested component/date, not the earlier related component.
- Source request after provider restart displayed readable source details without another model
  call. This model test used mocked original verification; actual PostgreSQL/source tests cover it.
- Broad-group toy question initially failed: Bolt selected the first item's date. Instructions
  alone did not fix it. The updated narrow deterministic cue clarifies before inference on short,
  single-date contrasted evidence with no distinguishing requested term. Its passing clarification
  is NOT an actual model reasoning pass and is not a universal ambiguity/date parser.

## Private direct-provider trial

Reviewed candidate, read-only volumes, local provider only; no Telegram send or owner inbox injection:
- A prior owner question produced a plain wire view with no generated hash/footer, while the full
  recorded source proof remained internal and delivery-authorized.
- Recorded references from the prior delivered answer were reverified against actual current
  originals after provider restart and displayed human sender/subject/time without hashes.
- Explicit component follow-up produced a plain response mentioning the requested component,
  with retained internal proof. This is a diagnostic observation, NOT proof that the particular
  intended email/fact was selected or that the answer is semantically complete/correct.

## Controlled installation

Idle chat only switched to reviewed9580a88. Settings, mount set, pairing, source snapshots, model
configuration, read scope and schemas unchanged. Prior image/compose/command saved privately for
rollback. Active service running, restart count0 and no fixed startup/worker-failure marker observed.
No data migration, archive/vector rewrite, worker capability, cloud or attachment feature enabled.

Internal raw replies remain in existing private storage; delivery verifies them before rendering.
This does not replay old answers or reconstruct old send authority. Source queries are new explicit
owner requests with current original/scope checks. Uncertain-send recovery remains separate issue62.

## Remaining owner acceptance

- [x] Reviewed code and local/hosted checks; synthetic native component and source-request checks.
- [x] Private presentation/proof/source-resolution probes and controlled healthy service switch.
- [ ] Actual owner Telegram readability, source-on-request receipt and specific missed-fact usefulness.
- [ ] Owner decision on PR/issue merge/closure; no automatic merge or completion claim.
