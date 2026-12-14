# Orin connection and private filesystem setup

Historical initial layout below. See [managed inference/service changes](orin-service-setup.md)
for the later owner-authorized Ollama upgrade, Bolt selection and startup-workload cleanup.

## Verified setup — 2026-12-09

SSH access was verified against the existing trusted host key. A local `pao-orin` SSH alias was
added without changing the older alias used by other projects. Endpoint/user/key details stay
in the operator's local SSH configuration, not public source. Connect with `ssh pao-orin`.
Each SSH invocation opens an authenticated session; no permanently connected tunnel is implied.

Observed device: NVIDIA Jetson AGX Orin Developer Kit, aarch64, Ubuntu 22.04.5 LTS,
kernel 5.15.148-tegra, L4T R36.4.7, JetPack package 6.2.1+b38, approximately 62,840 MiB RAM.
The root filesystem had about 11 GiB free; the SSD mounted at `/data` had about 1.6 TiB free.
Docker daemon version 29.4.2 was reachable. These are observed setup facts, not model compatibility,
GPU inference, PAO database or production deployment validation.

## Source/runtime separation

The merged source was cloned over public HTTPS into `~/src/personal-agent-orchestrator` at
commit `799301aad0f12bc3cc855164686d3cbf16f64e02` (PR #1 merge). No repository credentials
were copied to the device and no application dependencies were installed.

Private runtime root `/data/pao` and its new directories are mode 700, owned by the SSH operator:

```text
/data/pao/
  config/
  postgres/
  documents/originals/
  documents/quarantine/
  knowledge/
  memory/
  logs/
  backups/
  browser-profiles/
  workspaces/
```

Additional private directories: `~/.config/pao` and `~/.cache/pao`, mode 700.
The external `~/.config/pao/runtime.conf` contains only `PAO_RUNTIME_ROOT=/data/pao`, mode 600.
No credentials, operational memory, documents or database data were placed there.
Existing PAO paths would have caused setup to stop instead of overwriting them.

Directories reserve responsibilities; they are not initialized databases or working integrations.
Do not run a future container as an arbitrary existing owner against these paths: provision and
verify the intended service UID/mount permissions first. Keep backup/restore tooling external to
source, and use the [persistence contract](../specs/002-durable-persistence/contracts/README.md).

## Not performed

No PAO services started, no database initialized, no models downloaded/loaded, no firewall/network
or unrelated service changes, no credential provisioning and no live-data ingestion. Existing
workloads were left untouched. SSD-local backups do not substitute for off-device recovery.
