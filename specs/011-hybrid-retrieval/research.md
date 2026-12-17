# Research and decisions

- Official Ollama /api/embed defaults truncate=true; explicitly send false and exact dimension;
  read /api/tags digest before and after under one total deadline. Never pull a missing model or
  follow remote redirects/fallback. [API](https://docs.ollama.com/api/embed), [tags](https://docs.ollama.com/api/tags).
- Google model card specifies2048-token input,768 output and retrieval query/document prefixes.
  Task-specific formatting is versioned; conservative fixed windows leave headroom but server
  overflow still fails, never clips. Gemma license/terms apply; no weights downloaded by this PR.
  [Primary model card](https://huggingface.co/google/embeddinggemma-300m).
- pgvector1.0.0 official tag resolves commit5ffa949c3f286ec8fe3b37ec4c17dd24d2522afc. Codeload
  SHA256da29e434fa3eca443878bd6f7995b1ed9479130185a83d5e8dd7214e940dc247 was verified;
  Dockerfile builds on existing pinned PG17 image with no host-native CPU optimization flags.
  PostgreSQL license retained. [Source](https://github.com/pgvector/pgvector).
- Exact cosine first; approximate indexing adds scoped-recall risks without current latency evidence.
  Versioned vector content is shared, candidate links are metadata only; no body/vector cloning per generation.
- Similarity is not relevance proof: explicit threshold must be calibrated before hybrid enablement.
  Similarity/rank values are not probabilities. Missing threshold or incomplete generation fails closed.
- Blank-only windows preserve source coverage but cannot affect semantic ranks. Heavy validation
  must not hold folder locks that interfere with existing intake. Original selected bytes are rehashed
  after fusion, not all40 candidates before ranking.
- Real embedding/Orin evidence is currently absent; fake-vector oracle scores only test code/math,
  not the probability of answering owner questions. No new infrastructure beyond PG extension.
