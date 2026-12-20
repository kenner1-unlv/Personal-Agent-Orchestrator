# Data model
Metadata: bounded display sender, optional explicit single mailbox address, subject, independently
labeled received/sent UTC instants, original complete.json Source pointer and message ID.
Candidate identity: hash(version, scope, accepted snapshot). Exact expected message/source membership;
building/ready state. Immutable rows bind normalized fields to source pointer and stable content hash.
Runtime enabled only for complete current candidate; source advance requires a new generation.
Selected original marker bytes are rehashed and normalized result compared before model use.
No original-message/body/passage/vector schema or identity changes.
