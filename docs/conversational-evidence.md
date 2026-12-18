# Natural answers and sources on request

[Issue63](https://github.com/kenner1-unlv/Personal-Agent-Orchestrator/issues/63) /
[feature013](../specs/013-conversational-evidence/spec.md). Reviewed9580a88 is active in a supervised
[native trial](conversational-evidence-live-validation.md); actual owner acceptance remains pending.

Default Telegram display contains the conversational answer, not the internal hash/range footer.
The full original-verified reply remains private in the existing conversation store, and the
delivery guard authorizes that exact stored result BEFORE rendering. This is presentation
separation, not removal of evidence, source verification or authority checks. No schema change.

Ask `/sources`, “Where did you get that?” or “Can I see the sources?” for the immediately preceding
sent answer. Queued/uncertain/failed answers cannot become source references. A newer answer with
no source does not cause fallback to an unrelated older answer. Source lookup validates the
recorded identifiers/ranges and rehashes current authorized body/metadata originals, then presents
sender/subject/labeled times without generated technical identifiers. Changed or unavailable
references refuse; no model call or fresh guessed relevance search supplies replacement sources.

Short explicit follow-ups can carry one bounded prior OWNER question into retrieval. Prior assistant
assertions are not evidence. The current component request remains primary; stable word priority
for explicit follow-ups reorders existing verified candidates only and makes no general semantic
recall guarantee. Trusted instructions require distinct component facts, partial-support disclosure
and a concise clarification when ambiguous, not substitution of a related item's date.

Context is budgeted against the actual reader's32-term tokenizer, including explanatory labels;
only optional prior question text can shorten. Recency/exhaustive limitations inspect untrimmed
effective owner context BEFORE retrieval, so a follow-up cannot bypass them through truncation.

Native synthetic testing found that instructions alone still let Bolt choose the first component
for a broad group question. A narrow deterministic cue now clarifies before inference when short
single-date passages have differing details, a shared query topic and no requested distinguishing
term. It does not extract a timeline, claim the dates are arrival facts, handle complex quoted
chains, or guarantee general ambiguity detection. Specific requested-item queries bypass that cue.

Native audit word overlap alone does not establish that the exact intended correspondence/fact was
selected. Synthetic model/component and owner actual usefulness tests remain adoption gates.
No cloud/tools, attachment parsing, new read scope, uncertain retry or queue-barrier relaxation.
Uncertain delivery recovery is separately tracked in issue62; this feature does not implement it.
