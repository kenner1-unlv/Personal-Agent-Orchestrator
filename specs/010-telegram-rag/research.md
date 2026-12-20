# Research decisions

- Reuse existing ranked body passages, not re-ingestion/new embeddings. Current metadata-only
  overlays already admit exact accepted source versions; original source hashes remain authority.
- Use a dedicated SELECT-only reader: mutable ViewStore uses row locks requiring write privileges.
  Reuse the reviewed exact metadata capture, with original-body verification for selected passages.
- Reuse build_packet/parse_answer and BoltProvider rather than introducing model tools or a new
  agent loop. Explicit deterministic empty-evidence handling repairs the prior synthetic no-evidence gap.
- Default document retrieval for nontrivial questions; whole-input greetings may use ordinary chat.
  Historical assistant messages never become evidence. Latest-sender/exhaustive requests have no
  validated ordering/coverage mechanism and must disclose that limit instead of guessing.
- Private owner-bound standing policy is appropriate for explicitly authorized ongoing read access;
  disabled/default-off and exact file bindings permit revocation without model authority.
- Source/citation checks prove provenance, not general semantic entailment. Measure a simple
  synthetic fact and owner question separately. No new dependency choice requires external research.
