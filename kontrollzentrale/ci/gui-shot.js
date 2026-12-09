// CI: screenshot of the tool container's screen as the app shows it (kz.html).
//   node ci/gui-shot.js URL OUT.png
const { chromium } = require('playwright');

(async () => {
  const [url, out] = process.argv.slice(2);
  const exe = process.env.PW_CHROMIUM;
  const browser = await chromium.launch(exe ? { executablePath: exe } : {});
  try {
    const page = await browser.newPage({ viewport: { width: 1400, height: 860 } });
    await page.goto(url);
    await page.waitForFunction(() => document.title.includes('verbunden'), null, { timeout: 20000 });
    await page.waitForTimeout(2500);   // the screen resizes to the page, the tools redraw
    await page.screenshot({ path: out });
    console.log('ok', out);
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(String(e)); process.exit(1); });
