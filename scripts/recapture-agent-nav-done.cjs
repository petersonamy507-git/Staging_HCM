const fs = require('fs');
const statePath = 'D:/AI_CACHE/temp/recapture-coordinator-state.json';
const s = JSON.parse(fs.readFileSync(statePath, 'utf8'));
if (process.argv[2] === 'fail') {
  s.nav = { fail: true, reason: process.argv[3] || 'unknown' };
} else {
  const navPath = process.argv[2] || 'D:/AI_CACHE/temp/nav-result.json';
  s.nav = JSON.parse(fs.readFileSync(navPath, 'utf8'));
}
s.step = 'navDone';
fs.writeFileSync(statePath, JSON.stringify(s));
