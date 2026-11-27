const fs = require('fs');
const { execSync } = require('child_process');
const path = require('path');

const id = process.argv[2];
const navJson = process.argv[3];
if (!id || !navJson) {
  console.error('Usage: node recapture-glass-one.cjs <id> <navJson>');
  process.exit(1);
}
const nav = JSON.parse(navJson);
const expected = id.startsWith('dashboard-') ? '#/dashboard' : `#/${id}`;
if (nav.blocked) {
  execSync(`node "${path.join(__dirname, 'recapture-record-fail.cjs')}" "${id}" blocked`, {
    stdio: 'inherit',
  });
  process.exit(2);
}
if (
  !id.startsWith('dashboard-') &&
  nav.hash.toLowerCase() !== expected.toLowerCase()
) {
  execSync(
    `node "${path.join(__dirname, 'recapture-record-fail.cjs')}" "${id}" "hash ${nav.hash}"`,
    { stdio: 'inherit' }
  );
  process.exit(3);
}
if (nav.w < 1400) {
  execSync(
    `node "${path.join(__dirname, 'recapture-record-fail.cjs')}" "${id}" "width ${nav.w}"`,
    { stdio: 'inherit' }
  );
  process.exit(4);
}
execSync(`node "${path.join(__dirname, 'recapture-process-one.cjs')}" "${id}" ${nav.scrollH || 0}`, {
  stdio: 'inherit',
});
