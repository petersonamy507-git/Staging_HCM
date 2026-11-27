const fs = require('fs');
const list = fs.readFileSync('D:/AI_CACHE/temp/recapture-fullpage.txt', 'utf8').split(/\r?\n/).map(l=>l.trim()).filter(Boolean);
const results = JSON.parse(fs.readFileSync('D:/AI_CACHE/temp/recapture-results.json', 'utf8'));
const done = new Set((results.samples||[]).map(s=>s.id));
console.log(JSON.stringify(list.filter(id=>!done.has(id))));
