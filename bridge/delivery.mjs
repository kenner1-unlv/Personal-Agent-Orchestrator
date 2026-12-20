import { BridgeError } from './host-client.mjs';
import { messageFor, summaryFrom, validateHandoff } from './handoff.mjs';

function sameTurn(turn, h, message) {
  if (turn?.id !== h.turn_id) return false;
  if (turn.message?.text !== message) throw new BridgeError('turn_identity_conflict');
  return true;
}

async function chatSnapshot(connection) {
  const { result } = await connection.client.subscribe(connection.chat, { view: { turns: 8 } });
  const state = result.snapshot?.state;
  if (result.snapshot?.resource !== connection.chat || state?.resource !== connection.chat
      || !Array.isArray(state.turns)) throw new BridgeError('chat_snapshot_invalid');
  return state;
}

// One host connection and one turn. No retries, session creation, tool confirmations or approvals.
export async function deliver(connection, packet, config, wire, { timeoutMs = 30000 } = {}) {
  if (!Number.isInteger(timeoutMs) || timeoutMs < 10 || timeoutMs > 120000) throw new BridgeError('bridge_timeout_invalid');
  const h = packet.handoff;
  validateHandoff(h, packet.handoff_sha256, config);
  if (!config.dispatch_enabled || !packet.dispatch_enabled) return { code: 'bridge_dispatch_disabled' };
  if (!['pending', 'dispatch_started', 'accepted'].includes(packet.state)) throw new BridgeError('handoff_state_invalid');
  const message = messageFor(h, packet.handoff_sha256, config.role_text);
  if (Buffer.byteLength(message)>64000) throw new BridgeError('bridge_prompt_budget_exceeded');
  const scope = { run_id: h.run_id, handoff_sha256: packet.handoff_sha256, turn_id: h.turn_id };
  const clientId = 'pao-filebot-' + h.run_id.replaceAll('-', '');
  const events = connection.client.events();
  let timer;
  try {
    const state = await chatSnapshot(connection);
    const prior = state.turns.find(t => t.id === h.turn_id);
    const active = state.activeTurn?.id === h.turn_id ? state.activeTurn : null;
    if (prior || active) {
      // Native durable turn observation can reconcile a lost echo. Exact message is required.
      sameTurn(prior ?? active, h, message);
      if (packet.state === 'pending') throw new BridgeError('turn_without_dispatch_record');
      await wire('ack', scope);
      if (prior?.state === 'complete') {
        const summary = summaryFrom(prior, h, packet.handoff_sha256, message);
        await wire('summary', { ...scope, summary });
        return { code: 'bridge_summary_received' };
      }
      return { code: 'bridge_turn_observed' };
    }
    // Absence from a bounded history window is never permission to re-dispatch.
    if (packet.state !== 'pending') return { code: 'bridge_reconciliation_required' };
    if (state.activeTurn || state.queuedMessages?.length || state.draft?.text
        || state.backgroundWork?.length || !(state.status & 1) || (state.status & 8) || (state.status & 64)) {
      return { code: 'bridge_chat_busy' };
    }
    const permit = await wire('begin', scope);
    if (permit?.code !== 'dispatch_permitted' || permit.client_id !== clientId || permit.client_seq !== 1) {
      throw new BridgeError('dispatch_permit_invalid');
    }
    // Orin commit occurred before this notification. Its return value is NOT an acknowledgment.
    connection.client.dispatch(connection.chat, {
      type: 'chat/turnStarted', turnId: h.turn_id, startedAt: new Date().toISOString(),
      message: { text: message, origin: { kind: 'tool' } },
    }, 1);
    const deadline = new Promise(resolve => { timer = setTimeout(() => resolve(null), timeoutMs); });
    let accepted = false;
    for (let count = 0; count < 10000; count++) {
      const next = await Promise.race([events.next(), deadline]);
      if (!next || next.done) return { code: accepted ? 'bridge_summary_pending' : 'bridge_handoff_uncertain' };
      const { channel, event } = next.value;
      if (channel !== connection.chat || event.type !== 'action') continue;
      const envelope = event.params;
      const action = envelope.action;
      if (envelope.channel !== connection.chat || action?.turnId !== h.turn_id) continue;
      if (action.type === 'chat/turnStarted') {
        if (envelope.rejectionReason || envelope.origin?.clientId !== clientId || envelope.origin?.clientSeq !== 1
            || action.message?.text !== message) return { code: 'bridge_handoff_uncertain' };
        await wire('ack', scope);
        accepted = true;
      }
      if (action.type === 'chat/turnComplete') {
        // No completed summary is accepted without independent host acceptance evidence.
        if (!accepted) return { code: 'bridge_handoff_uncertain' };
        const final = await chatSnapshot(connection);
        const turn = final.turns.find(t => t.id === h.turn_id);
        const summary = summaryFrom(turn, h, packet.handoff_sha256, message);
        await wire('summary', { ...scope, summary });
        return { code: 'bridge_summary_received' };
      }
      if (['chat/error', 'chat/turnCancelled', 'chat/inputRequested', 'chat/toolCallAuthRequired'].includes(action.type)) {
        return { code: 'bridge_owner_attention_required' };
      }
    }
    return { code: 'bridge_event_budget_exceeded' };
  } finally {
    clearTimeout(timer);
    await events.return?.();
  }
}
