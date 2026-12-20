# Bolt context expansion: measured recommendation

## Deployment update — 2026-12-15

The owner subsequently authorized rollout. Reviewed source a190692 is running with shared32768
resident capacity, interactive16384/document32768 logical budgets and up to2048 output tokens.
See [deployment evidence and rollback](bot-context-deployment.md). Earlier proposal-only statements
below describe the benchmark checkpoint, not the current deployment.

Issue [#36](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/36).
Independent of Outlook/corpus ingestion. All inference below used synthetic prompts on the existing
AGX Orin and existing `nemotron-3.5-bolt:e4b-q4_K_M`; no live business data, token, owner IDs or
conversation bodies were read into coding-agent context or benchmark artifacts.

## Recommendation for owner review

Use **one resident32768-token configuration**, with **interactive16384** (8192 for a tighter
latency/history tradeoff) and **document32768** logical budgets. Permit up to2048 generation tokens,
reserve output/safety capacity, keep concurrency1 and bounded90s interactive/180s document timeouts.

**Do not apply this configuration automatically.** Live Telegram configuration/image/service files
remain unchanged. The initial model was unloaded; benchmark and candidate probe restored that state.
The existing4096/512 configuration remains the rollback/default when no inference table is supplied.

65536 fits memory and passed this synthetic retrieval test, but fresh~64K input took~183s to its
first token versus~61s for~31.5K input. That is not a good routine working-context tradeoff here.
Memory is not the limiting factor; long-prompt prefill is. Short warm prompts remained fast at every
capacity. Changing resident capacities incurred~14s reload/setup cost, making one shared resident
capacity operationally preferable to switching num_ctx between interactive and document calls.

## Source/runtime audit

| Layer | Existing restriction | Candidate behavior |
| --- | --- | --- |
| Bolt reply | hardcoded4096 context,512 max generation | validated resident/profile capacities; output<=2048 |
| Provider input |8000 summed characters,12 messages | bounded UTF8 bytes/history fetch plus context budget |
| History SQL | LIMIT6 rows and8000/12 trimming | configured0..128 prior complete turns plus current; provider trims |
| Provider timeout |30s | configured5..300s; profile-specific bounded graceful shutdown |
| Telegram/owner input |4000 characters | unchanged identity/transport boundary |
| Telegram/provider/store reply |3500 characters | unchanged for interactive; bounded document-only output can be larger |
| Runtime | Ollama0.40.22; installed GGUF advertises65536 context | no weights/defaults/service changes |

A512-token cap was not a hardware limit. Expanded generation requests naturally completed at
1057–1255 tokens in these samples. However, they produced4665–5723 characters, which exceed the
unchanged Telegram3500-character boundary. Up to2048 is a generation capacity, **not permission or
a guarantee to deliver long document text through Telegram**. Oversized/truncated answers fail
validation; no silent clipping or multi-message side-effect/replay logic was added.

## Actual-Orin measurements

Measured2026-12-14T23:55:52Z–2026-12-15T00:13:16Z, serial requests, no heavy corpus transfer.
System total usable RAM61.37GiB. Existing runtime environment was explicitly concurrency1,
max-loaded-models1, no-cloud1 and KV cache q8_0; OLLAMA_CONTEXT_LENGTH was unset. These values
were read through a strict nonsecret whitelist, not raw environment output, and were not changed.
KV quantization was not compared or tuned. Values below are measured, not model-card estimates.

| Requested context | Actual long prompt tokens | Warm short TTFT(s) | Long TTFT mean(s) | Long end-to-end mean(s) | Prompt tokens/s mean | Generation tokens/s | Min available GiB | Max consumed system GiB | Retrieval facts |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
|4096|3047|0.115|3.54|4.09|877.73|48.14|45.77|15.60|9/9|
|8192|7117|0.143|8.93|9.51|809.57|45.99|43.90|17.47|9/9|
|16384|15261|0.143|22.51|23.47|685.99|46.02|43.50|17.87|9/9|
|32768|31541|0.145|60.66|61.86|523.64|46.42|42.72|18.64|9/9|
|65536|64138|0.160|183.36|185.06|351.18|44.77|37.74|23.62|9/9|

- Each context had two short requests, three long retrieval repeats, and one longer generation
  request:30 measured runs, plus one calibration request.
- Retrieval places three explicit synthetic facts near10%,50%,90% among unique-numbered filler
  records. All45 facts matched exactly. This is a simple needle-retrieval check, **not proof of
  broad document reasoning, real business retrieval or RAG quality**.
- Long trials changed an early nonce to avoid presenting cache reuse as fresh full-prompt speed.
  Runtime prompt_eval_count/durations were used; characters were not claimed as tokenizer counts.
- Warm short TTFT is the second short request, separate from first-load/context-switch overhead.
  Context-switch first requests took13.89–15.23s; initial calibration load12.23s.
- Generation throughput uses the longer generation-capacity sample at each size, not the one-token
  calibration timer artifact (its raw rate is not a meaningful throughput measurement).
- Available RAM sampled every0.2s; consumed means MemTotal minus MemAvailable across the entire
  system, **not model-exclusive RAM or a hard OS memory quota**. No swap usage was observed.
- Chat/database/Ollama service health checks remained true after every context and at completion.
  Idle checks used only aggregate queued/processing counts. There was no concurrent business-chat
  latency/load test, so unchanged running state is not a claim of zero user-facing contention.
- Immediate post-unload memory sampling preceded asynchronous resource release. A later check
  showed55.59GiB available,0 resident models and0 swap used; see post-restore evidence.

Raw synthetic evidence: [all measured runs](../specs/003-bolt-context-expansion/evidence/bolt-context-results.json),
[post-restore check](../specs/003-bolt-context-expansion/evidence/post-restore.json),
[candidate provider probe](../specs/003-bolt-context-expansion/evidence/provider-probe.json),
[nonsecret runtime audit](../specs/003-bolt-context-expansion/evidence/runtime-audit.json).

The synthetic candidate probe loaded the new adapter only in a separate process, not the chat
deployment. Interactive/document requests both retained one actual32768 resident configuration;
the runtime accepted truncate=false/shift=false. It was unloaded afterward. No live settings,
chat deployment, authorization or approval policy was changed.

## Cleanup review regression (code-only follow-up)

PR39 review identified that a memory guard could also block the old restoration request. Bounded
cleanup now unloads the benchmark allocation before attempting the original context without memory
admission, and finalization saves stopped/restoration-failed status even if cleanup/sampling fails.
Twelve synthetic regressions cover cleanup/report persistence and initial-state preflight. An
unsupported/missing/noninteger initial capacity or multiple initial instances is rejected before
any benchmark/model mutation, and the helper validates before unloading. Both previously failing
sequences were reproduced using stubs. The existing
successful-run measurements above are unchanged; no live benchmark or deployment was rerun for
this code fix. Use the reviewed collector source, not an older copied workspace script, for any
future owner-authorized run.

## Candidate private configuration (proposal only)

Append to owner-controlled private TOML only **after review/authorization**, retaining all existing
required settings. There are no secrets in this example.

```toml
[inference]
resident_context_tokens = 32768

[inference.interactive]
context_tokens = 16384
max_output_tokens = 2048
safety_margin_tokens = 512
history_turns = 64
timeout_seconds = 90
max_response_chars = 3500

[inference.document]
context_tokens = 32768
max_output_tokens = 2048
safety_margin_tokens = 1024
history_turns = 64
timeout_seconds = 180
max_response_chars = 16384
```

The existing source Compose stop grace is90s. A reviewed deployment adopting the proposed90s
interactive inference timeout must also review a private override with at least150s chat stop grace
(the candidate bounded thread join is125s). This task does not edit/apply that deployment override.
Do not merely change the TOML and assume shutdown budgets still match.

The application always sends the same resident num_ctx for both profiles. Profile context sizes
are selection budgets, not requests to reload two model instances. A higher configured output
capacity is reserved even if a particular request asks for fewer output tokens.

### Token-aware fallback and limitation

No exact model tokenizer is introduced. The local native API does not provide a supported exact
count endpoint; compatibility estimates are not exact tokenizer proof. The selector conservatively
charges the larger original/NFKC UTF8 byte length plus64 framing units per message as token units.
**This deliberately underuses many English-text windows.** For example, a32768 profile with2048
output/1024 margin reserves a29696-unit prompt budget including system/framing, not a promise that
29696 English tokens will pass this fallback. It still removes the arbitrary8000-character limit;
larger configured budgets admit more history/document text. Wire input is separately bounded.

System and current input are never shortened. Only adjacent identical complete prior turns are
deduplicated, then oldest complete turns are removed. Persisted originals remain unchanged.
Server-side truncate/shift are disabled, so unexpected template/tokenizer overflow fails explicitly
rather than silently discarding instructions. A model-aligned local tokenizer can replace this
estimator later after alignment/platform tests; no chars-per-token heuristic is presented as exact.

## Rollback and non-goals

Omit the inference table to retain resident4096,512 output and bounded defaults, or explicitly
restore those values. No database migration or stored-message rollback is required. Keep the prior
reviewed chat image/settings available; this task did not deploy the candidate. If rolling back the
image too, restore its original settings without the inference table: the old parser rejects that
new key. Keep that backup private; never overwrite or publish credential/owner files.

Deferred (documented only): hierarchical conversation summaries; trusted worker-maintained living
documents; source-ranked retrieval; structured business facts with provenance; and KV-cache
quantization evaluation. No new RAG architecture, model replacement/retraining/weight modification,
cloud inference/delegation, worker responsibility, permission or approval gate is part of this work.

Primary references: [Ollama context](https://github.com/ollama/ollama/blob/v0.40.22/docs/context-length.mdx),
[Ollama request contracts](https://github.com/ollama/ollama/blob/v0.40.22/api/types.go),
[compatibility counting caveats](https://github.com/ollama/ollama/blob/v0.40.22/docs/api/anthropic-compatibility.mdx),
[NVIDIA model card](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-4GB).
Installed GGUF metadata/actual measurements take precedence over another model-card variant.
