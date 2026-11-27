const fs = require('fs');
const raw = process.argv[2];
if (!raw) process.exit(1);
fs.writeFileSync('D:/AI_CACHE/temp/nav-result.json', raw);
console.log('saved');
