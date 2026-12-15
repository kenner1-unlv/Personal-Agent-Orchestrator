# Research: Context configuration and counting

## Decision: keep one local model/resident capacity

The existing adapter explicitly requests4096/512, not the model's advertised maximum. Actual local
Ollama0.40.22 show metadata reports65536 maximum context for the installed GGUF. Use one configured
resident capacity; profile prompt budgets vary without changing num_ctx per request. No default,
service, weight, model routing or additional resident instance change is needed by this implementation.

Sources: [Ollama context guidance](https://github.com/ollama/ollama/blob/v0.40.22/docs/context-length.mdx),
[Modelfile options](https://github.com/ollama/ollama/blob/v0.40.22/docs/modelfile.mdx).
NVIDIA cards describe variant-dependent limits; actual installed metadata/measurements take priority.

## Decision: conservative normalized-byte budget with explicit refusal of truncation

No exact public native tokenizer endpoint is defined in this deployed release. Adding a different
tokenizer/weight-derived library would require alignment and packaging verification outside this
small change. Charge the larger original/NFKC UTF8 byte length plus framing as conservative token
units; reserve output/safety/future-retrieval budget. It underutilizes many English-token windows:
a32K configured budget is not a promise that32K English tokens fit this fallback selector.

Critically, send truncate=false and shift=false. The inspected version's
[request contracts](https://github.com/ollama/ollama/blob/v0.40.22/api/types.go)
support both; an underestimated/unexpected template must fail, not drop current/system text.
No automatic retry, cloud fallback or authority promotion is introduced. Future exact local
tokenizer integration can replace the pure estimator after alignment tests, not silently at runtime.

## Decision: retain transport bounds

The provider and store/Telegram send path currently enforce3500 characters, while owner input
accepts4000. These remain transport/identity boundaries, separate from the removed8000 total history
characters/12messages/six-row fetch and512 max-generation ceilings. Document inference may accept a
larger bounded result, but it cannot bypass Telegram's3500-character limit. Truncated generation is
still rejected; capacity2048 does not imply arbitrarily long Telegram delivery.

## Decision: limited compression only

Remove only adjacent identical complete historical turns, then oldest complete turns. Never rewrite
persisted content, summarize via inference, drop trusted system/current input, merge different
sources, or treat a repeated current request as redundant. Fetch at most128 prior turns plus current.

## Benchmark interpretation

Use actual prompt_eval_count/durations, streamed first-content-token timing, memory sampling and
three synthetic long-prompt retrieval repeats per size. Separate short warm interactions from full
long-document prefill and cold/load overhead. Zero concurrent business traffic is not a live
business-workload latency guarantee. Benchmark data and recommendation live in the evidence/report.
