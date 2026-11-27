import { chromium } from 'playwright';

const viewId = 'glass-browser-6f245abf-8220-46f5-a73a-fcd31d414173';
const urls = [
  `cursor-rpc-devtools://${viewId}`,
  `http://127.0.0.1:9222`,
  `http://127.0.0.1:9223`,
];
for (const url of urls) {
  try {
    const browser = await chromium.connectOverCDP(url, { timeout: 5000 });
    const contexts = browser.contexts();
    console.log(JSON.stringify({ url, ok: true, contexts: contexts.length }));
    await browser.close();
  } catch (e) {
    console.log(JSON.stringify({ url, ok: false, err: String(e.message || e) }));
  }
}
