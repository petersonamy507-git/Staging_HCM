const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const list = fs
  .readFileSync('D:/AI_CACHE/temp/recapture-fullpage.txt', 'utf8')
  .split(/\r?\n/)
  .map((l) => l.trim())
  .filter(Boolean);
const outDir = 'D:/flowhcm/docs/FlowHCM-Manual/screenshots';
const ok = [];
const need = [];
for (const id of list) {
  const p = path.join(outDir, `${id}.png`);
  if (!fs.existsSync(p)) {
    need.push({ id, reason: 'missing' });
    continue;
  }
  const py = spawnSync('python', ['D:/flowhcm/scripts/verify-screenshot.py', p, '9999'], {
    encoding: 'utf8',
  });
  const m = (py.stdout || '').match(/^(\d+)x(\d+)/);
  const w = m ? parseInt(m[1], 10) : 0;
  const h = m ? parseInt(m[2], 10) : 0;
  if (w >= 1400) ok.push({ id, width: w, height: h, bytes: fs.statSync(p).size });
  else need.push({ id, reason: `width ${w}` });
}
console.log(JSON.stringify({ okCount: ok.length, needCount: need.length, need: need.map((n) => n.id) }));
