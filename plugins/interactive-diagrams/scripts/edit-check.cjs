#!/usr/bin/env node
/*
 * Browser check of edit mode (the diagram studio): open the web-shop example with ?edit=1 and select,
 * drag, scale, undo/redo, nudge, open and close a group, move and resize an open group, and save
 * (the POST to __studio/layout is answered here, so no server is needed; with --studio 1 it goes to a
 * running studio.py, which must answer "Saved layout.yml ..."). Reader mode must show no edit toolbar.
 * Writes the saved layout.yml and screenshots to --out.
 *
 *   python3 -m http.server -d plugins/interactive-diagrams/examples 8931 &
 *   CHROME=$CHROME node edit-check.cjs --url http://127.0.0.1:8931/web-shop/index.html --out <dir>
 *
 *   python3 studio.py <copy of web-shop>/diagram.yml --port 8940 --keep-running &
 *   CHROME=$CHROME node edit-check.cjs --url http://127.0.0.1:8940/index.html --out <dir> --studio 1
 *
 * Needs an http(s) page (Save does not POST from file://). Exit code 1 on any failure.
 */
const path = require('path');
const fs = require('fs');
const os = require('os');
const args = Object.fromEntries(
  process.argv.slice(2).reduce((acc, a, i, all) => (a.startsWith('--') ? [...acc, [a.slice(2), all[i + 1]]] : acc), [])
);
if (!args.url || !args.out) {
  console.error('usage: edit-check.cjs --url URL --out DIR [--chrome PATH] [--studio 1]');
  process.exit(2);
}
const work = args.work || process.env.DIAGRAM_TOOLS_DIR || path.join(os.homedir(), '.cache', 'interactive-diagrams');
const { chromium } = require(path.join(work, 'node_modules', 'playwright-core'));
const { url, out } = args;
fs.mkdirSync(out, { recursive: true });
let fails = 0;
const check = (ok, msg) => { console.log(`${ok ? '  ok  ' : '  FAIL'} ${msg}`); if (!ok) fails++; };
(async () => {
  const browser = await chromium.launch({ executablePath: args.chrome || process.env.CHROME });
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  let posted = null;
  const studio = Boolean(args.studio);
  await page.route('**/__studio/layout', (r) => {
    posted = r.request().postData();
    if (studio) return r.continue();
    return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, message: 'Saved by test' }) });
  });
  await page.goto(url + '?edit=1');
  await page.waitForSelector('.dgm.is-ready');
  await page.waitForTimeout(600);
  check(await page.isVisible('.dgm-editbar'), 'edit toolbar shows with ?edit=1');
  const box = async (id) => page.locator(`.dgm-node[data-id="${id}"] .dgm-hit, .dgm-group[data-id="${id}"] .dgm-frame`).first().boundingBox();
  const b0 = await box('customer');
  await page.mouse.click(b0.x + b0.width / 2, b0.y + 20);
  await page.waitForTimeout(200);
  check(await page.locator('.dgm-node[data-id="customer"].is-selected').count() === 1, 'click selects the component');
  check(!(await page.isVisible('.dgm-panel')), 'click in edit mode does not open the panel');
  check(await page.locator('.dgm-edit-handle').count() === 1, 'the selection has a resize handle');
  // drag
  await page.mouse.move(b0.x + b0.width / 2, b0.y + 20);
  await page.mouse.down();
  for (let i = 1; i <= 10; i++) await page.mouse.move(b0.x + b0.width / 2 - i * 16, b0.y + 20);
  await page.mouse.up();
  await page.waitForTimeout(500);
  const b1 = await box('customer');
  check(Math.abs(b1.x - b0.x + 160) < 12 && Math.abs(b1.y - b0.y) < 12, `drag moves the component (dy ${Math.round(b1.y - b0.y)}px, dx ${Math.round(b1.x - b0.x)}px)`);
  check((await page.textContent('.dgm-editbar-status')).startsWith('Unsaved'), 'status says unsaved');
  await page.screenshot({ path: `${out}/edit-moved.png` });
  // resize
  const h = await page.locator('.dgm-edit-handle').boundingBox();
  await page.mouse.move(h.x + 5, h.y + 5);
  await page.mouse.down();
  for (let i = 1; i <= 8; i++) await page.mouse.move(h.x + 5 + i * 8, h.y + 5 + i * 8);
  await page.mouse.up();
  await page.waitForTimeout(500);
  const b2 = await box('customer');
  check(b2.width > b1.width * 1.3, `the corner handle scales the component (${Math.round(b1.width)} → ${Math.round(b2.width)}px)`);
  // undo / redo
  await page.keyboard.press('Control+z');
  await page.waitForTimeout(400);
  const b3 = await box('customer');
  check(Math.abs(b3.width - b1.width) < 2, 'Ctrl+Z undoes the resize');
  await page.keyboard.press('Control+Shift+z');
  await page.waitForTimeout(400);
  check(Math.abs((await box('customer')).width - b2.width) < 2, 'Ctrl+Shift+Z redoes it');
  // nudge with the keyboard
  await page.focus('.dgm-stage');
  const before = await box('customer');
  await page.keyboard.press('ArrowRight');
  await page.waitForTimeout(400);
  const after = await box('customer');
  check(after.x > before.x + 3, `arrow key nudges the selected component (${Math.round(after.x - before.x)}px)`);
  // double-click opens a group
  const g = await box('shop');
  await page.mouse.dblclick(g.x + 120, g.y + 20);
  await page.waitForTimeout(900);
  check(await page.locator('.dgm-group[data-id="shop"]').count() === 0, 'double-click on an open group header closes it');
  const c = await box('shop');
  await page.mouse.dblclick(c.x + c.width / 2, c.y + 20);
  await page.waitForTimeout(900);
  check(await page.locator('.dgm-group[data-id="shop"]').count() === 1, 'double-click on a closed group opens it');
  // drag an open group: its children follow
  const fr = await page.locator('.dgm-group[data-id="shop"] .dgm-frame').boundingBox();
  const kid0 = await box('edge');
  await page.mouse.move(fr.x + fr.width / 2, fr.y + fr.height - 12);
  await page.mouse.down();
  for (let i = 1; i <= 8; i++) await page.mouse.move(fr.x + fr.width / 2 + i * 10, fr.y + fr.height - 12);
  await page.mouse.up();
  await page.waitForTimeout(600);
  const kid1 = await box('edge');
  check(kid1.x - kid0.x > 50, `moving an open group carries its children (${Math.round(kid1.x - kid0.x)}px)`);
  // resize the open group frame
  await page.locator('.dgm-group[data-id="shop"] .dgm-head').click();
  await page.waitForTimeout(200);
  const gh = await page.locator('.dgm-edit-handle').boundingBox();
  const frA = await page.locator('.dgm-group[data-id="shop"] .dgm-frame').boundingBox();
  await page.mouse.move(gh.x + 5, gh.y + 5);
  await page.mouse.down();
  for (let i = 1; i <= 6; i++) await page.mouse.move(gh.x + 5 + i * 15, gh.y + 5 + i * 15);
  await page.mouse.up();
  await page.waitForTimeout(600);
  const frB = await page.locator('.dgm-group[data-id="shop"] .dgm-frame').boundingBox();
  check(frB.width > frA.width + 40 && frB.height > frA.height + 40, `the handle grows an open group's frame (${Math.round(frA.width)}×${Math.round(frA.height)} → ${Math.round(frB.width)}×${Math.round(frB.height)})`);
  await page.screenshot({ path: `${out}/edit-group.png` });
  const shown = await Promise.all(['customer', 'edge', 'apps', 'payments'].map(async (id) => [id, await box(id)]));
  // save
  await page.keyboard.press('Control+s');
  await page.waitForFunction(() => !/^(Unsaved|Saving)/.test(document.querySelector('.dgm-editbar-status').textContent), null, { timeout: 30000 }).catch(() => {});
  check(posted && /containers:/.test(posted) && /customer: \{x: -?\d/.test(posted), 'Ctrl+S posts layout.yml to the studio');
  const said = await page.textContent('.dgm-editbar-status');
  check(studio ? said.startsWith('Saved layout.yml') : said === 'Saved by test', `status shows the server message (${said})`);
  if (posted) fs.writeFileSync(`${out}/layout.yml`, posted);
  fs.writeFileSync(`${out}/shown.json`, JSON.stringify(Object.fromEntries(shown)));
  // reader mode: nothing new
  const p2 = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  await p2.goto(url);
  await p2.waitForSelector('.dgm.is-ready');
  check((await p2.locator('.dgm-editbar').count()) === 0, 'reader mode has no edit toolbar');
  check(errors.length === 0, `no script errors${errors.length ? ': ' + errors.join(' | ') : ''}`);
  await browser.close();
  console.log(fails ? `FAILED (${fails})` : 'OK');
  process.exit(fails ? 1 : 0);
})();
