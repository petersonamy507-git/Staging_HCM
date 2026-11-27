const fs = require('fs');
const { execSync } = require('child_process');
const path = require('path');

const id = process.argv[2];
const navPath = process.argv[3] || 'D:/AI_CACHE/temp/nav-result.json';
const v = JSON.parse(
  execSync(`node "${path.join(__dirname, 'recapture-validate-nav.cjs')}" "${id}" "${navPath}"`, {
    encoding: 'utf8',
  })
);
if (!v.ok) {
  execSync(`node "${path.join(__dirname, 'recapture-record-fail.cjs')}" "${id}" "${v.reason}"`, {
    stdio: 'inherit',
  });
  execSync(`node "${path.join(__dirname, 'recapture-agent-nav-done.cjs')}" fail "${v.reason}"`, {
    stdio: 'inherit',
  });
} else {
  execSync(`node "${path.join(__dirname, 'recapture-agent-nav-done.cjs')}" "${navPath}"`, {
    stdio: 'inherit',
  });
}
