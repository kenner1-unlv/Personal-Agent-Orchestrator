import test from 'node:test';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { fingerprint, messageFor, summaryFrom, validateHandoff } from './handoff.mjs';
import { deliver } from './delivery.mjs';
import { runOnce } from './worker.mjs';

export function fixture() {
  const config = { session_uri: 'ahp-session:/' + randomUUID(), policy_sha256: 'a'.repeat(64), dispatch_enabled: true };
  const h = {
    run_id: randomUUID(), policy_sha256: config.policy_sha256, session_uri: config.session_uri,
    turn_id: randomUUID(), requires_owner_review: true, external_replies_allowed: false,
    inventory_upload_allowed: false, source_outcomes: { outlook: 'archive_verified' },
    sources: [{ reference_id: 'synthetic-email', source_id: 'outlook', archive_id: randomUUID(),
      object_ref: 'synthetic-object', intake_receipt_sha256: 'b'.repeat(64), manifest_sha256: 'c'.repeat(64),
      content_sha256: 'd'.repeat(64), source_date: null, collected_at: '2026-12-19T20:00:00Z',
      byte_size: 25, receipt_verified: true }],
  };
  return { config, packet: { handoff: h, handoff_sha256: fingerprint(h), state: 'pending', dispatch_enabled: true } };
}

function fake(packet, options = {}) {
  const h = packet.handoff;
  const chat = 'ahp-chat:/' + randomUUID();
  const clientId = 'pao-filebot-' + h.run_id.replaceAll('-', '');
  const message = messageFor(h, packet.handoff_sha256);
  const summary = {
    run_id: h.run_id, handoff_sha256: packet.handoff_sha256,
    items: [{ kind: 'decision', text: 'Review synthetic receipt.', source_refs: ['synthetic-email'] }],
    duplicates_skipped: 0, ledger_reused: true, external_replies_sent: false,
    inventory_upload_recorded: false, owner_review_required: true,
  };
  const turn = { id: h.turn_id, message: { text: message }, state: 'complete',
    responseParts: [{ kind: 'markdown', id: 'synthetic-response', content: JSON.stringify(summary) }] };
  let state = { resource: chat, status: 1, turns: [], ...options.state };
  const events = [];
  const calls = [];
  let count = 0;
  const connection = { chat, client: {
    events: () => ({
      next: async () => events.length ? { value: events.shift(), done: false } : new Promise(() => {}),
      return: async () => ({ done: true }),
    }),
    subscribe: async () => ({ result: { snapshot: { resource: chat, state } } }),
    dispatch: (channel, action, seq) => {
      count++;
      calls.push('dispatch');
      const envelope = { channel, action, origin: { clientId, clientSeq: seq }, serverSeq: 1, ...options.envelope };
      if (!options.noEcho) events.push({ channel, event: { type: 'action', params: envelope } });
      if (!options.noComplete) {
        state = { ...state, turns: [turn] };
        events.push({ channel, event: { type: 'action', params: { channel, action: { type: 'chat/turnComplete', turnId: h.turn_id } } } });
      }
    },
  } };
  const wire = async (action, fields) => {
    calls.push(action);
    if (options.failAt === action) throw Error('private transport details must not be logged');
    if (action === 'begin') return { code: 'dispatch_permitted', client_id: clientId, client_seq: 1 };
    if (action === 'summary') assert.deepEqual(fields.summary, summary);
    return {};
  };
  return { connection, wire, calls, turn, summary, message, setState: s => { state = s; }, count: () => count };
}

test('durable begin precedes send; host echo precedes summary', async () => {
  const { config, packet } = fixture();
  const f = fake(packet);
  assert.equal((await deliver(f.connection, packet, config, f.wire)).code, 'bridge_summary_received');
  assert.deepEqual(f.calls, ['begin', 'dispatch', 'ack', 'summary']);
});

test('no blind retry after lost echo; absence from bounded history stays uncertain', async () => {
  const { config, packet } = fixture();
  const f = fake(packet, { noEcho: true, noComplete: true });
  assert.equal((await deliver(f.connection, packet, config, f.wire, { timeoutMs: 15 })).code, 'bridge_handoff_uncertain');
  packet.state = 'dispatch_started';
  assert.equal((await deliver(f.connection, packet, config, f.wire)).code, 'bridge_reconciliation_required');
  assert.equal(f.count(), 1);
  assert.deepEqual(f.calls, ['begin', 'dispatch']);
});

test('restart reconciles exact retained turn without a second dispatch', async () => {
  const { config, packet } = fixture();
  const f = fake(packet);
  packet.state = 'dispatch_started';
  f.setState({ resource: f.connection.chat, status: 1, turns: [f.turn] });
  assert.equal((await deliver(f.connection, packet, config, f.wire)).code, 'bridge_summary_received');
  assert.deepEqual(f.calls, ['ack', 'summary']);
  assert.equal(f.count(), 0);
});

for (const state of [{ activeTurn: { id: 'other' } }, { queuedMessages: [{}] }, { draft: { text: 'owner draft' } }, { status: 24 }, { backgroundWork: [{}] }]) {
  test('busy chat remains pending: ' + Object.keys(state)[0], async () => {
    const { config, packet } = fixture();
    const f = fake(packet, { state });
    assert.equal((await deliver(f.connection, packet, config, f.wire)).code, 'bridge_chat_busy');
    assert.deepEqual(f.calls, []);
  });
}

test('begin failure cannot send; forged echo cannot acknowledge', async () => {
  const { config, packet } = fixture();
  const f = fake(packet, { failAt: 'begin' });
  await assert.rejects(deliver(f.connection, packet, config, f.wire));
  assert.equal(f.count(), 0);
  const wrong = fake(packet, { envelope: { origin: { clientId: 'not-the-bridge', clientSeq: 1 } } });
  assert.equal((await deliver(wrong.connection, packet, config, wrong.wire)).code, 'bridge_handoff_uncertain');
  assert.deepEqual(wrong.calls, ['begin', 'dispatch']);
});

test('complete event without host acceptance does not authorize a summary', async () => {
  const { config, packet } = fixture();
  const f = fake(packet, { noEcho: true });
  assert.equal((await deliver(f.connection, packet, config, f.wire)).code, 'bridge_handoff_uncertain');
  assert.deepEqual(f.calls, ['begin', 'dispatch']);
});

test('local and Orin disable gates prevent connection or dispatch', async () => {
  const { config, packet } = fixture();
  config.dispatch_enabled = false;
  assert.equal((await runOnce(config, async () => packet)).code, 'bridge_dispatch_disabled');
  config.dispatch_enabled = true;
  packet.dispatch_enabled = false;
  const f = fake(packet);
  assert.equal((await deliver(f.connection, packet, config, f.wire)).code, 'bridge_dispatch_disabled');
  assert.equal(f.count(), 0);
});

test('scope, permission and digest tampering fail before dispatch', () => {
  const { config, packet } = fixture();
  for (const patch of [{ session_uri: 'ahp-session:/' + randomUUID() }, { external_replies_allowed: true },
    { inventory_upload_allowed: true }, { requires_owner_review: false }, { policy_sha256: 'b'.repeat(64) }]) {
    const h = { ...packet.handoff, ...patch };
    assert.throws(() => validateHandoff(h, fingerprint(h), config));
  }
  assert.throws(() => validateHandoff(packet.handoff, '0'.repeat(64), config));
});

test('completed output is exact-run only, source-bound and rejects side-effect claims', () => {
  const { packet } = fixture();
  const f = fake(packet);
  for (const patch of [{ run_id: randomUUID() }, { external_replies_sent: true }, { inventory_upload_recorded: true },
    { items: [{ kind: 'decision', text: 'invented', source_refs: ['not-in-this-run'] }] }]) {
    const turn = { ...f.turn, responseParts: [{ kind: 'markdown', content: JSON.stringify({ ...f.summary, ...patch }) }] };
    assert.throws(() => summaryFrom(turn, packet.handoff, packet.handoff_sha256, f.message));
  }
  assert.throws(() => summaryFrom({ ...f.turn, message: { text: 'different run' } }, packet.handoff, packet.handoff_sha256, f.message));
  assert.throws(() => summaryFrom({ ...f.turn, responseParts: [{ kind: 'reasoning', content: JSON.stringify(f.summary) }] }, packet.handoff, packet.handoff_sha256, f.message));
});

test('canonical hashing is stable across property order and unicode', () => {
  assert.equal(fingerprint({ b: 2, a: 'synthetic' }), fingerprint({ a: 'synthetic', b: 2 }));
  // Same synthetic fixture is asserted independently by Python.
  assert.equal(fingerprint({ a: '\u00e9' }), '57e512a1ff02f75e939e93d2196b8d29ad3721b70ce25a601402d26410f453a2');
});
