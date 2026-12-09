# Security and disclosure

This repository is public-safe source, not a storage location for the owner's work.
See [security architecture](docs/security.md). No production credentials are needed for development.

## Secrets strategy

Use OS-managed secrets or a private, owner-readable configuration file outside the checkout.
Pass handles to deterministic adapters; models receive neither secret values nor authentication state.
Service accounts must use least privilege. Browser profiles, databases, original documents,
embeddings, mail, policies containing private identities and logs belong outside source.
Restrict runtime directory permissions and backups; encryption/retention decisions precede real data.
Ignore rules are defense in depth, not authorization to store private content in the checkout.

Install hooks with `pre-commit install`. Run `pre-commit run --all-files` before committing.
CI runs the same Gitleaks hook. Configure required checks and protected branches in GitHub
before merging; repository-side configuration alone does not enable those protections.

## Accidental exposure

Stop further disclosure, revoke/rotate the affected credential at its issuer, identify exposure
locations without printing the value, and notify the owner privately. Remove data from working
files, logs and artifacts. Coordinate history rewriting and clone/cache cleanup if committed.
Removing a later commit does not revoke a credential or erase prior exposure.
Do not put vulnerability reports or private incident evidence in public issues.
