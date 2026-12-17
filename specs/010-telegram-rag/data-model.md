# Data model

RetrievalPolicy: version1, enabled=false, enrolled scope UUID, reader credential-file path,
original archive root, paired-owner file SHA256. Trusted private files outside source, owner-only.
Bindings retain hashes of policy, main settings, owner and reader file; edits revoke current process.

Snapshot: existing accepted raw inventory + ready exact RAG membership; no new persistence schema.
Hit: existing passage ID, message ID, body source pointer/SHA, original character range and text.
Packet: existing validated citations + bounded untrusted prompt; omitted hits disclosed.
Answer: status answered/missing/conflict, concise text, supplied citation labels. Invalid unsupported
citations discarded with whole answer; missing/no evidence uses fixed response. Existing ChatStore
persists generated/outgoing/delivered/uncertain state and pause/cancel nonce without modification.
