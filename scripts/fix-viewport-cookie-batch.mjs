import { chromium } from 'playwright';
import { readFileSync, writeFileSync, statSync } from 'fs';
import { spawnSync } from 'child_process';
import path from 'path';

const VIEWPORT = { width: 1600, height: 1000 };
const outDir = 'D:/flowhcm/docs/FlowHCM-Manual/screenshots';
const cacheDir = 'd:/AI_CACHE/temp/cursor/screenshots';
const listPath = 'D:/AI_CACHE/temp/fix-viewport.txt';

const COOKIE = process.env.FLOWHCM_COOKIE;
if (!COOKIE) throw new Error('Set FLOWHCM_COOKIE to a FlowHCM session cookie before running this script.');

async function prepPage(page, id) {
  await page.evaluate(async (id) => {
    const reportHashes = {
      attendanceReport: '#/attendanceReport?reportType=attendancedetail',
      hrReport: '#/hrReport?reportType=employeelistreport',
      leaveReport: '#/leaveReport?reportType=leaveRequest',
      payrollReport: '#/payrollReport?reportType=payslip',
    };
    const hash = reportHashes[id] || `#/${id}`;
    location.hash = hash;
    await new Promise((r) => setTimeout(r, 2600));
    window.scrollTo(0, 0);
    const applyBtns = [...document.querySelectorAll('button, input[type="button"], a')].filter(
      (b) => /^Apply$/i.test((b.innerText || b.value || '').trim()) && b.offsetParent !== null
    );
    const filterEls = [...document.querySelectorAll('button, a, span, div, label')].filter((el) => {
      const t = (el.innerText || el.textContent || '').trim();
      return t === 'Filters' && el.offsetParent !== null && el.children.length < 8;
    });
    if (filterEls.length && applyBtns.length) {
      filterEls[0].click();
      await new Promise((r) => setTimeout(r, 700));
    }
    for (const kw of ['Add', 'Export', 'Show Records']) {
      const btns = [...document.querySelectorAll('button, a')].filter(
        (b) => (b.innerText || '').includes(kw) && b.offsetParent
      );
      if (btns.length) {
        btns[0].scrollIntoView({ block: 'start' });
        window.scrollBy(0, -70);
        break;
      }
    }
  }, id);
  await page.keyboard.press('Escape');
  await page.waitForTimeout(150);
}

function pillowSize(filePath) {
  const py = spawnSync(
    'python',
    [
      '-c',
      `from PIL import Image; im=Image.open(r'${filePath.replace(/\\/g, '/')}'); print(im.size[0], im.size[1])`,
    ],
    { encoding: 'utf8' }
  );
  const parts = (py.stdout || '').trim().split(/\s+/);
  return { w: parseInt(parts[0], 10), h: parseInt(parts[1], 10) };
}

const list = readFileSync(listPath, 'utf8')
  .split(/\r?\n/)
  .map((l) => l.trim())
  .filter(Boolean);

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: VIEWPORT });
await context.addCookies([
  {
    name: 'globals',
    value: decodeURIComponent(COOKIE.replace(/^globals=/, '')),
    domain: 'ourbasecamp.flowhcm.com',
    path: '/',
  },
]);
const page = await context.newPage();
await page.goto('https://ourbasecamp.flowhcm.com/#/dashboard', {
  waitUntil: 'domcontentloaded',
  timeout: 90000,
});
await page.waitForTimeout(2000);
const start = await page.evaluate(() => ({
  hash: location.hash,
  blocked: /been blocked/i.test(document.body.innerText || ''),
  signin: /signin|qrcode/i.test(location.hash),
}));
if (start.blocked || start.signin) {
  await browser.close();
  console.log(JSON.stringify({ error: 'session invalid', start, fixed: [], failed: list.map((id) => ({ id, error: 'auth' })) }));
  process.exit(2);
}

const fixed = [];
const failed = [];
let pageIndex = 0;

for (const id of list) {
  pageIndex += 1;
  if ((pageIndex - 1) % 6 === 0) {
    await page.setViewportSize(VIEWPORT);
  }
  try {
    await prepPage(page, id);
    const dest = path.join(outDir, `${id}.png`);
    const cache = path.join(cacheDir, `${id}.png`);
    await page.screenshot({ path: dest, fullPage: false, type: 'png' });
    await page.screenshot({ path: cache, fullPage: false, type: 'png' });
    let { w, h } = pillowSize(dest);
    let bytes = statSync(dest).size;
    if (h > 1200) {
      await page.screenshot({ path: dest, fullPage: false, type: 'png' });
      ({ w, h } = pillowSize(dest));
      bytes = statSync(dest).size;
    }
    if (w >= 1500 && h >= 900 && h <= 1100) {
      fixed.push({ id, w, h, bytes });
    } else {
      failed.push({ id, error: `dims ${w}x${h}`, w, h, bytes });
    }
  } catch (e) {
    failed.push({ id, error: String(e.message || e) });
  }
}

await browser.close();
const out = { fixed, failed };
writeFileSync('D:/AI_CACHE/temp/fix-viewport-result.json', JSON.stringify(out, null, 2));
console.log(JSON.stringify(out));
