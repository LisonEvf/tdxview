'use strict';

/**
 * Launch Electron with a clean environment.
 *
 * Certain agent/Harness hosts export ELECTRON_RUN_AS_NODE=1 globally, which
 * makes electron.exe behave like plain Node.  An empty value is not enough on
 * every Electron build, so this launcher removes the variable before spawning
 * the desktop app.  The Electron executable path comes from the npm package
 * (`require('electron')` returns the path when called from Node).
 */
const { spawn } = require('child_process');
const path = require('path');

const appDir = path.resolve(__dirname, '..');
let electronPath;
try {
  electronPath = require('electron');
} catch (err) {
  console.error('[tdxview] Electron is not installed. Run `npm install` first.');
  console.error(String(err && err.message ? err.message : err));
  process.exit(1);
}
if (typeof electronPath !== 'string') {
  console.error('[tdxview] Electron executable path is unavailable; run `node scripts/ensure-electron.cjs`.');
  process.exit(1);
}

const args = process.argv.slice(2);
const env = { ...process.env };
delete env.ELECTRON_RUN_AS_NODE;
delete env.ELECTRON_NO_ATTACH_CONSOLE;

const child = spawn(electronPath, args.length ? args : ['.'], {
  cwd: appDir,
  env,
  stdio: 'inherit',
  windowsHide: false,
});

child.on('error', (err) => {
  console.error('[tdxview] Unable to launch Electron:', err.message);
  process.exit(1);
});
child.on('exit', (code, signal) => {
  if (signal) {
    try {
      process.kill(process.pid, signal);
    } catch (_) {
      process.exit(1);
    }
  } else {
    process.exit(code ?? 0);
  }
});
