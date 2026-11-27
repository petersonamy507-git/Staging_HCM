/**
 * Recapture viewport-only screenshots for fix-viewport.txt ids via Playwright CDP.
 */
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const VIEW_ID = 'glass-browser-6f245abf-8220-46f5-a73a-fcd31d414173';
const DEST_DIR = 'D:/flowhcm/docs/FlowHCM-Manual/screenshots';
const LIST = fs
  .readFileSync('D:/AI_CACHE/temp/fix-viewport.txt', 'utf8')
  .split(/\r?\n/)
  .map((l) => l.trim())
  .filter(Boolean);

const REPORT_HASHES = {
  attendanceReport: '#/attendanceReport?reportType=attendancedetail',
  hrReport: '#/hrReport?reportType=employeelistreport',
  leaveReport: '#/leaveReport?reportType=leaveRequest',
  payrollReport: '#/payrollReport?reportType=payslip',
};

function hashFor(id) {
  return REPORT_HASHES[id] || `#/${id}`;
}

const PREP_FN = (id) => `(async () => {
  const id = ${JSON.stringify(id)};
  const reportHashes = ${JSON.stringify(REPORT_HASHES)};
  const hash = reportHashes[id] || ('#/' + id);
  location.hash = hash;
  await new Promise(r => setTimeout(r, 2600));
  window.scrollTo(0, 0);
  const applyBtns = [...document.querySelectorAll('button, input[type="button"], a')].filter(b =>
    /^Apply$/i.test((b.innerText || b.value || '').trim()) && b.offsetParent !== null
  );
  const filterEls = [...document.querySelectorAll('button, a, span, div, label')].filter(el => {
    const t = (el.innerText || el.textContent || '').trim();
    return t === 'Filters' && el.offsetParent !== null && el.children.length < 8;
  });
  if (filterEls.length && applyBtns.length) {
    filterEls[0].click();
    await new Promise(r => setTimeout(r, 700));
  }
  for (const kw of ['Add', 'Export', 'Show Records']) {
    const btns = [...document.querySelectorAll('button, a')].filter(b =>
      (b.innerText || '').includes(kw) && b.offsetParent
    );
    if (btns.length) {
      btns[0].scrollIntoView({ block: 'start' });
      window.scrollBy(0, -70);
      break;
    }
  }
  window.scrollTo(0, window.scrollY);
  return { hash: location.hash, scrollY: window.scrollY };
})()`;

async function connectPage() {
  const urls = [
    `cursor-rpc-devtools://${VIEW_ID}`,
    'http://127.0.0.1:9222',
    'http://127.0.0.1:9223',
  ];
  let lastErr;
  for (const url of urls) {
    try {
      const browser = await chromium.connectOverCDP(url, { timeout: 15000 });
      const ctx = browser.contexts()[0];
      if (!ctx) throw new Error('no context');
      const pages = ctx.pages();
      let page =
        pages.find((p) => /ourbasecamp\.flowhcm\.com/i.test(p.url())) || pages[0];
      if (!page) throw new Error('no page');
      return { browser, page };
    } catch (e) {
      lastErr = e;
    }
  }
  throw lastErr || new Error('CDP connect failed');
}

async function setMetrics(cdp) {
  await cdp.send('Emulation.setDeviceMetricsOverride', {
    width: 1600,
    height: 1000,
    deviceScaleFactor: 1,
    mobile: false,
  });
}

async function main() {
  const { browser, page } = await connectPage();
  const cdp = await page.context().newCDPSession(page);
  const fixed = [];
  const failed = [];

  try {
    for (let i = 0; i < LIST.length; i++) {
      const id = LIST[i];
      if (i % 6 === 0) await setMetrics(cdp);

      try {
        await page.evaluate(PREP_FN(id));
        await page.keyboard.press('Escape');
        await page.waitForTimeout(200);

        const dest = path.join(DEST_DIR, `${id}.png`);
        await page.screenshot({ path: dest, fullPage: false, type: 'png' });
        const st = fs.statSync(dest);

        const dim = await page.evaluate(() => ({
          w: window.innerWidth,
          h: window.innerHeight,
        }));

        const pngSize = require('child_process')
          .execSync(`python -c "from PIL import Image; im=Image.open(r'${dest.replace(/\\/g, '/')}'); print(im.size[0], im.size[1])"`, {
            encoding: 'utf8',
          })
          .trim()
          .split(/\s+/);
        const w = parseInt(pngSize[0], 10);
        const h = parseInt(pngSize[1], 10);

        if (w >= 1500 && h >= 900 && h <= 1100) {
          fixed.push({ id, w, h, bytes: st.size });
          console.log(`OK ${id} ${w}x${h}`);
        } else if (h > 1200) {
          await page.screenshot({ path: dest, fullPage: false, type: 'png' });
          const st2 = fs.statSync(dest);
          const pngSize2 = require('child_process')
            .execSync(
              `python -c "from PIL import Image; im=Image.open(r'${dest.replace(/\\/g, '/')}'); print(im.size[0], im.size[1])"`,
              { encoding: 'utf8' }
            )
            .trim()
            .split(/\s+/);
          const w2 = parseInt(pngSize2[0], 10);
          const h2 = parseInt(pngSize2[1], 10);
          if (w2 >= 1500 && h2 >= 900 && h2 <= 1100) {
            fixed.push({ id, w: w2, h: h2, bytes: st2.size });
          } else {
            failed.push({ id, error: `retake dims ${w2}x${h2}`, w: w2, h: h2 });
          }
        } else {
          failed.push({ id, error: `dims ${w}x${h}`, w, h, bytes: st.size, inner: dim });
        }
      } catch (e) {
        failed.push({ id, error: String(e.message || e) });
        console.error(`FAIL ${id}`, e.message);
      }
    }
  } finally {
    await cdp.send('Emulation.clearDeviceMetricsOverride').catch(() => {});
    browser.close().catch(() => {});
  }

  const out = { fixed, failed };
  fs.writeFileSync('D:/AI_CACHE/temp/fix-viewport-result.json', JSON.stringify(out, null, 2));
  console.log(JSON.stringify(out));
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
