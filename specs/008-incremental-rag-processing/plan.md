# Incremental processing plan

1. Keep reviewed raw intake/receipts/archive/legacy checkpoint semantics. Independently verify
   the legitimate received delta and acknowledged PC state; no Outlook/export/download-folder action.
2. Add metadata-only `pao_rag` views/members/record/content-identity/delivery/scope tables referencing
   existing `pao_passages` components. Do not normalize/rewrite the already reviewed v1 body store
   or clone unchanged body/GIN data. Same-parent exact-bodySource reuse only; no misattributed IDs.
3. Trusted finite processor reads actual accepted inventory/source map, fingerprints all admitted
   sources, carries unchanged bindings and processes only pending new/changed records. Canonical
   cache uses immutable hashes; old baseline files remain referenced at their trusted location.
4. Initial owner bootstrap imports validated baseline metadata against the CURRENT accepted target,
   reusing its ready legacy component; it does not publish an old checkpoint as current. Ordinary
   processing steps remain small. Retained historical sources stay explicit, not new ordinals.
5. Work publishes/fsyncs canonical artifacts before transactional registration; staged members may
   reference indexed building delta components while the view is building. Finalization requires
   complete components, exact membership, current raw checkpoint and finite deadline in one transaction.
6. Default-current status/search require a trusted expected accepted snapshot and lock/check the
   actual enrolled intake folder row. Search joins selected memberships BEFORE rank/LIMIT. Preserve
   historical views without treating them as fresh. Integrate metadata namespace in recovery.
7. Trusted default-disabled processing policy is separate from FolderSettings to preserve existing
   enrollment/config digests. Fixed identity-only `rag_status`/`rag_step` actions cannot choose paths,
   database or checkpoint. Optional PC `--process-rag` performs at most3 finite steps after raw result;
   raw acceptance stays true even when derived processing is pending/failed. No timer/daemon.
8. Run synthetic privacy, Source/hash, revision, no-copy, deadline/revocation, race/crash/partial,
   mixed-version and disposable recovery tests, Ruff/format/Gitleaks/current-head CI/Codex before
   separate installation. Grant only required new Orin processing table access; no broader PC rights.
   Bootstrap supervised, process accepted real delta, then enable the optional finite follow-through
   under owner policy and verify no-change reuse/currentness. No inference or bot/promotion.

Delivery is stacked on open PR51; do not bypass its merge gates. Installed executable versions,
schema/role actions, raw acceptance, RAG currentness and future model consumer quality are separate.
