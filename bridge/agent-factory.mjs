// One client-chosen session per Orin run. No account tools or approvals supplied here.
import { createHash } from 'node:crypto';
import { fingerprint } from './handoff.mjs';
import { BridgeError, connectEndpoint } from './host-client.mjs';

async function snapshot(client, uri) {
  try {
    const { result } = await client.subscribe(uri);
    if (result.snapshot?.resource !== uri) throw new BridgeError('agent_snapshot_mismatch');
    return result.snapshot.state;
  } catch (e) {
    if (e.code === -32001 || e.rpcError?.code === -32001) return null;
    throw e;
  }
}

export async function freshAgent(endpoints, packet, config, wire, { connect = connectEndpoint } = {}) {
  const h = packet.handoff, p = h.agent_profile, b = config.agent_bootstrap;
  if (!b || b.host_permissions_verified !== true) return { code: 'agent_permissions_required' };
  if (fingerprint(p) !== b.profile_sha256 || p.workspace_uri !== b.workspace_uri
      || fingerprint(b.provider_config) !== p.host_config_sha256
      || b.permission_policy_sha256 !== p.permission_policy_sha256
      || typeof b.role_text !== 'string' || Buffer.byteLength(b.role_text) > 2048
      || createHash('sha256').update(b.role_text).digest('hex') !== p.role_sha256) {
    throw new BridgeError('agent_bootstrap_mismatch');
  }
  const candidates = endpoints.filter(e => fingerprint({ instanceId: e.instanceId, type: e.type }) === b.host_instance_sha256);
  if (candidates.length !== 1) return { code: 'agent_host_unavailable' };
  const scope = { run_id: h.run_id, handoff_sha256: packet.handoff_sha256, turn_id: h.turn_id };
  const connection = await connect(candidates[0], 'pao-filebot-' + h.run_id.replaceAll('-', ''));
  let retained = false;
  try {
    let state = await snapshot(connection.client, h.session_uri);
    if (packet.agent_state === 'not_requested') {
      if (state) throw new BridgeError('agent_session_without_creation_record');
      const permit = await wire('agent_begin', scope);
      if (permit.code !== 'agent_create_permitted') throw new BridgeError('agent_creation_not_permitted');
      try {
        await connection.client.request('createSession', { channel: h.session_uri, provider: p.provider,
          workingDirectories: [p.workspace_uri], config: b.provider_config });
      } catch {
        // A timed-out create may have succeeded. Reconcile, never choose another URI or resend.
      }
      state = await snapshot(connection.client, h.session_uri);
    } else if (!['create_requested', 'ready'].includes(packet.agent_state)) {
      throw new BridgeError('agent_creation_state_invalid');
    }
    if (!state) return { code: 'agent_creation_uncertain' };
    if (state.lifecycle === 'failed') return { code: 'agent_creation_failed' };
    if (state.lifecycle !== 'ready') return { code: 'agent_initializing' };
    if (state.provider !== p.provider || JSON.stringify(state.workingDirectories) !== JSON.stringify([p.workspace_uri])
        || !state.defaultChat || !state.chats?.some(c => c.resource === state.defaultChat)
        || Object.entries(b.provider_config).some(([k, v]) => JSON.stringify(state.config?.values?.[k]) !== JSON.stringify(v))) {
      throw new BridgeError('agent_host_policy_mismatch');
    }
    if (packet.agent_state !== 'ready') await wire('agent_ready', scope);
    retained = true;
    return { ...connection, chat: state.defaultChat, sessionState: state, role_text: b.role_text };
  } finally {
    if (!retained) await connection.client.shutdown();
  }
}
