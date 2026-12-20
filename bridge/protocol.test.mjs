// Actual SDK/WebSocket-over-local-socket test; synthetic host/session/source only.
import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import { WebSocketServer } from 'ws';
import { connectEndpoint } from './host-client.mjs';
import { deliver } from './delivery.mjs';
import { fingerprint, messageFor } from './handoff.mjs';

test('official SDK negotiates, receives exact host echo and returns bounded run summary', async t => {
  const session = 'ahp-session:/' + randomUUID();
  const chat = 'ahp-chat:/' + randomUUID();
  const h = {
    run_id: randomUUID(), turn_id: randomUUID(), session_uri: session, policy_sha256: 'a'.repeat(64),
    requires_owner_review: true, external_replies_allowed: false, inventory_upload_allowed: false,
    source_outcomes: { outlook: 'archive_verified' }, sources: [{ reference_id: 'synthetic-email',
      source_id: 'outlook', object_ref: 'synthetic-object', archive_id: randomUUID(),
      manifest_sha256: 'b'.repeat(64), content_sha256: 'c'.repeat(64), intake_receipt_sha256: 'd'.repeat(64),
      collected_at: '2026-12-19T20:00:00Z', source_date: null, byte_size: 25, receipt_verified: true }],
  };
  const sha = fingerprint(h);
  const packet = { handoff: h, handoff_sha256: sha, state: 'pending', dispatch_enabled: true };
  const summary = { run_id: h.run_id, handoff_sha256: sha, items: [], duplicates_skipped: 1,
    ledger_reused: true, external_replies_sent: false, inventory_upload_recorded: false, owner_review_required: true };
  const clientId = 'pao-filebot-' + h.run_id.replaceAll('-', '');
  let turn;
  let initialized;
  let dispatched = 0;
  const token = randomUUID() + randomUUID(); // Synthetic, never emitted even on failure.
  const socketPath = process.platform === 'win32' ? '\\\\.\\pipe\\pao-test-' + randomUUID()
    : path.join(os.tmpdir(), 'pao-' + randomUUID() + '.sock');
  const server = http.createServer();
  const wss = new WebSocketServer({ noServer: true });
  server.on('upgrade', (req, socket, head) => {
    if (new URL(req.url, 'http://localhost').searchParams.get('tkn') !== token) {
      socket.end('HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n');
      return;
    }
    wss.handleUpgrade(req, socket, head, ws => wss.emit('connection', ws, req));
  });
  wss.on('connection', ws => ws.on('message', data => {
    const msg = JSON.parse(data.toString());
    if (msg.method === 'initialize') {
      initialized = msg.params.clientId;
      ws.send(JSON.stringify({ jsonrpc: '2.0', id: msg.id, result: { protocolVersion: '1.0.0' } }));
    } else if (msg.method === 'subscribe') {
      const resource = msg.params.channel;
      const state = resource === chat ? { resource: chat, status: 1, turns: turn ? [turn] : [] }
        : { chats: [{ resource: chat }], defaultChat: chat };
      ws.send(JSON.stringify({ jsonrpc: '2.0', id: msg.id, result: { snapshot: { resource, state, fromSeq: 0 } } }));
    } else if (msg.method === 'dispatchAction') {
      dispatched++;
      const action = msg.params.action;
      turn = { id: action.turnId, message: action.message, state: 'complete',
        responseParts: [{ kind: 'markdown', id: 'synthetic-part', content: JSON.stringify(summary) }] };
      ws.send(JSON.stringify({ jsonrpc: '2.0', method: 'action', params: { channel: chat, action,
        origin: { clientId: initialized, clientSeq: msg.params.clientSeq }, serverSeq: 1 } }));
      ws.send(JSON.stringify({ jsonrpc: '2.0', method: 'action', params: { channel: chat,
        action: { type: 'chat/turnComplete', turnId: action.turnId, duration: 1 }, serverSeq: 2 } }));
    }
  }));
  await new Promise((resolve, reject) => { server.once('error', reject); server.listen(socketPath, resolve); });
  t.after(async () => {
    for (const ws of wss.clients) ws.terminate();
    await new Promise(resolve => wss.close(resolve));
    await new Promise(resolve => server.close(resolve));
  });
  const endpoint = { connectionToken: token, endpoint: { type: 'socket', path: socketPath } };
  await assert.rejects(connectEndpoint({ ...endpoint, connectionToken: 'wrong-synthetic-token' }, clientId),
    error => error.code === 'host_connection_unavailable' && !error.message.includes(token));
  const connection = { ...await connectEndpoint(endpoint, clientId), chat };
  t.after(() => connection.client.shutdown());
  assert.equal(connection.protocolVersion, '1.0.0');
  const calls = [];
  const result = await deliver(connection, packet,
    { session_uri: session, policy_sha256: h.policy_sha256, dispatch_enabled: true },
    async (action, fields) => {
      calls.push(action);
      if (action === 'begin') return { code: 'dispatch_permitted', client_id: clientId, client_seq: 1 };
      if (action === 'summary') assert.deepEqual(fields.summary, summary);
      return {};
    }, { timeoutMs: 1000 });
  assert.equal(result.code, 'bridge_summary_received');
  assert.equal(turn.message.text, messageFor(h, sha));
  assert.equal(dispatched, 1);
  assert.deepEqual(calls, ['begin', 'ack', 'summary']);
});
