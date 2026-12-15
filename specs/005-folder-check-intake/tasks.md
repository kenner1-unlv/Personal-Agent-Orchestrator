# One-shot folder intake delivery

- [x] Specify owner standing-read direction, finite PC checks, future processing and deferred writes.
- [x] Producer detects exact new/changed completed files against acknowledged fingerprints.
- [x] Synthetic regressions cover quiet no-change, changed/new content, incomplete/missing sources,
      source/control isolation and preservation of originals/acknowledged state.
- [ ] Required CI/Codex review and reviewed installation of the producer.
- [ ] Trusted standing folder policy and authenticated PC notices, with no document-supplied authority.
- [ ] Authoritative accepted-content catalog/reuse, verified incremental transfer and durable receipts.
- [ ] Finalized incremental index and bounded local analysis with source-cited outcomes.
- [ ] Registered living-document targets and staged proposals; apply only within explicit write scope.
- [ ] Separately specified reporting-site permissions/adapter when available.

Current implementation is an observation producer only. `accepted=false` and
`notification_sent=false` are deliberate: no intake, analysis, writes or live deployment is implied.
No scheduler/watch service, Outlook execution or arbitrary PC-folder access is enabled.
