/**
 * Reads recapture-fullpage.txt and prints one JSON line per id with nav expression length.
 * Agent uses recapture-nav-expr.cjs + browser_cdp + save for each id.
 */
const fs = require('fs');
const { execSync } = require('child_process');
const path = require('path');

const list = fs
  .readFileSync('D:/AI_CACHE/temp/recapture-fullpage.txt', 'utf8')
  .split(/\r?\n/)
  .map((l) => l.trim())
  .filter(Boolean);

const skip = new Set(['employee', 'attendanceRequest', 'leaveRequest']);
const pending = list.filter((id) => !skip.has(id));
process.stdout.write(JSON.stringify({ pending, count: pending.length }));
