# Required CI and Codex review

All changes require a PR to main. Required checks: three Python/platform test jobs, secret scanning,
and `Codex review` from GitHub Actions. The review gate uses only trusted default-branch code and
GitHub metadata; it never runs PR source with its write-scoped token. No paid API key is configured.

CI uses digest-pinned Docker official Python/PostgreSQL images from the
[Docker ECR Public namespace](https://gallery.ecr.aws/docker/) and the pinned v8.24.3 image from
[Gitleaks' official GHCR package](https://github.com/gitleaks/gitleaks/pkgs/container/gitleaks).
This avoids unauthenticated Docker Hub token throttling without storing registry credentials or
skipping recovery/history scans. The Python manifest digest is unchanged from the prior base;
PostgreSQL remains major17. These CI/build references do not update existing deployed services.
Unresolved review conversations also block merge. Admin bypass, force pushes and deletion are disabled.

Request review on each new head using an owner/collaborator GitHub comment:

```text
@codex review

Review-Head: FULL_40_CHARACTER_PR_HEAD_SHA
```

The gate accepts a genuine connector summary with `code_review.commit_sha` matching the full
current head, status `completed` and `has_unresolved_findings: false`; a submitted Codex
COMMENTED/APPROVED review whose commit_id matches the
current PR head, or Codex's thumbs-up on that exact head-bound owner/collaborator request.
It rejects stale/dismissed reviews, lookalike bot identities, requests with no completed response,
and eyes/in-progress reactions. A CHANGES_REQUESTED review fails the gate conservatively.
Resolve findings and push fixes, then request a new review. Review completion is not proof of no bugs.

GitHub does not emit Actions events for reactions. After a thumbs-up-only completion, use Actions →
Codex review gate → Run workflow, enter the PR number, and select **main**, or:

```sh
gh workflow run codex-review.yml --ref main -f pull_request=PR_NUMBER
```

The workflow also rechecks after foundation CI, submitted reviews and PR conversation comments. A
Codex response must come from the genuine connector bot (verified GitHub numeric ID and login).
Enable repository access/code review in [Codex settings](https://chatgpt.com/codex/settings/code-review)
if the connector says it is not configured. This is subscription-backed GitHub review, not a secret
or unofficial subscription-token workflow. Automatic Codex review preferences are separate settings;
the gate enforces completion even when review is requested manually.

Bootstrap exception: the previously empty remote needs one trusted gate-only initial commit on main
before a PR can exist. Application foundation changes remain on their own reviewable PR; no automatic
merge is authorized. Repository admins retain GitHub's ability to edit protection settings, not a merge bypass.

The initial bootstrap's PR-open trigger was refused by GitHub's public-repository
`pull_request_target` policy. Its comment/review/manual paths work and enforce the gate now.
This PR replaces the refused trigger with `workflow_run` for completed foundation CI; it still
checks out only the trusted default branch and never uses CI artifacts or PR source. Until that
change merges, new heads acquire their pending gate when review is requested (or manually rechecked);
an absent required status also blocks merges. The platform policy was not weakened.

Automatic runs execute the default branch gate. A maintainer can explicitly dispatch a reviewed
gate revision before it merges (the bootstrap-repair case); manual runs use the exact selected
revision, not a moving PR ref. Only write-authorized maintainers can dispatch. This is trusted
metadata-gate code, not application execution. Do not dispatch an unreviewed or untrusted revision.
