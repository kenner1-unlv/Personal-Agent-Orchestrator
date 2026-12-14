# Managed Orin inference and startup cleanup — 2026-12-14

Owner authorized updating Ollama, using Bolt and stopping the unused coding/ROS workloads.
This is a live host change, separate from unmerged application code/documentation.

## Verified changes

- Existing enabled user service `orin-model.service` now executes the checksum-verified Ollama
  0.40.22 ARM64 runtime with JetPack 6 libraries under `/data/pao/tools/ollama-v0.40.22-bolt`.
- Added only `90-pao-bolt.conf` in its user-systemd drop-in directory; original unit/environment
  file were preserved. Loopback binding stays `127.0.0.1:11434`; cloud capability is disabled.
- Retained the existing model store and imported the already downloaded Bolt artifacts without
  replacing existing blobs/manifests. Qwen and Devstral remain registered and available.
- The operator's existing `ollama-current` symlink now selects the same 0.40.22 runtime as the
  managed service. The original symlink and unit snapshot were preserved privately for rollback.
- External mode-600 PAO configuration selects Bolt E4B Q4_K_M, 4K context, 512 output-token
  limit, thinking off and no cloud fallback. This is the intended PAO provider configuration;
  the application adapter that consumes it has not been implemented yet.
- Explicit synthetic request against the managed endpoint passed the expected strict JSON check.
  Bolt is loaded at 4K context and kept resident for use. No real documents or tools were involved.

Ollama does not impose a global default model on all callers: requests select a model explicitly.
The separate coding worker's model selection was not rewritten. Existing server-wide 32K default
context and keep-alive settings were preserved; PAO requests must supply their own tighter bounds.
One loaded model/one parallel request settings were retained.

## Startup workloads

| Workload | Verified state after change |
| --- | --- |
| orin-model.service | Active, enabled; user lingering was already enabled. |
| persistent-worker.service | Stopped and disabled at startup by owner request. |
| orinros1_noetic container | Already exited with restart=no; left stopped, files preserved. |
| ROS/Unitree process or service | None found active in the inspected system/user units and process names. |
| housev-identity.service | Existing camera/identity relay left active/enabled; not ROS or the coding worker. |

No reboot was performed; service restart and enabled/linger state were verified, not an actual
post-reboot recovery test. No unrelated service, firewall, JetPack or system package was changed.

## Rollback boundary

Private snapshot directory: `/data/pao/config/ollama-change-ghpTSrQn`. It retains the original
unit snapshot, PAO configuration and original runtime symlink. Old runtime and all model artifacts
remain present. A rollback must restore only the saved symlink/configuration, remove only this
new drop-in from active configuration, daemon-reload and restart the identified model service.
Do not delete either model store or unrelated service definitions. Re-enable the coding worker
only if the owner requests it; it is intentionally disabled now.
