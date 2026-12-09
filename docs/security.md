# Security foundation and remaining gates

Implemented: deny-by-default synthetic dispatcher, Pydantic extra-field rejection, immutable
contracts, completion guard, allowlisted diagnostic events, outside-source path validation,
ignore rules, placeholder configuration, Gitleaks pre-commit and CI definitions.
Diagnostics intentionally accept only task UUID and fixed event codes, not raw exceptions,
prompts, mail or credentials. This avoids attempting incomplete regex sanitization of arbitrary data.

Not implemented: API authentication, worker authentication/enrollment, authorization by resource,
approval lifecycle, attachment quarantine/type validation, cloud egress controls, OS secret store,
retention/encryption/backup policy, and adversarial live-service validation. Do not use with real data.
The runtime path validator is a configuration guard, not an OS sandbox; permissions and symlink
ownership must be enforced at deployment. No generic remote shell capability is exposed.

Before real ingestion: threat-model archive traversal, executable attachments, macro execution,
prompt injection, path manipulation, malicious retrieval and confused-deputy tool use. Originals
must remain inert, outside source and separate from executable skills. Scan staged content and
history before publication. Gitleaks is not a private-document detector; review files manually too.

Repository protections need owner-side GitHub configuration. No visibility, branch protection,
release, remote service or production permission has been changed by this bootstrap.
