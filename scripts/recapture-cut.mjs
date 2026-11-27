import { chromium } from 'playwright';
import { mkdirSync, readFileSync, writeFileSync, copyFileSync, statSync, readdirSync } from 'fs';
import { join, dirname } from 'path';
import { fileURLToPath } from 'url';
import { spawnSync } from 'child_process';

const __dirname = dirname(fileURLToPath(import.meta.url));
const outDir = join(__dirname, '..', 'docs', 'FlowHCM-Manual', 'screenshots');
const cacheDir = 'd:\\AI_CACHE\\temp\\cursor\\screenshots';
const listPath = 'D:\\AI_CACHE\\temp\\recapture-cut.txt';
const storageStatePath = 'D:\\AI_CACHE\\temp\\flowhcm-storage.json';

mkdirSync(outDir, { recursive: true });
mkdirSync(cacheDir, { recursive: true });

const COOKIE = process.env.FLOWHCM_COOKIE;
if (!COOKIE) throw new Error('Set FLOWHCM_COOKIE to a FlowHCM session cookie before running this script.');

const BAD_BYTES = 52040;
const MIN_WIDTH = 1400;
const VIEWPORT = { width: 1600, height: 1000 };

const DASHBOARD_TABS = {
  'dashboard-ess': /ESS\s+DASHBOARD/i,
  'dashboard-attendance': /ATTENDANCE\s+DASHBOARD/i,
  'dashboard-payroll': /PAYROLL\s+DASHBOARD/i,
  'dashboard-employee-matrix': /EMPLOYEE\s+MATRIX/i,
  'dashboard-organogram': /ORGANOGRAM/i,
};

function verifyImage(filePath) {
  const bytes = statSync(filePath).size;
  const py = spawnSync(
    'python',
    [
      '-c',
      `from PIL import Image; im=Image.open(${JSON.stringify(filePath)}); print(im.size[0], im.size[1])`,
    ],
    { encoding: 'utf8' }
  );
  const parts = (py.stdout || '').trim().split(/\s+/);
  return { width: Number(parts[0]) || 0, height: Number(parts[1]) || 0, bytes };
}

async function navigate(page, id) {
  await page.evaluate(async (id) => {
    window.scrollTo(0, 0);
    const base = id.replace(/-add$/, '').replace(/-run$/, '');
    if (id.startsWith('dashboard-')) {
      location.hash = '#/dashboard';
    } else {
      location.hash = '#/' + base;
    }
    await new Promise((r) => setTimeout(r, 2800));
    window.scrollTo(0, 0);
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  }, id);
  await page.waitForTimeout(200);
}

async function clickDashboardTab(page, id) {
  const re = DASHBOARD_TABS[id];
  if (!re) return;
  await page.evaluate(async ({ patternSource, flags }) => {
    const re = new RegExp(patternSource, flags || 'i');
    const els = [...document.querySelectorAll('button,a,span,div,li')];
    const el = els.find((e) => {
      const t = (e.textContent || '').trim();
      return re.test(t) && t.length < 80;
    });
    if (el) el.click();
    await new Promise((r) => setTimeout(r, 1500));
    window.scrollTo(0, 0);
  }, { patternSource: re.source, flags: re.flags });
  await page.waitForTimeout(300);
}

async function clickByText(page, patterns) {
  return page.evaluate((patternSources) => {
    const res = patternSources.map((s) => new RegExp(s, 'i'));
    const els = [...document.querySelectorAll('button,a,span,div,i,[role=button]')];
    for (const re of res) {
      const el = els.find((e) => {
        const t = (e.textContent || e.getAttribute('aria-label') || '').trim();
        return re.test(t) && t.length < 120;
      });
      if (el) {
        el.click();
        return true;
      }
    }
    return false;
  }, patterns);
}

async function handleSpecialActions(page, id) {
  if (id === 'user-menu') {
    await page.goto('https://ourbasecamp.flowhcm.com/#/dashboard', { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(2800);
    await clickByText(page, ['Muhammad', 'Uma']);
    await page.waitForTimeout(1200);
    return;
  }
  if (id === 'others-menu') {
    await page.goto('https://ourbasecamp.flowhcm.com/#/dashboard', { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(2800);
    await clickByText(page, ['^OTHERS$']);
    await page.waitForTimeout(1200);
    return;
  }
  if (id === 'notifications') {
    await page.goto('https://ourbasecamp.flowhcm.com/#/dashboard', { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(2800);
    await page.evaluate(() => {
      const bell = document.querySelector('[class*="bell"], .fa-bell, .notification');
      if (bell) bell.click();
      else {
        const els = [...document.querySelectorAll('button,a,i,span')];
        const el = els.find((e) => /notification|bell/i.test(e.className + (e.getAttribute('aria-label') || '')));
        if (el) el.click();
      }
    });
    await page.waitForTimeout(1200);
    return;
  }
  if (id === 'change-password') {
    await page.goto('https://ourbasecamp.flowhcm.com/#/dashboard', { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(2800);
    await clickByText(page, ['Muhammad', 'Uma']);
    await page.waitForTimeout(800);
    await clickByText(page, ['Change Password']);
    await page.waitForTimeout(1200);
    return;
  }
  if (id.endsWith('-add') || id.endsWith('-run')) {
    const mode = id.endsWith('-run') ? 'run' : 'add';
    await page.evaluate((mode) => {
      const texts =
        mode === 'run'
          ? [/^\s*run\b/i, /^\s*ok\b/i, /process/i]
          : [/add new/i, /^\s*add\b/i, /^\s*apply\b/i, /^\s*new\b/i, /\+ add/i];
      const els = [...document.querySelectorAll('button,a,span,input[type=button]')];
      for (const re of texts) {
        const el = els.find((e) => re.test((e.textContent || e.value || '').trim()));
        if (el) {
          el.click();
          return;
        }
      }
    }, mode);
    await page.waitForTimeout(1200);
  }
}

async function saveShot(page, id) {
  const cachePath = join(cacheDir, `${id}.png`);
  const docPath = join(outDir, `${id}.png`);
  await page.screenshot({ path: cachePath, fullPage: false });
  copyFileSync(cachePath, docPath);
  return { cachePath, docPath };
}

async function captureOne(page, id, counter) {
  if (counter > 0 && counter % 10 === 0) {
    await page.setViewportSize(VIEWPORT);
  }

  const specialMenus = ['user-menu', 'others-menu', 'notifications', 'change-password'];
  if (specialMenus.includes(id)) {
    await handleSpecialActions(page, id);
  } else {
    await navigate(page, id);
    if (DASHBOARD_TABS[id]) await clickDashboardTab(page, id);
    if (id.endsWith('-add') || id.endsWith('-run')) await handleSpecialActions(page, id);
  }

  const state = await page.evaluate(() => ({
    w: innerWidth,
    blocked: /been blocked/i.test(document.body.innerText || ''),
    hash: location.hash,
  }));
  if (state.blocked) {
    return { ok: false, reason: 'been blocked' };
  }

  let paths = await saveShot(page, id);
  let v = verifyImage(paths.docPath);
  if (v.width < MIN_WIDTH || v.bytes === BAD_BYTES) {
    await page.setViewportSize(VIEWPORT);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.waitForTimeout(2000);
    paths = await saveShot(page, id);
    v = verifyImage(paths.docPath);
  }
  if (v.width < MIN_WIDTH) return { ok: false, reason: `width ${v.width}` };
  if (v.bytes === BAD_BYTES) return { ok: false, reason: 'bad bytes 52040' };
  return { ok: true, ...v };
}

function scanNarrow() {
  const narrow = [];
  for (const f of readdirSync(outDir)) {
    if (!f.endsWith('.png') || f.startsWith('_')) continue;
    const p = join(outDir, f);
    try {
      const v = verifyImage(p);
      if (v.width < MIN_WIDTH) narrow.push({ id: f.replace(/\.png$/i, ''), ...v });
    } catch {
      /* skip */
    }
  }
  narrow.sort((a, b) => a.width - b.width);
  return narrow;
}

async function main() {
  const idsFromFile = readFileSync(listPath, 'utf8')
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);

  const only = process.env.ONLY_IDS ? process.env.ONLY_IDS.split(',').map((s) => s.trim()).filter(Boolean) : null;
  const ids = only && only.length ? only : [...idsFromFile];
  try {
    const sysV = verifyImage(join(outDir, 'systemLogs.png'));
    if (sysV.width < MIN_WIDTH && !ids.includes('systemLogs')) {
      ids.push('systemLogs');
    }
  } catch {
    /* no file */
  }

  const browser = await chromium.launch({ headless: false });
  const context = await browser.newContext({
    viewport: VIEWPORT,
    storageState: storageStatePath,
  });
  const page = await context.newPage();
  await page.goto('https://ourbasecamp.flowhcm.com/#/dashboard', { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(2500);
  const start = await page.evaluate(() => ({
    hash: location.hash,
    w: innerWidth,
    blocked: /been blocked/i.test(document.body.innerText || ''),
    dash: /DASHBOARD/i.test(document.body.innerText || ''),
  }));
  if (
    start.blocked ||
    !start.dash ||
    start.hash.toLowerCase().includes('qrcode') ||
    start.hash.toLowerCase().includes('signin')
  ) {
    await browser.close();
    console.log(
      JSON.stringify({ error: 'Session invalid', start, recaptured: [], failed: ids.map((id) => ({ id, reason: 'session' })) })
    );
    process.exit(1);
  }

  const recaptured = [];
  const failed = [];
  for (let i = 0; i < ids.length; i++) {
    const id = ids[i];
    try {
      const r = await captureOne(page, id, i);
      if (r.ok) recaptured.push(id);
      else failed.push({ id, reason: r.reason });
    } catch (e) {
      failed.push({ id, reason: String(e.message || e) });
    }
  }

  const lastUrl = page.url();
  await browser.close();

  const narrowAll = scanNarrow();
  const result = {
    recaptured,
    failed,
    stillNarrow: narrowAll.length,
    sample: narrowAll.slice(0, 15),
    lastUrl,
  };
  writeFileSync(join(outDir, '_recapture-cut-result.json'), JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result));
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
