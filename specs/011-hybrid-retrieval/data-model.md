# Data model

EmbeddingSpec: pinned model tag/digest/dimension and input/normalization/window versions form
its canonical semantic fingerprint. Batch/timeout/keepalive limits do not change vector identity.
Vector cache: SHA(version,spec,text window) -> immutable float32 vector plus binary checksum;
no original text persisted here. Candidate: scope+accepted snapshot+spec -> expected original
passage set/checksum, dimensions and building/ready state. Passage/window links retain source
pointer, exact original-relative offsets, content key, count/certificate and nonblank eligibility.
Blank windows remain linked but are excluded before cosine max/rank. No copied original body rows.

Readiness: unknown->building->ready only after exact membership/source/mapping/vector coverage
and final current-source CAS. No automatic deletion or old-ready fallback. Scope advance invalidates
search, but identical text/spec vectors can be reused for a new generation.

HybridSettings: defaultdisabled, EmbeddingSpec, explicit calibrated minimum cosine, RRF smoothing
and weights. Embedded in existing private owner-bound policy; cannot be supplied by document/model.
Original body/citation identity, current-source and durable delivery gates remain unchanged.
