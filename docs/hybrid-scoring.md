# Hybrid ranking math and interpretation

[Issue58](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/58) /
[feature011](../specs/011-hybrid-retrieval/spec.md). Formulas below define code behavior, not
measured model accuracy. All vectors/results must already satisfy current scope/source admission.

## 1. Cosine similarity and distance

For finite nonzero query vector q and document-window vector u of the same dimension:

$$s(q,u)=\frac{\sum_i q_i u_i}{\sqrt{\sum_i q_i^2}\sqrt{\sum_i u_i^2}},\quad d(q,u)=1-s(q,u).$$

The client L2-normalizes vectors, so the dot product equals cosine up to floating-point rounding.
Cosine is in [-1,1], distance in [0,2]; neither is a probability. Zero/nonfinite/dimension-mismatched
vectors are rejected, never padded or truncated. PostgreSQL uses its cosine-distance operator.

When original passage p needs several embedding windows, its semantic score is:

$$s_p(q)=\max_{u\in W(p)}s(q,u).$$

One passage enters the semantic list once, even if several windows match. Filter by operator-chosen
calibrated threshold tau, then rank by descending similarity with stable passage-ID ties. Nearest
neighbors always exist; a nearest result alone is NOT evidence of relevance. Calibrate tau only on
the calibration split and freeze it before held-out evaluation. No universal threshold is claimed.

## 2. Reciprocal rank fusion

Let r_K(p) and r_S(p) be one-based ranks in deduplicated keyword and semantic lists of at most20
hits each. Default weights w_K=w_S=1 and smoothing k=60:

$$RRF(p)=\mathbf1[p\in K]\frac{w_K}{k+r_K(p)}+\mathbf1[p\in S]\frac{w_S}{k+r_S(p)}.$$

A missing leg contributes zero, not a fabricated last rank. We do not add raw full-text scores to
cosines: those scales are incomparable. Duplicate IDs are removed before assigning ranks; the same
ID naming conflicting original evidence is an error. Sort by descending RRF, then best present
leg rank, then passage ID. Best8 candidates feed the existing packet's at-most4 whole passages.

Worked synthetic examples:

| Passage | Keyword rank | Semantic rank | RRF |
|---|---:|---:|---:|
| A | 2 | 4 | 1/62 + 1/64 = 0.03175403 |
| B | 1 | missing | 1/61 = 0.01639344 |
| C | missing | 1 | 1/61 = 0.01639344 |

A outranks B/C. B and C tie until the deterministic ID comparison. **0.03175 does not mean3.175%
confidence**, nor does a high cosine mean a fact is true. Negation/corrections still require the
original evidence and answer-quality evaluation.

## 3. Retrieval quality, not parent-ID coincidence

Each synthetic question q has required fact anchors A(q): original message/body identity and exact
character ranges. An anchor is covered only if a verified returned passage contains its full span.
A wrong chunk from the correct email does not count.

$$Recall@8(q)=\frac{|\{a\in A(q):a\text{ covered by top8}\}|}{|A(q)|}.$$

Hit@8 is1 if any required anchor is covered, else0. MRR@8 is1/r for the first covering passage rank
r, else0. Report arithmetic means and sample counts separately for calibration and held-out cases.
Absent questions have no recall denominator: report their nonempty-result false-positive rate
separately. `packet_recall` applies the same anchor-coverage formula after the actual whole-packet
budget selects at most4 passages (benchmark profile16384 context/2048 output). A fact at rank5
counts for Recall@8 but not for packet recall if it is omitted; source retrieval alone is not
success unless the evidence reaches Bolt. Report absent packet nonempty rate separately too.

Proposed adoption target: held-out Recall@8 >=90% and improvement over keyword-only retrieval,
plus zero stale/cross-scope acceptance. Real answer correctness/citations, missing-evidence Bolt
call count, latency, memory and model eviction are separate measurements. Fake vectors may test
these computations but cannot demonstrate actual semantic retrieval or Bolt accuracy.
