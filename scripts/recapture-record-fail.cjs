const fs = require('fs');
const id = process.argv[2];
const reason = process.argv[3] || 'unknown';
const p = 'D:/AI_CACHE/temp/recapture-results.json';
const r = JSON.parse(fs.readFileSync(p, 'utf8'));
r.failed = r.failed || [];
r.failed.push({ id, reason });
fs.writeFileSync(p, JSON.stringify(r));
console.log(JSON.stringify({ id, reason }));
