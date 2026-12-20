// Operator-invoked one-shot Windows worker. Runtime state/credentials never enter source or logs.
import fs from 'node:fs/promises';
import path from 'node:path';
import { execFile } from 'node:child_process';
import { pathToFileURL } from 'node:url';
import { BridgeError, discoverEndpoints, findSession } from './host-client.mjs';
import { deliver } from './delivery.mjs';
import { validateHandoff } from './handoff.mjs';
import { freshAgent } from './agent-factory.mjs';

const limit = 8 * 1024 * 1024;

export async function readConfig(filename) {
  if (!path.isAbsolute(filename)) throw new BridgeError('private_settings_required');
  const resolved = await fs.realpath(filename);
  const info = await fs.lstat(filename);
  const lexical = path.resolve(filename);
  const samePath = process.platform === 'win32' ? lexical.toLowerCase() === resolved.toLowerCase() : lexical === resolved;
  if (info.isSymbolicLink() || !info.isFile() || info.size > 32768
      || !samePath
      || (process.platform !== 'win32' && (info.uid !== process.getuid() || (info.mode & 0o077)))) {
    throw new BridgeError('private_settings_required');
  }
  for (let dir = path.dirname(resolved); ; dir = path.dirname(dir)) {
    try { await fs.lstat(path.join(dir, '.git')); throw new BridgeError('private_settings_outside_source_required'); }
    catch (e) { if (e instanceof BridgeError || e.code !== 'ENOENT') throw e; }
    if (path.dirname(dir) === dir) break;
  }
  const config = JSON.parse(await fs.readFile(resolved, 'utf8'));
  const keys = ['code_executable', 'ssh_executable', 'ssh_alias', 'session_uri', 'policy_sha256', 'worker_binding', 'dispatch_enabled'];
  if (!config || Object.keys(config).filter(k=>k!=='agent_bootstrap').sort().join() !== keys.sort().join()
      || !['code_executable', 'ssh_executable'].every(k => typeof config[k] === 'string' && path.isAbsolute(config[k]))
      || !/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$/.test(config.ssh_alias)
      || (!(config.session_uri===null && config.agent_bootstrap) && !/^ahp-session:\/[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(config.session_uri))
      || !['policy_sha256', 'worker_binding'].every(k => /^[a-f0-9]{64}$/.test(config[k]))
      || typeof config.dispatch_enabled !== 'boolean') throw new BridgeError('bridge_settings_invalid');
  return config;
}

export function sshWire(config) {
  return async (action, fields = {}) => {
    const request = { ...fields, action, worker_binding: config.worker_binding, policy_sha256: config.policy_sha256 };
    const input = JSON.stringify(request);
    if (Buffer.byteLength(input) > limit) throw new BridgeError('bridge_wire_quota');
    const result = await new Promise((resolve, reject) => {
      const child = execFile(config.ssh_executable, [
        '-oBatchMode=yes', '-oStrictHostKeyChecking=yes', '-oIdentitiesOnly=yes', '-oConnectTimeout=10',
        config.ssh_alias, 'pao-filebot-wire',
      ], { timeout: 20000, maxBuffer: limit, windowsHide: true }, (error, stdout) => {
        if (error) reject(new BridgeError('bridge_wire_unavailable'));
        else resolve(stdout);
      });
      child.stdin.on('error', () => {});
      child.stdin.end(input);
    });
    let value;
    try { value = JSON.parse(result); } catch { throw new BridgeError('bridge_wire_invalid'); }
    if (value?.code === 'filebot_operation_failed') throw new BridgeError('bridge_wire_refused');
    return value;
  };
}

export async function runOnce(config, wire = sshWire(config)) {
  const packet = await wire('pending');
  if (!packet?.handoff) return { code: 'bridge_no_pending_handoff' };
  if (!config.dispatch_enabled || !packet.dispatch_enabled) return { code: 'bridge_dispatch_disabled' };
  const effective=packet.handoff.agent_profile ? {...config,session_uri:packet.handoff.session_uri}:config;
  validateHandoff(packet.handoff, packet.handoff_sha256, effective);
  const clientId = 'pao-filebot-' + String(packet.handoff.run_id).replaceAll('-', '');
  let connection;
  try {
    const endpoints = await discoverEndpoints(config.code_executable);
    if (packet.handoff.agent_profile) {
      connection=await freshAgent(endpoints,packet,config,wire);
      if (!connection.client) return connection;
    } else connection = await findSession(endpoints, config.session_uri, clientId);
    return await deliver(connection, packet, {...effective,role_text:connection.role_text}, wire);
  } finally { if (connection?.client) await connection.client.shutdown(); }
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  // SDK warnings/errors may contain frames; fixed diagnostics only at this process boundary.
  console.warn = () => process.stderr.write('bridge_protocol_warning\n');
  try {
    if (process.argv.length !== 4 || process.argv[2] !== '--settings') throw new BridgeError('bridge_arguments_invalid');
    const result = await runOnce(await readConfig(process.argv[3]));
    process.stdout.write(JSON.stringify(result) + '\n');
  } catch (e) {
    process.stdout.write(JSON.stringify({ code: e instanceof BridgeError ? e.code : 'bridge_operation_failed' }) + '\n');
    process.exitCode = 1;
  }
}
