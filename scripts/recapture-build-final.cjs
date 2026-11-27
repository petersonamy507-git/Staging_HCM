const fs = require('fs');
const { spawnSync } = require('child_process');

const results = JSON.parse(fs.readFileSync('D:/AI_CACHE/temp/recapture-results.json', 'utf8'));
const pending = JSON.parse(
  spawnSync('node', ['D:/flowhcm/scripts/recapture-pending-ids.cjs'], { encoding: 'utf8' }).stdout || '[]'
);
const samples = (results.samples || []).slice(-8).map((s) => ({
  id: s.id,
  width: s.width,
  height: s.height,
  bytes: s.bytes,
}));
console.log(
  JSON.stringify({
    done: results.samples ? results.samples.length : 0,
    failed: results.failed || [],
    incompleteRemaining: pending.length,
    samples,
    lastUrl: process.argv[2] || '',
  })
);
