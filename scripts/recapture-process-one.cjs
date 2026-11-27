const fs = require('fs');
const path = require('path');
const { execSync } = require('child_process');

const id = process.argv[2];
const scrollH = parseInt(process.argv[3] || '0', 10);
if (!id) process.exit(1);

execSync(`node "${path.join(__dirname, 'save-cdp-screenshot.cjs')}" "${id}"`, {
  stdio: 'inherit',
});
const png = path.join('D:/flowhcm/docs/FlowHCM-Manual/screenshots', `${id}.png`);
const out = execSync(
  `python "${path.join(__dirname, 'verify-screenshot.py')}" "${png}" ${scrollH}`,
  { encoding: 'utf8' }
).trim();
const m = out.match(/^(\d+)x(\d+)/);
const st = fs.statSync(png);
const sample = {
  id,
  width: m ? parseInt(m[1], 10) : 0,
  height: m ? parseInt(m[2], 10) : 0,
  bytes: st.size,
};
const okW = sample.width >= 1400;
const okH = scrollH <= 1100 || sample.height > 1000;
const resultsPath = 'D:/AI_CACHE/temp/recapture-results.json';
const results = JSON.parse(fs.readFileSync(resultsPath, 'utf8'));
if (!okW || !okH) {
  results.failed.push({ id, reason: !okW ? 'width' : 'height', sample });
} else {
  results.done = (results.done || 0) + 1;
  results.samples = results.samples || [];
  results.samples.push(sample);
}
fs.writeFileSync(resultsPath, JSON.stringify(results));
console.log(JSON.stringify({ ok: okW && okH, sample }));
