// CI: screenshot of the tool container's screen as the app shows it (kz.html).
//   node ci/gui-shot.js URL OUT.png
const { chromium } = require('playwright');

(async () => {
  const [url, out, size, action] = process.argv.slice(2);   // size: WxH of the page (default 1400x860); action: click
  const [width, height] = (size || '1400x860').split('x').map(Number);
  const exe = process.env.PW_CHROMIUM;
  const browser = await chromium.launch(exe ? { executablePath: exe } : {});
  try {
    const page = await browser.newPage({ viewport: { width, height } });
    await page.goto(url);
    await page.waitForFunction(() => document.title.includes('verbunden'), null, { timeout: 20000 });
    await page.waitForTimeout(2500);   // the screen resizes to the page, the tools redraw
    if (action === 'click') {   // like a person: move, then click (fast and slow), all through noVNC
      for (const [x, y, hold] of [[0.5, 0.5, 0], [0.4, 0.6, 150], [0.6, 0.4, 0]]) {
        await page.mouse.move(width * x - 20, height * y - 10);
        await page.mouse.move(width * x, height * y);
        await page.mouse.down();
        await page.waitForTimeout(hold);
        await page.mouse.up();
        await page.waitForTimeout(400);
      }
    }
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
