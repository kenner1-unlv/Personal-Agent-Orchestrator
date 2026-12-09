# Required CI and Codex review

All changes require a PR to main. Required checks: three Python/platform test jobs, secret scanning,
and `Codex review` from GitHub Actions. The review gate uses only trusted default-branch code and
GitHub metadata; it never runs PR source with its write-scoped token. No paid API key is configured.
Unresolved review conversations also block merge. Admin bypass, force pushes and deletion are disabled.

Request review on each new head using an owner/collaborator GitHub comment:

```text
@codex review

Review-Head: FULL_40_CHARACTER_PR_HEAD_SHA
```

The gate accepts a submitted Codex COMMENTED/APPROVED review whose commit_id matches the
current PR head, or Codex's thumbs-up on that exact head-bound owner/collaborator request.
It rejects stale/dismissed reviews, lookalike bot identities, requests with no completed response,
and eyes/in-progress reactions. A CHANGES_REQUESTED review fails the gate conservatively.
Resolve findings and push fixes, then request a new review. Review completion is not proof of no bugs.

GitHub does not emit Actions events for reactions. After a thumbs-up-only completion, use Actions →
Codex review gate → Run workflow, enter the PR number, and select **main**, or:

```sh
gh workflow run codex-review.yml --ref main -f pull_request=PR_NUMBER
```

The workflow also rechecks on PR updates, submitted reviews and PR conversation comments. A
Codex response must come from the genuine connector bot (verified GitHub numeric ID and login).
Enable repository access/code review in [Codex settings](https://chatgpt.com/codex/settings/code-review)
if the connector says it is not configured. This is subscription-backed GitHub review, not a secret
or unofficial subscription-token workflow. Automatic Codex review preferences are separate settings;
the gate enforces completion even when review is requested manually.

Bootstrap exception: the previously empty remote needs one trusted gate-only initial commit on main
before a PR can exist. Application foundation changes remain on their own reviewable PR; no automatic
merge is authorized. Repository admins retain GitHub's ability to edit protection settings, not a merge bypass.
