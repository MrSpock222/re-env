// CI: screenshot of the tool container's screen as the app shows it (kz.html).
//   node ci/gui-shot.js URL OUT.png
const { chromium } = require('playwright');

(async () => {
  const [url, out, size] = process.argv.slice(2);   // size: WxH of the page (default 1400x860)
  const [width, height] = (size || '1400x860').split('x').map(Number);
  const exe = process.env.PW_CHROMIUM;
  const browser = await chromium.launch(exe ? { executablePath: exe } : {});
  try {
    const page = await browser.newPage({ viewport: { width, height } });
    await page.goto(url);
    await page.waitForFunction(() => document.title.includes('verbunden'), null, { timeout: 20000 });
    await page.waitForTimeout(2500);   // the screen resizes to the page, the tools redraw
    await page.screenshot({ path: out });
    // remote screen size and the picture's size on the page (it must fit, scaled if needed)
    const sizes = await page.evaluate(() => {
      const c = document.querySelector('#screen canvas');
      const r = c.getBoundingClientRect();
      return { fb: [window.kzRfb._fbWidth, window.kzRfb._fbHeight], shown: [Math.round(r.width), Math.round(r.height)],
               page: [window.innerWidth, window.innerHeight] };
    });
    console.log('ok', out, JSON.stringify(sizes));
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(String(e)); process.exit(1); });
