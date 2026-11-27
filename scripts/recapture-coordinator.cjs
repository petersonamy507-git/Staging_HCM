const fs = require('fs');
const { spawnSync } = require('child_process');

const statePath = 'D:/AI_CACHE/temp/recapture-coordinator-state.json';
const resultsPath = 'D:/AI_CACHE/temp/recapture-results.json';

function loadDoneSet() {
  const results = JSON.parse(fs.readFileSync(resultsPath, 'utf8'));
  const doneSet = new Set((results.samples || []).map((s) => s.id));
  // Always treat early session captures as done if present in results.done count
  ['employee', 'attendanceRequest', 'leaveRequest'].forEach((id) => doneSet.add(id));
  return { doneSet, pageIndex: doneSet.size };
}

const list = fs
  .readFileSync('D:/AI_CACHE/temp/recapture-fullpage.txt', 'utf8')
  .split(/\r?\n/)
  .map((l) => l.trim())
  .filter(Boolean);

const { doneSet, pageIndex: startPageIndex } = loadDoneSet();
const pending = list.filter((id) => !doneSet.has(id));

let pageIndex = startPageIndex;

function writeState(s) {
  fs.writeFileSync(statePath, JSON.stringify({ ...s, ts: Date.now() }));
}

function sleep(ms) {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
}

function waitFor(predicate, timeoutMs = 180000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    if (!fs.existsSync(statePath)) {
      sleep(250);
      continue;
    }
    const s = JSON.parse(fs.readFileSync(statePath, 'utf8'));
    if (predicate(s)) return s;
    sleep(250);
  }
  throw new Error('timeout waiting for agent');
}

writeState({ step: 'init', pending: pending.length });

for (const id of pending) {
  pageIndex += 1;
  const needEmu = pageIndex % 8 === 0;
  writeState({ step: 'nav', id, pageIndex, needEmu });
  const afterNav = waitFor((s) => s.step === 'navDone' && s.id === id);
  writeState({ step: 'capture', id, nav: afterNav.nav });
  waitFor((s) => s.step === 'captureDone' && s.id === id);
}

writeState({ step: 'finished' });
console.log(JSON.stringify({ finished: true, pending: pending.length }));
