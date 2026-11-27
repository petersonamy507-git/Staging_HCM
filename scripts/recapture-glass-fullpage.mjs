/**
 * Batch recapture using signed-in storage (headed). Falls back if blocked.
 * NOT used when Cloudflare blocks; glass-browser CDP path is preferred.
 */
import { chromium } from 'playwright';
import { readFileSync, writeFileSync, statSync } from 'fs';
import { spawnSync } from 'child_process';

const VIEWPORT = { width: 1600, height: 1000 };
const storageStatePath = 'D:\\AI_CACHE\\temp\\flowhcm-storage.json';
const outDir = 'D:/flowhcm/docs/FlowHCM-Manual/screenshots';
const listPath = 'D:/AI_CACHE/temp/recapture-fullpage.txt';
const resultsPath = 'D:/AI_CACHE/temp/recapture-results.json';

const DASHBOARD_TABS = {
  'dashboard-ess': /ESS\s+DASHBOARD/i,
  'dashboard-attendance': /ATTENDANCE\s+DASHBOARD/i,
  'dashboard-payroll': /PAYROLL\s+DASHBOARD/i,
  'dashboard-employee-matrix': /EMPLOYEE\s+MATRIX/i,
  'dashboard-organogram': /ORGANOGRAM/i,
};

function verifyImage(filePath, scrollH) {
  const bytes = statSync(filePath).size;
  const py = spawnSync(
    'python',
    ['D:/flowhcm/scripts/verify-screenshot.py', filePath, String(scrollH || 0)],
    { encoding: 'utf8' }
  );
  const m = (py.stdout || '').trim().match(/^(\d+)x(\d+)/);
  return {
    width: m ? parseInt(m[1], 10) : 0,
    height: m ? parseInt(m[2], 10) : 0,
    bytes,
  };
}

async function navigate(page, id) {
  await page.evaluate(async (id) => {
    window.scrollTo(0, 0);
    if (id.startsWith('dashboard-')) location.hash = '#/dashboard';
    else location.hash = '#/' + id;
    await new Promise((r) => setTimeout(r, 2800));
    window.scrollTo(0, 0);
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    if (id === 'dashboard-attendance') {
      const el = [...document.querySelectorAll('a,button,span')].find((e) =>
        /ATTENDANCE DASHBOARD/i.test(e.textContent || '')
      );
      if (el) el.click();
      await new Promise((r) => setTimeout(r, 1500));
    }
    if (id === 'dashboard-payroll') {
      const el = [...document.querySelectorAll('a,button,span')].find((e) =>
        /PAYROLL DASHBOARD/i.test(e.textContent || '')
      );
      if (el) el.click();
      await new Promise((r) => setTimeout(r, 1500));
    }
    if (id === 'dashboard-employee-matrix') {
      const el = [...document.querySelectorAll('a,button,span')].find((e) =>
        /EMPLOYEE MATRIX/i.test(e.textContent || '')
      );
      if (el) el.click();
      await new Promise((r) => setTimeout(r, 1500));
    }
    if (id === 'dashboard-organogram') {
      const el = [...document.querySelectorAll('a,button,span')].find((e) =>
        /ORGANOGRAM/i.test(e.textContent || '')
      );
      if (el) el.click();
      await new Promise((r) => setTimeout(r, 1500));
    }
    if (id === 'dashboard-ess') {
      const el = [...document.querySelectorAll('a,button,span')].find((e) =>
        /ESS DASHBOARD/i.test(e.textContent || '')
      );
      if (el) el.click();
      await new Promise((r) => setTimeout(r, 1500));
    }
    window.scrollTo(0, 0);
  }, id);
}

async function captureOne(page, id, pageIndex) {
  if (pageIndex > 0 && pageIndex % 8 === 0) {
    await page.setViewportSize(VIEWPORT);
  }
  await navigate(page, id);
  const meta = await page.evaluate(() => ({
    w: innerWidth,
    hash: location.hash,
    scrollH: document.documentElement.scrollHeight,
    blocked: /been blocked/i.test(document.body.innerText || ''),
  }));
  if (meta.blocked) return { ok: false, reason: 'blocked' };
  if (meta.w < 1400) return { ok: false, reason: `width ${meta.w}` };
  const path = `${outDir}/${id}.png`;
  await page.screenshot({ path, fullPage: true });
  let v = verifyImage(path, meta.scrollH);
  if (v.width < 1400) {
    await page.setViewportSize(VIEWPORT);
    await page.screenshot({ path, fullPage: true });
    v = verifyImage(path, meta.scrollH);
  }
  if (v.width < 1400) return { ok: false, reason: `width ${v.width}` };
  return { ok: true, ...v, hash: meta.hash };
}

const list = readFileSync(listPath, 'utf8')
  .split(/\r?\n/)
  .map((l) => l.trim())
  .filter(Boolean);
const results = JSON.parse(readFileSync(resultsPath, 'utf8'));
const done = new Set((results.samples || []).map((s) => s.id));
const pending = list.filter((id) => !done.has(id));

const browser = await chromium.launch({ headless: false });
const context = await browser.newContext({ viewport: VIEWPORT, storageState: storageStatePath });
const page = await context.newPage();
await page.goto('https://ourbasecamp.flowhcm.com/#/dashboard', {
  waitUntil: 'domcontentloaded',
  timeout: 60000,
});
await page.waitForTimeout(2500);
const start = await page.evaluate(() => ({
  blocked: /been blocked/i.test(document.body.innerText || ''),
  hash: location.hash,
}));
if (start.blocked) {
  await browser.close();
  console.log(JSON.stringify({ error: 'blocked at start', pending }));
  process.exit(2);
}

const failed = [];
let pageIndex = done.size;
for (const id of pending) {
  pageIndex += 1;
  try {
    const r = await captureOne(page, id, pageIndex);
    if (r.ok) {
      results.samples = results.samples || [];
      results.samples.push({ id, width: r.width, height: r.height, bytes: r.bytes });
      results.done = (results.done || 0) + 1;
    } else failed.push({ id, reason: r.reason });
  } catch (e) {
    failed.push({ id, reason: String(e.message || e) });
  }
}

writeFileSync(resultsPath, JSON.stringify(results));
const lastUrl = page.url();
await browser.close();
console.log(JSON.stringify({ done: results.samples.length, failed, lastUrl }));
