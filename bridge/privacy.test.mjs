import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';
import { readConfig } from './worker.mjs';

const execute = promisify(execFile);

test('CLI refuses invalid private settings without emitting sensitive values or paths', async t => {
  // Windows runners may expose TEMP through an 8.3 alias. Production requires canonical paths.
  const root = await fs.realpath(await fs.mkdtemp(path.join(os.tmpdir(), 'pao-bridge-')));
  t.after(() => fs.rm(root, { recursive: true, force: true }));
  const filename = path.join(root, 'private.json');
  const sensitive = 'NEVER_ECHO_SYNTHETIC_PRIVATE_VALUE';
  await fs.writeFile(filename, JSON.stringify({ unknown: sensitive }), { mode: 0o600 });
  await assert.rejects(execute(process.execPath,
    [fileURLToPath(new URL('./worker.mjs', import.meta.url)), '--settings', filename]), error => {
    assert.equal(error.stdout.trim(), '{"code":"bridge_settings_invalid"}');
    assert.equal(error.stderr, '');
    assert.ok(!error.stdout.includes(sensitive) && !error.stdout.includes(filename));
    return true;
  });
});

test('settings cannot be a tracked-tree file even when the contents look private', async t => {
  const root = await fs.realpath(await fs.mkdtemp(path.join(os.tmpdir(), 'pao-bridge-')));
  t.after(() => fs.rm(root, { recursive: true, force: true }));
  await fs.writeFile(path.join(root, '.git'), 'synthetic worktree marker');
  const filename = path.join(root, 'private.json');
  await fs.writeFile(filename, '{}', { mode: 0o600 });
  await assert.rejects(readConfig(filename), error => error.code === 'private_settings_outside_source_required');
});

test('non-private POSIX file permissions are refused', { skip: process.platform === 'win32' }, async t => {
  const root = await fs.realpath(await fs.mkdtemp(path.join(os.tmpdir(), 'pao-bridge-')));
  t.after(() => fs.rm(root, { recursive: true, force: true }));
  const filename = path.join(root, 'private.json');
  await fs.writeFile(filename, '{}', { mode: 0o644 });
  await fs.chmod(filename, 0o644); // Independent of the test runner's umask.
  await assert.rejects(readConfig(filename), error => error.code === 'private_settings_required');
});
