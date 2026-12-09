// Metadata only. This file must be loaded from the trusted default branch, never the PR.
const BOT_ID = 199175422;
const BOT_LOGIN = 'chatgpt-codex-connector[bot]';
const isCodex = user => user?.id === BOT_ID && user?.login === BOT_LOGIN && user?.type === 'Bot';

function evaluate(head, reviews, requests, comments = []) {
  const current = reviews.filter(r => isCodex(r.user) && r.commit_id === head);
  if (current.some(r => r.state === 'CHANGES_REQUESTED')) {
    return { state: 'failure', description: 'Codex requested changes on the current head.' };
  }
  let cleanSummary = false;
  // The connector's live summary includes a full SHA; do not infer success from prose.
  for (const comment of comments.filter(c => isCodex(c.user))) {
    const match = comment.body?.match(/<!-- codex-review-state:v1 (\{[^\n]*\}) -->/);
    if (!match) continue;
    let state;
    try { state = JSON.parse(match[1]).code_review; } catch { continue; }
    if (state?.commit_sha !== head || state.status !== 'completed') continue;
    if (state.has_unresolved_findings === true) {
      return { state: 'failure', description: 'Codex has unresolved findings on this head.' };
    }
    if (state.has_unresolved_findings === false) {
      cleanSummary = true;
    }
  }
  if (cleanSummary) {
    return { state: 'success', description: 'Codex completed review of this head; no unresolved findings.' };
  }
  if (current.some(r => ['APPROVED', 'COMMENTED'].includes(r.state))) {
    return { state: 'success', description: 'Codex reviewed this head; resolve all review threads.' };
  }
  if (requests.some(c => c.body === `@codex review\n\nReview-Head: ${head}` &&
      ['OWNER', 'MEMBER', 'COLLABORATOR'].includes(c.author_association) &&
      c.reactions.some(r => isCodex(r.user) && r.content === '+1'))) {
    return { state: 'success', description: 'Codex completed this head review with a thumbs-up.' };
  }
  return { state: 'pending', description: 'Awaiting a completed Codex review of the current head.' };
}

async function run({ github, context, core }) {
  const { owner, repo } = context.repo;
  let number = context.payload.pull_request?.number || context.payload.issue?.number ||
    Number(context.payload.inputs?.pull_request);
  if (context.payload.workflow_run) {
    const associated = await github.paginate(github.rest.repos.listPullRequestsAssociatedWithCommit,
      { owner, repo, commit_sha: context.payload.workflow_run.head_sha, per_page: 100 });
    number = associated.find(pr => pr.state === 'open' &&
      pr.head.sha === context.payload.workflow_run.head_sha)?.number;
  }
  if (!number || (context.payload.issue && !context.payload.issue.pull_request)) return;
  const { data: pr } = await github.rest.pulls.get({ owner, repo, pull_number: number });
  if (pr.state !== 'open') return;
  const head = pr.head.sha;
  const reviews = await github.paginate(github.rest.pulls.listReviews,
    { owner, repo, pull_number: number, per_page: 100 });
  const comments = await github.paginate(github.rest.issues.listComments,
    { owner, repo, issue_number: number, per_page: 100 });
  const requests = [];
  for (const comment of comments.filter(c => c.body === `@codex review\n\nReview-Head: ${head}`)) {
    const reactions = await github.paginate(github.rest.reactions.listForIssueComment,
      { owner, repo, comment_id: comment.id, per_page: 100 });
    requests.push({ ...comment, reactions });
  }
  const result = evaluate(head, reviews, requests, comments);
  // Re-read head before publishing: never attach an old review to a newer commit.
  const { data: latest } = await github.rest.pulls.get({ owner, repo, pull_number: number });
  if (latest.head.sha !== head) throw new Error('PR changed during review evaluation; rerun gate.');
  await github.rest.repos.createCommitStatus({ owner, repo, sha: head,
    context: 'Codex review', ...result,
    target_url: `${context.serverUrl}/${owner}/${repo}/pull/${number}` });
  core.info(`${head}: ${result.state}: ${result.description}`);
}

module.exports = { evaluate, run };
