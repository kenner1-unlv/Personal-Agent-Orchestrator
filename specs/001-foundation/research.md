# Research and decisions

Verified 2026-12-09 using official sources:
- [pytest getting started](https://docs.pytest.org/en/stable/getting-started.html): isolated environment
  and ordinary pytest invocation. pytest is MIT licensed.
- [Gitleaks upstream](https://github.com/gitleaks/gitleaks): established scanner, pre-commit hook,
  directory scanning and redacted reports. Gitleaks is MIT licensed. Pin v8.24.3 for reproducibility,
  not a claim of latest release.
- [PostgreSQL SELECT](https://www.postgresql.org/docs/current/sql-select.html): row locking and
  SKIP LOCKED available for future queue claiming; current core uses FOR UPDATE. PostgreSQL
  license permits reuse; PostgreSQL 17 chosen as a conservative test baseline.

- [Pydantic documentation](https://docs.pydantic.dev/latest/) and
  [Psycopg installation](https://www.psycopg.org/psycopg3/docs/basic/install.html) checked for
  validation and binary-install guidance. Current Psycopg documentation describes a development
  release, so installed release metadata and local tests are the version-specific evidence.

Installed local metadata: Pydantic 2.14.4 (MIT), Psycopg/psycopg-binary 3.3.10 (LGPL-3.0-only),
pytest 9.2.0 (MIT). These are dependency licenses, not the license for PAO.
Pydantic, Psycopg and their binary distributions need final target-device verification. No inference,
FastAPI, Playwright, SvelteKit or pgvector package is selected/installed solely for scaffolding.
Psycopg licensing must be included in eventual distribution review; PAO's license remains undecided.

Unknown hardware/service facts are explicit deployment gates in
[deployment verification](../../docs/deployment-verification.md), not assumptions used by code.
Spec Kit was already installed; its bundled Codex/PowerShell planning infrastructure was initialized
locally without adding another planning framework. Semantic editing service failed because it
requires PowerShell 7; standard file editing and executable checks remain available.
