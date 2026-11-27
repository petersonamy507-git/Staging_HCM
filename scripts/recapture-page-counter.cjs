const fs = require('fs');
const p = 'D:/AI_CACHE/temp/recapture-results.json';
const r = JSON.parse(fs.readFileSync(p, 'utf8'));
r.pageIndex = (r.pageIndex || 0) + 1;
const needEmu = r.pageIndex > 0 && r.pageIndex % 8 === 0;
fs.writeFileSync(p, JSON.stringify(r));
console.log(JSON.stringify({ pageIndex: r.pageIndex, needEmu }));
