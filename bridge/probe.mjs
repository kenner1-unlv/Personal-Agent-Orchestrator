// Read-only discovery/handshake. No chat history, turn dispatch or business processing.
import { discoverEndpoints, findSession } from './host-client.mjs';

console.warn = () => process.stderr.write('bridge_protocol_warning\n');
const [executable,session] = process.argv.slice(2);
let connection;
try {
  const endpoints = await discoverEndpoints(executable);
  connection = await findSession(endpoints,session,'pao-filebot-readonly-probe');
  process.stdout.write(JSON.stringify({code:'bridge_target_verified',protocol:connection.protocolVersion,
    session_found:true,default_chat_found:true,turn_dispatched:false,
    })+'\n');
} catch (e) {
  process.stdout.write(JSON.stringify({code: e instanceof Error && e.name === 'BridgeError' ? e.code : 'bridge_probe_failed',turn_dispatched:false})+'\n');
  process.exitCode=1;
} finally { if (connection) await connection.client.shutdown(); }
