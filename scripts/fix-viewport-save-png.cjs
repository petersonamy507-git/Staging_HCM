const fs = require('fs');
const path = require('path');

const id = process.argv[2];
if (!id) process.exit(1);

const logsDir = path.join(process.env.USERPROFILE, '.cursor', 'browser-logs');
const logs = fs
  .readdirSync(logsDir)
  .filter((f) => f.startsWith('cdp-response-Page.captureScreenshot-'))
  .map((f) => ({ f, t: fs.statSync(path.join(logsDir, f)).mtimeMs }))
  .sort((a, b) => b.t - a.t);

if (!logs.length) {
  console.error('No captureScreenshot log found');
  process.exit(1);
}

const j = JSON.parse(fs.readFileSync(path.join(logsDir, logs[0].f), 'utf8'));
const data = j.data || j.result?.data;
if (!data) {
  console.error('No image data in log');
  process.exit(1);
}

const dest = path.join('D:/flowhcm/docs/FlowHCM-Manual/screenshots', `${id}.png`);
fs.writeFileSync(dest, Buffer.from(data, 'base64'));
const st = fs.statSync(dest);
console.log(JSON.stringify({ id, dest, bytes: st.size }));
