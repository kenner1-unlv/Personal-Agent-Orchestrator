// AHP local client. Tokens/endpoint addresses are consumed only in this process.
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import net from 'node:net';
import WebSocket from 'ws';
import { AhpClient } from '@microsoft/agent-host-protocol/client';
import { WebSocketTransport } from '@microsoft/agent-host-protocol/ws';
import { SUPPORTED_PROTOCOL_VERSIONS } from '@microsoft/agent-host-protocol';

const execute = promisify(execFile);
export class BridgeError extends Error {
  constructor(code) { super(code); this.code = code; this.name = 'BridgeError'; }
}

export async function discoverEndpoints(codeExecutable) {
  // code-tunnel.exe is a fixed operator-pinned executable, never a job argument.
  const result = await execute(codeExecutable, ['agent', 'endpoints'], {
    timeout: 10000, maxBuffer: 1048576, windowsHide: true,
  }).catch(() => { throw new BridgeError('host_discovery_unavailable'); });
  let data;
  try { data = JSON.parse(result.stdout); } catch { throw new BridgeError('host_discovery_invalid'); }
  if (!Array.isArray(data.endpoints) || data.endpoints.length > 16) throw new BridgeError('host_discovery_invalid');
  return data.endpoints.filter(e => e.schemaVersion === 2 && ['editor','standalone'].includes(e.type)
    && typeof e.connectionToken === 'string' && e.connectionToken.length >= 16
    && e.endpoint?.type === 'socket' && typeof e.endpoint.path === 'string'
    && (process.platform === 'win32' ? e.endpoint.path.startsWith('\\\\.\\pipe\\') : e.endpoint.path.startsWith('/')));
}

export async function connectEndpoint(endpoint, clientId) {
  const url = new URL('ws://localhost/');
  url.searchParams.set('tkn', endpoint.connectionToken);
  // Socket path is used exactly as published. Never expose a broad TCP listener.
  const socket = new WebSocket(url, {
    createConnection: () => net.connect(endpoint.endpoint.path),
    handshakeTimeout: 10000, maxPayload: 8 * 1024 * 1024, followRedirects: false,
  });
  await new Promise((resolve,reject) => {
    socket.once('open',resolve);
    socket.once('error',() => reject(new BridgeError('host_connection_unavailable')));
  }).catch(e => { socket.terminate(); throw e; });
  socket.on('error',()=>{}); // Never log credential-bearing WebSocket errors.
  const client = new AhpClient(WebSocketTransport.fromSocket(socket), {
    requestTimeoutMs: 10000, subscriptionBuffer: 128,
  });
  client.connect();
  try {
    const init = await client.initialize({clientId,protocolVersions:[...SUPPORTED_PROTOCOL_VERSIONS],initialSubscriptions:[]});
    return {client,protocolVersion:init.protocolVersion};
  } catch {
    await client.shutdown();
    throw new BridgeError('host_handshake_unavailable');
  }
}

export async function findSession(endpoints, session, clientId) {
  if (!/^ahp-session:\/[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(session)) throw new BridgeError('target_session_invalid');
  const matches = [];
  for (const endpoint of endpoints) {
    let connection;
    try {
      connection = await connectEndpoint(endpoint, clientId);
      const {result} = await connection.client.subscribe(session);
      const state = result.snapshot?.state;
      if (result.snapshot?.resource !== session || !Array.isArray(state?.chats)) {
        throw new BridgeError('target_session_unavailable');
      }
      const target = state.defaultChat;
      if (typeof target !== 'string' || !state.chats.some(c => c.resource === target)) throw new BridgeError('target_chat_unavailable');
      matches.push({...connection,sessionState:state,chat:target});
    } catch (e) {
      if (connection) await connection.client.shutdown();
    }
  }
  if (matches.length !== 1) {
    await Promise.all(matches.map(m => m.client.shutdown()));
    throw new BridgeError(matches.length ? 'target_session_ambiguous':'target_session_unavailable');
  }
  return matches[0];
}
