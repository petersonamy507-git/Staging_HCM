const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const list = fs
  .readFileSync('D:/AI_CACHE/temp/recapture-fullpage.txt', 'utf8')
  .split(/\r?\n/)
  .map((l) => l.trim())
  .filter(Boolean);
const outDir = 'D:/flowhcm/docs/FlowHCM-Manual/screenshots';
const short = [];
for (const id of list) {
  const p = path.join(outDir, `${id}.png`);
  const py = spawnSync('python', ['D:/flowhcm/scripts/verify-screenshot.py', p, '0'], {
    encoding: 'utf8',
  });
  const m = (py.stdout || '').match(/^(\d+)x(\d+)/);
  const h = m ? parseInt(m[2], 10) : 0;
  if (h <= 1100) short.push({ id, height: h });
}
console.log(JSON.stringify({ shortCount: short.length, short: short.slice(0, 20) }));
