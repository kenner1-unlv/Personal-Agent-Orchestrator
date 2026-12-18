# Research decisions
1. Completion markers contain sender, subject, receivedUtc. Body passages do not expose those
   fields; canonical records hold metadata but are not queryable by runtime.
2. Use original complete.json pointers from accepted manifest; hash/read selected originals with
   existing safe archive reader. Do not trust derived text merely because a row hash matches.
3. Received and sent are different optional fields. Accept timezone-aware ISO instants;
   never use export/mtime as email time. Display names cannot establish SMTP addresses.
4. New immutable metadata generation addresses missing queryability; no body/vector rebuild,
   pool, extra service or full mailbox export. Default-off policy gates adoption.
5. Metadata rank is an additional bounded candidate leg, not an LLM-selected permission/filter.
   Parent identity and original verification remain authoritative. No newest-mail proof from top-k.
