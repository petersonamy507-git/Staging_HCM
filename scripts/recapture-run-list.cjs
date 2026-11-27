const fs = require('fs');
const list = fs
  .readFileSync('D:/AI_CACHE/temp/recapture-fullpage.txt', 'utf8')
  .split(/\r?\n/)
  .map((l) => l.trim())
  .filter(Boolean);
const done = new Set(
  JSON.parse(fs.readFileSync('D:/AI_CACHE/temp/recapture-results.json', 'utf8')).samples?.map((s) => s.id) || []
);
done.add('employee');
done.add('attendanceRequest');
done.add('leaveRequest');
const pending = list.filter((id) => !done.has(id));
const idx = parseInt(process.argv[2] || '0', 10);
const batch = pending.slice(idx, idx + parseInt(process.argv[3] || '999', 10));
console.log(JSON.stringify({ pending: batch, totalPending: pending.length }));
