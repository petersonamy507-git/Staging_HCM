const fs = require('fs');
const { spawnSync } = require('child_process');

const results = JSON.parse(fs.readFileSync('D:/AI_CACHE/temp/recapture-results.json', 'utf8'));
const list = fs
  .readFileSync('D:/AI_CACHE/temp/recapture-fullpage.txt', 'utf8')
  .split(/\r?\n/)
  .map((l) => l.trim())
  .filter(Boolean);
const outDir = 'D:/flowhcm/docs/FlowHCM-Manual/screenshots';
const samples = [];
for (const id of list) {
  const p = `${outDir}/${id}.png`;
  if (!fs.existsSync(p)) continue;
  const py = spawnSync('python', ['D:/flowhcm/scripts/verify-screenshot.py', p, '0'], {
    encoding: 'utf8',
  });
  const m = (py.stdout || '').match(/^(\d+)x(\d+)/);
  if (!m) continue;
  samples.push({
    id,
    width: parseInt(m[1], 10),
    height: parseInt(m[2], 10),
    bytes: fs.statSync(p).size,
  });
}
const sessionIds = new Set((results.samples || []).map((s) => s.id));
sessionIds.add('employee');
sessionIds.add('attendanceRequest');
sessionIds.add('leaveRequest');
const done = sessionIds.size;
console.log(
  JSON.stringify({
    done,
    failed: results.failed || [],
    samples: samples.filter((s) => sessionIds.has(s.id)).slice(-8),
    lastUrl: process.argv[2] || '',
  })
);
