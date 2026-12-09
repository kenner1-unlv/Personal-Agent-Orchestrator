# Hardware and service verification gates

- Orin: discover exact identity, RAM, disk/free space, OS/architecture, JetPack/CUDA, container
  runtime and power/restart behavior. No device was contacted during bootstrap.
- Model: confirm license, ARM64 serving support, memory/quantization fit, structured output and
  tool-call quality, context capacity, latency, cancellation and concurrent request limits.
- PostgreSQL/pgvector: test chosen image and extension on target hardware, external storage,
  restrictive service user, backup/restore and migrations. Generic ARM64 CI is not Jetson evidence.
- Network: verify private routing/Tailscale, TLS, owner authentication and worker credentials.
- Windows: verify edition/app APIs, interactive-session availability, pause control and locking.
- Outlook: verify account/tenant Graph permissions, supported edition and incremental sync behavior.
- Codex: inspect current official CLI non-interactive authentication, output format, cancellation,
  budgets and subscription limits before selecting an adapter. No credentials requested here.
- Operations: agree retention, encrypted backups, notification transport, publication license and
  acceptable escalation costs before live deployment. Do not infer them from this scaffold.
