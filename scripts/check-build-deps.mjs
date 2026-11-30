#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8'));
}

function installedPackages(nodeModules, relative = '') {
  const directory = path.join(nodeModules, relative);
  if (!fs.existsSync(directory)) return [];
  const result = [];
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    if (entry.name === '.bin' || entry.name.startsWith('.')) continue;
    const packagePath = path.join(relative, entry.name);
    if (entry.name.startsWith('@') && entry.isDirectory()) {
      result.push(...installedPackages(nodeModules, packagePath));
      continue;
    }
    if (!entry.isDirectory()) continue;
    const manifestPath = path.join(nodeModules, packagePath, 'package.json');
    if (fs.existsSync(manifestPath)) result.push({ packagePath, manifestPath });
    result.push(...installedPackages(nodeModules, path.join(packagePath, 'node_modules')));
  }
  return result;
}

export function checkInstall(packageDir) {
  const packageJsonPath = path.join(packageDir, 'package.json');
  const lockPath = path.join(packageDir, 'package-lock.json');
  const hiddenLockPath = path.join(packageDir, 'node_modules', '.package-lock.json');
  for (const file of [packageJsonPath, lockPath, hiddenLockPath]) {
    if (!fs.existsSync(file)) throw new Error(`required dependency metadata is missing: ${file}`);
  }

  const packageJson = readJson(packageJsonPath);
  const lock = readJson(lockPath);
  const installedLock = readJson(hiddenLockPath);
  if (lock.lockfileVersion !== installedLock.lockfileVersion) {
    throw new Error(`installed lockfile version ${installedLock.lockfileVersion} differs from package-lock.json version ${lock.lockfileVersion}`);
  }

  const rootLock = lock.packages?.[''];
  if (!rootLock || rootLock.name !== packageJson.name || rootLock.version !== packageJson.version) {
    throw new Error('package.json name/version do not match the root package-lock.json entry');
  }
  for (const field of ['dependencies', 'devDependencies', 'optionalDependencies']) {
    const declared = packageJson[field] ?? {};
    const locked = rootLock[field] ?? {};
    if (JSON.stringify(Object.fromEntries(Object.entries(declared).sort())) !==
        JSON.stringify(Object.fromEntries(Object.entries(locked).sort()))) {
      throw new Error(`package.json ${field} do not match package-lock.json`);
    }
  }

  const lockPackages = lock.packages ?? {};
  const installedLockPackages = installedLock.packages ?? {};
  for (const { packagePath, manifestPath } of installedPackages(path.join(packageDir, 'node_modules'))) {
    const lockKey = `node_modules/${packagePath.replaceAll(path.sep, '/')}`;
    const actual = readJson(manifestPath);
    const expected = lockPackages[lockKey];
    const hidden = installedLockPackages[lockKey];
    if (!expected || !hidden) throw new Error(`installed package ${lockKey} is absent from one of the lockfiles`);
    if (actual.version !== expected.version || actual.version !== hidden.version) {
      throw new Error(`${lockKey} is version ${actual.version}; package-lock.json requires ${expected.version} (installed lock says ${hidden.version})`);
    }
    for (const field of ['resolved', 'integrity']) {
      if (expected[field] !== hidden[field]) {
        throw new Error(`${lockKey} ${field} differs between package-lock.json and the installed lock`);
      }
    }
  }

  for (const field of ['dependencies', 'devDependencies']) {
    for (const name of Object.keys(packageJson[field] ?? {})) {
      const lockKey = `node_modules/${name}`;
      const manifestPath = path.join(packageDir, 'node_modules', ...name.split('/'), 'package.json');
      if (!lockPackages[lockKey] || !installedLockPackages[lockKey] || !fs.existsSync(manifestPath)) {
        throw new Error(`direct dependency ${name} is missing from the lockfile or node_modules`);
      }
    }
  }
  return true;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const argumentIndex = process.argv.indexOf('--package-dir');
  if (argumentIndex < 0 || !process.argv[argumentIndex + 1]) {
    console.error('Usage: node scripts/check-build-deps.mjs --package-dir <directory>');
    process.exit(2);
  }
  try {
    const packageDir = path.resolve(process.argv[argumentIndex + 1]);
    checkInstall(packageDir);
    console.log(`Dependency installation matches package-lock.json: ${packageDir}`);
  } catch (error) {
    console.error(`Dependency lock check failed: ${error.message}`);
    console.error('The existing node_modules was left untouched. After confirming no process is using it, run npm ci in that package and retry.');
    process.exit(1);
  }
}
