# Context adapter/configuration contract

Optional private TOML settings retain all existing required keys and add an `[inference]` table:
resident_context_tokens, `[inference.interactive]` and `[inference.document]` profiles. Unknown
keys/types/out-of-bound combinations are rejected before provider startup. No secrets are embedded
in examples; old settings without this table retain4096/512 defaults.

`BoltProvider.reply(messages, max_output_tokens=None, profile_name="interactive")` accepts only
user/assistant complete prior turns ending in the current user request. It builds its own trusted
system message. Extra fields/tools/system-role injection are rejected. Default output capacity comes
from the selected profile; requests exceeding it fail rather than silently clamp.

`infer(InferenceRequest)` uses the document profile and preserves the existing provider interface.
Both paths share one concurrency slot and one resident num_ctx. Only loopback HTTP remains allowed.
HTTP requests carry truncate=false, shift=false, think=false and no tools. A result must be complete,
stop normally, contain no tool calls and fit its profile's character bound.

`ChatStore(..., history_turns=64)` bounds prior complete-turn fetch to0..128 plus current; it does
not trim or modify stored originals. Provider-side selection enforces the final context budget.
Existing Telegram send/store limits remain3500 characters; larger document results are not a new
permission to publish them.

The benchmark is opt-in synthetic code, not production startup. Required windows and three retrieval
repeats are bounded; no schema/model/default/service changes are made. No automatic deployment.
