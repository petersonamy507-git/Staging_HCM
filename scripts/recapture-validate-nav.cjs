const fs = require('fs');
const id = process.argv[2];
const nav = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
if (nav.blocked) {
  console.log(JSON.stringify({ ok: false, reason: 'blocked' }));
  process.exit(0);
}
if (nav.w < 1400) {
  console.log(JSON.stringify({ ok: false, reason: `width ${nav.w}` }));
  process.exit(0);
}
const expected = id.startsWith('dashboard-') ? '#/dashboard' : `#/${id}`;
if (!id.startsWith('dashboard-') && nav.hash.toLowerCase() !== expected.toLowerCase()) {
  console.log(JSON.stringify({ ok: false, reason: `hash ${nav.hash}` }));
  process.exit(0);
}
console.log(JSON.stringify({ ok: true }));
