# Orin model readiness — 2026-12-14

This is the historical read-only checkpoint. A subsequently authorized
[Qwen installation and synthetic trial](qwen-trial-2026-12-14.md) supersedes its installed-model
inventory and no-generation state; the original audit observations remain unchanged below.

Read-only SSH audit. No downloads, server changes, model loading, generation, service restart,
private prompt inspection or paid calls were performed. Existing contract drafts are unaffected.

## Observed device and server

- ARM64 NVIDIA Orin with 62,840 MiB total RAM and approximately 59,124 MiB available.
- Runtime SSD had about 1.6 TiB free; swap usage was zero.
- NVIDIA driver reported Orin/nvgpu and version 540.4.0. CUDA 12.6 directories are present.
  Tegrastats reported idle GPU and temperatures around 43–47 C. This is not an inference benchmark
  or proof that a loaded model uses GPU offload.
- Ollama 0.32.15 is running on loopback port 11434. Version, native model-list/running-model
  endpoints and the OpenAI-compatible model-list endpoint responded successfully.
- The active server lists one installed model:
  `devstral-small-2:24b-instruct-2512-q4_K_M`, 24.0B parameters, Q4_K_M, 15,177,374,099 bytes.
  The server advertises completion, tool and vision capabilities; these were not exercised.
- Running-model list was empty before and after the audit: no inference model was loaded then.
- The active Ollama store contains only the matching Devstral manifest and occupies about 15 GiB.
  No Qwen manifest was registered there. This does not assert that no unrelated model file exists
  anywhere on the device; filesystem discovery was bounded and unprivileged.
- A cached older Jetson Ollama Docker image exists, but no inference container was running.
  The live server is a separately installed binary; the cached image is not its version evidence.

## Newer candidates — official sources checked 2026-12-14

| Candidate | Published local packaging | Decision |
| --- | --- | --- |
| [Qwen3.8-27B](https://ollama.com/library/qwen3.8) | About 18 GB in Ollama; vision/tools/thinking advertised | First challenger for synthetic PAO evaluation; lower weight-memory requirement. |
| [Qwen4-35B-A3B](https://ollama.com/library/qwen4) | About 37 GB for Q4_K_M; vision/tools/thinking advertised | Later challenger after verifying architecture/backend compatibility and measured memory/latency. |

Official model cards: [Qwen3.8-27B](https://huggingface.co/Qwen/Qwen3.8-27B) and
[Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B), both marked Apache 2.0.
These are candidates, not demonstrated upgrades over the installed Devstral for this workload.
Weight/download size excludes KV cache, compute buffers, vision overhead, OS and other workloads.
Advertised maximum context is not a safe context budget for this device. No percentage comparison
or tokens/second claim is supported by this audit.

## Recommended next experiment (not executed)

1. Preserve Devstral and its server configuration as the existing baseline.
2. Verify exact model quantization, backend architecture support, Jetson GPU-offload compatibility,
   license and minimum serving version before any download/install change.
3. Use small synthetic fixtures to evaluate the baseline and one challenger serially, with bounded
   timeout, token/context budget, concurrency one and no cloud fallback.
4. Measure load time, first-token latency, generation throughput, peak shared RAM and actual GPU
   offload. Validate JSON schema adherence, correct tool arguments, abstention on missing evidence,
   resolved-versus-actionable correspondence and prompt-injection resistance separately.
5. Select based on measured PAO outcomes and responsiveness; do not replace a model merely because
   it is newer or advertises a larger context window. Keep real email/documents out of evaluation.
