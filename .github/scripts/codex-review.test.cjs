const { test } = require('node:test');
const assert = require('node:assert/strict');
const { evaluate } = require('./codex-review.cjs');
const head = 'a'.repeat(40);
const bot = { id: 199175422, login: 'chatgpt-codex-connector[bot]', type: 'Bot' };
const review = { user: bot, commit_id: head, state: 'COMMENTED' };
test('no review and requested-only stay pending', () => {
  assert.equal(evaluate(head, [], []).state, 'pending');
});
test('current genuine review passes; stale, dismissed and spoofed reviews do not', () => {
  assert.equal(evaluate(head, [review], []).state, 'success');
  for (const patch of [{commit_id: 'b'.repeat(40)}, {state: 'DISMISSED'},
    {user: {...bot, id: 1}}, {user: {...bot, type: 'User'}}]) {
    assert.equal(evaluate(head, [{...review, ...patch}], []).state, 'pending');
  }
});
test('changes requested blocks', () => {
  assert.equal(evaluate(head, [{...review, state: 'CHANGES_REQUESTED'}], []).state, 'failure');
});
test('blocking evidence always wins over a clean summary regardless of ordering', () => {
  const summary = unresolved => ({user: bot, body: '<!-- codex-review-state:v1 ' +
    JSON.stringify({code_review: {commit_sha: head, status: 'completed',
      has_unresolved_findings: unresolved}}) + ' -->'});
  const clean = summary(false);
  const blocked = summary(true);
  assert.equal(evaluate(head, [{...review, state: 'CHANGES_REQUESTED'}], [], [clean]).state, 'failure');
  for (const comments of [[clean, blocked], [blocked, clean]]) {
    assert.equal(evaluate(head, [review], [], comments).state, 'failure');
  }
});
test('verified summary needs exact SHA, completed status and explicit resolution state', () => {
  const summary = patch => ({user: bot, body: '<!-- codex-review-state:v1 ' +
    JSON.stringify({code_review: {commit_sha: head, status: 'completed',
      has_unresolved_findings: false, ...patch}}) + ' -->'});
  assert.equal(evaluate(head, [], [], [summary({})]).state, 'success');
  assert.equal(evaluate(head, [], [], [summary({has_unresolved_findings: true})]).state, 'failure');
  for (const patch of [{commit_sha: 'b'.repeat(40)}, {status: 'running'},
    {has_unresolved_findings: null}]) {
    assert.equal(evaluate(head, [], [], [summary(patch)]).state, 'pending');
  }
  assert.equal(evaluate(head, [], [], [{...summary({}), user: {...bot, id: 1}}]).state, 'pending');
  assert.equal(evaluate(head, [], [], [{user: bot, body: '<!-- codex-review-state:v1 {bad} -->'}]).state,
    'pending');
});
test('thumbs-up needs exact head, trusted request author and real Codex identity', () => {
  const request = { body: `@codex review\n\nReview-Head: ${head}`,
    author_association: 'OWNER', reactions: [{user: bot, content: '+1'}] };
  assert.equal(evaluate(head, [], [request]).state, 'success');
  for (const patch of [{body: '@codex review'}, {author_association: 'NONE'},
    {reactions: [{user: bot, content: 'eyes'}]},
    {reactions: [{user: {...bot, id: 1}, content: '+1'}]}]) {
    assert.equal(evaluate(head, [], [{...request, ...patch}]).state, 'pending');
  }
  assert.equal(evaluate('b'.repeat(40), [], [request]).state, 'pending');
});
