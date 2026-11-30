import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { checkInstall } from './check-build-deps.mjs';

function writeJson(file, value) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, JSON.stringify(value, null, 2));
}

function fixture() {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'cg-build-deps-'));
  const app = { name: 'fixture', version: '1.0.0', dependencies: { sample: '^1.0.0' } };
  const lock = { lockfileVersion: 3, packages: {
    '': { name: 'fixture', version: '1.0.0', dependencies: { sample: '^1.0.0' } },
    'node_modules/sample': { version: '1.2.0', resolved: 'https://registry.example/sample.tgz', integrity: 'sha512-fixture' },
  } };
  writeJson(path.join(directory, 'package.json'), app);
  writeJson(path.join(directory, 'package-lock.json'), lock);
  writeJson(path.join(directory, 'node_modules/.package-lock.json'), lock);
  writeJson(path.join(directory, 'node_modules/sample/package.json'), { name: 'sample', version: '1.2.0' });
  return { directory, app, lock };
}

test('accepts an installed package tree matching package.json and both locks', (t) => {
  const state = fixture();
  t.after(() => fs.rmSync(state.directory, { recursive: true, force: true }));
  assert.equal(checkInstall(state.directory), true);
});

test('rejects stale installed dependencies without modifying node_modules', (t) => {
  const state = fixture();
  t.after(() => fs.rmSync(state.directory, { recursive: true, force: true }));
  writeJson(path.join(state.directory, 'node_modules/sample/package.json'), { name: 'sample', version: '1.1.0' });
  assert.throws(() => checkInstall(state.directory), /package-lock.json requires 1\.2\.0/);
  assert.equal(JSON.parse(fs.readFileSync(path.join(state.directory, 'node_modules/sample/package.json'))).version, '1.1.0');
});

test('rejects package manifests that drift from package-lock.json', (t) => {
  const state = fixture();
  t.after(() => fs.rmSync(state.directory, { recursive: true, force: true }));
  state.app.dependencies.sample = '^2.0.0';
  writeJson(path.join(state.directory, 'package.json'), state.app);
  assert.throws(() => checkInstall(state.directory), /package.json dependencies do not match/);
});

test('rejects an installed lock with a different artifact integrity', (t) => {
  const state = fixture();
  t.after(() => fs.rmSync(state.directory, { recursive: true, force: true }));
  state.lock.packages['node_modules/sample'].integrity = 'sha512-different';
  writeJson(path.join(state.directory, 'node_modules/.package-lock.json'), state.lock);
  assert.throws(() => checkInstall(state.directory), /integrity differs between/);
});
