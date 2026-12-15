# Data model (no database migration)

- **ContextProfile**: frozen/extra-forbid/strict; supported context window4096..65536, output1..2048,
  margin256..8192, future retrieval reserve0..8192, history0..128, wire bytes1024..4194304,
  output chars1..16384, timeout5..300. At least1024 input units must remain. The selected
  untrusted-content byte budget trims old turns; an independent4MiB preflight ceiling bounds all
  fetched/caller input before selection. Oversized current inputs fail rather than being clipped.
- **ContextSettings**: one resident window and interactive/document profiles. Each profile window
  must fit resident capacity; interactive output is capped at3500 characters.
- **PreparedContext**: transient trusted system + selected complete prior turns + exact current user
  request, conservative estimated units and numeric dropped/duplicate counts. No storage replacement.
- **Existing chat rows**: unchanged. History retrieval only parameterizes its SELECT limit.

No new persistence entities, authorization, approval state or extraction/RAG structures.
