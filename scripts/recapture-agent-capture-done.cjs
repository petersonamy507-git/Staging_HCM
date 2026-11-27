const fs = require('fs');
const { execSync } = require('child_process');
const path = require('path');

const statePath = 'D:/AI_CACHE/temp/recapture-coordinator-state.json';
const s = JSON.parse(fs.readFileSync(statePath, 'utf8'));
const id = s.id;
const nav = s.nav;
try {
  if (id === '03-qr-login') {
    execSync(`node "${path.join(__dirname, 'save-cdp-screenshot.cjs')}" "03-qr-login"`, {
      stdio: 'inherit',
    });
    s.qr = { bytes: fs.statSync('D:/flowhcm/docs/FlowHCM-Manual/screenshots/03-qr-login.png').size };
    s.step = 'qrDone';
  } else if (nav && nav.fail) {
    s.step = 'captureDone';
  } else {
    execSync(
      `node "${path.join(__dirname, 'recapture-process-one.cjs')}" "${id}" ${nav.scrollH || 0}`,
      { stdio: 'inherit' }
    );
    s.step = 'captureDone';
  }
} catch (e) {
  s.captureError = String(e.message || e);
  s.step = id === '03-qr-login' ? 'qrDone' : 'captureDone';
}
fs.writeFileSync(statePath, JSON.stringify(s));
