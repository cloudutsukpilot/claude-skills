#!/usr/bin/env node
/*
 * Check a built diagram page the way a reader's browser sees it (real CDNs: Font Awesome from cdnjs,
 * ELK from jsDelivr; only ads and analytics are blocked).
 *
 *   node preview.cjs --url file:///abs/path/diagrams/<name>/index.html --id <name> --out <dir> [--chrome PATH]
 *
 * --url can also be an http(s) page that embeds the diagram. --id is the diagram's name (build.py prints
 * it: the figure's DOM id without the `dgm-` prefix).
 *
 * In dark desktop, light desktop and light phone views it checks: the diagram lays out (is-ready), no
 * script errors, full width, no foreign styling, no raw Markdown leaking into the page, and at every
 * level no two components overlap (pills on top of components are reported too). On light desktop it
 * also checks every level's shape: the drawn width ÷ height stays between 0.5 and 2.0 from level 1 (or the
 * start level) to the deepest level, so the diagram reads as a rectangle (level 0 only gets a note; a
 * diagram arranged by hand, with a layout.yml, only gets notes: its shape is the owner's choice). It
 * also clicks through: expand a component, hover an arrow (protocol card), open a detail panel, zoom,
 * the start level, the sidebar (menus, buttons at its foot, folding), the zoom lock and (if the diagram
 * has one) the player and the tour; while a use-case step plays, only that step's arrows, pills and labels
 * stay clear and the rest fade (unless the diagram sets `focus: false`). Screenshots: <view>-level<N>.png, card.png, panel.png, edge-panel.png,
 * expanded.png, sidebar.png, zoom-locked.png, player-open.png, tour.png, collapsed.png. Exit code 1 if
 * any check fails.
 */
const path = require('path');
const fs = require('fs');

const args = Object.fromEntries(
  process.argv.slice(2).reduce((acc, a, i, all) => (a.startsWith('--') ? [...acc, [a.slice(2), all[i + 1]]] : acc), [])
);
const work = args.work || process.env.DIAGRAM_TOOLS_DIR || path.join(process.env.HOME, '.cache/interactive-diagrams');
const { chromium } = require(path.join(work, 'node_modules', 'playwright-core'));
if (!args.url || !args.id || !args.out) {
  console.error('usage: preview.cjs --url URL --id ID --out DIR [--chrome PATH]');
  process.exit(2);
}
fs.mkdirSync(args.out, { recursive: true });
const sel = `#dgm-${args.id.replace(/\//g, '--')}`;
const VIEWS = [
  { name: 'light-desktop', scheme: 'light', width: 1280, interact: true },
  { name: 'dark-desktop', scheme: 'dark', width: 1280 },
  { name: 'light-phone', scheme: 'light', width: 390 }
];
// The shape every level must keep (drawn width ÷ height), so the diagram reads as a rectangle, not a strip.
const ASPECT = [0.5, 2.0];
const BLOCK = /googlesyndication|googletagmanager|google-analytics|doubleclick|giscus|adservice/;

(async () => {
  const browser = await chromium.launch({ executablePath: args.chrome || process.env.CHROME });
  let failed = false;
  for (const v of VIEWS) {
    const page = await browser.newPage({ viewport: { width: v.width, height: v.width < 600 ? 820 : 1000 }, colorScheme: v.scheme });
    await page.route((u) => BLOCK.test(u.href), (r) => r.abort());
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    page.on('console', (m) => m.type() === 'error' && !/ERR_FAILED|ERR_BLOCKED/.test(m.text()) && errors.push(m.text()));
    const checks = [];
    const check = (ok, msg) => {
      checks.push(`${ok ? 'ok  ' : 'FAIL'} ${msg}`);
      if (!ok) failed = true;
    };
    const note = (msg) => checks.push(`note ${msg}`);
    // A stale ?dgm-<id>=0~~~ (old builds saved the layout in the URL) must not change the start level.
    const stale = new URL(args.url);
    stale.searchParams.set(sel.slice(1), '0~~~');
    await page.goto(stale.href, { waitUntil: 'load', timeout: 60000 }).catch(() => page.waitForLoadState('domcontentloaded'));
    await page.evaluate((s) => document.documentElement.setAttribute('data-mode', s), v.scheme);
    const fig = await page.$(sel);
    if (!fig) {
      check(false, `figure ${sel} not found (wrong id, or the include is missing)`);
      console.log(`[${v.name}]\n  ` + checks.join('\n  '));
      await page.close();
      continue;
    }
    await fig.scrollIntoViewIfNeeded();
    const ready = await page.waitForSelector(`${sel}.is-ready`, { timeout: 40000 }).then(() => true, () => false);
    check(ready, 'diagram laid out (ELK loaded, is-ready)');
    await page.waitForTimeout(900);
    // The sidebar opens folded on every page load; unfold it for the checks that use its menus.
    const sideBtn = await page.$(`${sel} [data-act="side-collapse"]`);
    const sideNav = !!sideBtn && (await sideBtn.isVisible());
    const folded = () => page.$eval(sel, (f) => f.classList.contains('is-side-collapsed'));
    if (sideNav) {
      check(await folded(), 'the sidebar opens folded');
      await sideBtn.click();
      await page.waitForTimeout(200);
    }
    const info = await page.evaluate((s) => {
      const f = document.querySelector(s);
      const cs = getComputedStyle(f);
      const t = (document.querySelector('article') || document.body).innerText;
      return {
        width: f.getBoundingClientRect().width,
        parent: f.parentElement.getBoundingClientRect().width - parseFloat(getComputedStyle(f.parentElement).paddingLeft) - parseFloat(getComputedStyle(f.parentElement).paddingRight),
        display: cs.display,
        font: cs.fontFamily,
        leaked: (t.match(/\{: #[\w-]+ \}|^#{2,4} \S/m) || [''])[0],
        max: f.querySelectorAll('.dgm-lvl').length - 1,
        startOn: [...f.querySelectorAll('.dgm-lvl')].findIndex((b) => b.classList.contains('is-on')),
        start: Math.min(JSON.parse(f.querySelector('.dgm-data').textContent).level ?? 1, f.querySelectorAll('.dgm-lvl').length - 1),
        tour: !!f.querySelector('.dgm-controls')
      };
    }, sel);
    check(info.width >= info.parent * 0.95, `full width (${Math.round(info.width)} of ${Math.round(info.parent)}px)`);
    check(info.display === 'block' && !/awesome/i.test(info.font), `no foreign styling (${info.display}, ${info.font.split(',')[0]})`);
    check(info.startOn === info.start, `opens at its start level (level ${info.startOn}, expected ${info.start}), whatever the URL says`);
    check(!page.url().includes(sel.slice(1)), 'the old layout parameter is dropped from the URL');
    check(!info.leaked, `page text renders as HTML${info.leaked ? ` (leaked ${JSON.stringify(info.leaked)})` : ''}`);

    // Every level: no overlapping components; pills on components are reported.
    const levels = v.interact ? [...Array(info.max + 1).keys()] : [1];
    for (const lvl of levels) {
      // Level buttons step one layer at a time, so wait for the walk to finish.
      await page.click(`${sel} .dgm-lvl[data-level="${lvl}"]`);
      await page.waitForFunction((s) => !document.querySelector(s).classList.contains('is-stepping'), sel, { timeout: 30000 });
      await page.waitForTimeout(900);
      const r = await page.evaluate((s) => {
        const f = document.querySelector(s);
        // Compare in diagram units (independent of zoom): each leaf's translate + its hit box.
        const boxes = [...f.querySelectorAll('.dgm-node')].map((n) => {
          const m = /translate\(([-\d.]+)px, ([-\d.]+)px\)/.exec(n.style.transform) || [0, 0, 0];
          const h = n.querySelector('.dgm-hit');
          return { id: n.dataset.id, x: +m[1], y: +m[2], w: +h.getAttribute('width'), h: +h.getAttribute('height') };
        });
        const over = [];
        for (let i = 0; i < boxes.length; i++)
          for (let j = i + 1; j < boxes.length; j++) {
            const a = boxes[i];
            const b = boxes[j];
            if (a.x + 3 < b.x + b.w && b.x + 3 < a.x + a.w && a.y + 3 < b.y + b.h && b.y + 3 < a.y + a.h) over.push(`${a.id}/${b.id}`);
          }
        const pills = [...f.querySelectorAll('.dgm-pill')].map((p) => {
          const m = /translate\(([-\d.]+),([-\d.]+)\)/.exec(p.getAttribute('transform')) || [0, 0, 0];
          const w = +p.querySelector('rect').getAttribute('width');
          return { x: +m[1] - w / 2, y: +m[2] - 10, w, h: 20, t: p.textContent };
        });
        let pillHits = 0;
        for (const p of pills) for (const b of boxes) if (p.x < b.x + b.w - 4 && b.x + 4 < p.x + p.w && p.y < b.y + b.h - 4 && b.y + 4 < p.y + p.h) pillHits++;
        // The drawn extent of every group and component, in diagram units (arrows and pills excluded).
        const ext = ['.dgm-groups', '.dgm-nodes'].map((q) => f.querySelector(q).getBBox()).filter((b) => b.width && b.height);
        const x0 = Math.min(...ext.map((b) => b.x));
        const y0 = Math.min(...ext.map((b) => b.y));
        const w = Math.max(...ext.map((b) => b.x + b.width)) - x0;
        const h = Math.max(...ext.map((b) => b.y + b.height)) - y0;
        let hand = false;
        try {
          hand = Boolean(JSON.parse(f.querySelector('.dgm-data').textContent).placement);
        } catch (e) {
          /* no data block: not hand placed */
        }
        return { leaves: boxes.length, groups: f.querySelectorAll('.dgm-group').length, links: f.querySelectorAll('.dgm-link').length, over, pillHits, w, h, hand };
      }, sel);
      check(r.over.length === 0, `level ${lvl}: ${r.leaves} components, ${r.groups} groups, ${r.links} arrows, no overlaps${r.over.length ? ` (overlap: ${r.over.slice(0, 5).join(', ')})` : ''}`);
      if (r.pillHits) note(`level ${lvl}: ${r.pillHits} protocol pill(s) touch a component`);
      // Shape: from level 1 (or the start level, if deeper) to the deepest level, the drawn diagram stays
      // a rectangle. Level 0, a handful of components in context, only gets a note, as does every level of
      // a diagram arranged by hand (layout.yml): the owner chose that shape.
      if (v.interact && r.h > 0) {
        const ratio = r.w / r.h;
        const fits = ratio >= ASPECT[0] && ratio <= ASPECT[1];
        const msg = `level ${lvl}: shape ${Math.round(r.w)} × ${Math.round(r.h)}, width ÷ height ${ratio.toFixed(2)} (keep ${ASPECT[0]} to ${ASPECT[1]}${fits ? '' : ratio > ASPECT[1] ? '; too wide: stack sibling groups with direction: down, or wrap: true at the top' : '; too tall: put stacked groups side by side'})`;
        if (lvl >= Math.max(1, info.start) && !r.hand) check(fits, msg);
        else note(msg);
      }
      // People start on the left: every top-level person (icon user or users) is drawn at or left of the
      // left edge of every other top-level component (unless `people: auto`).
      if (v.interact) {
        const pl = await page.evaluate((s) => {
          const f = document.querySelector(s);
          const d = JSON.parse(f.querySelector('.dgm-data').textContent);
          if (d.people === 'auto') return null;
          const left = (n) => {
            const el = f.querySelector(`.dgm-group[data-id="${n.id}"] .dgm-frame, .dgm-node[data-id="${n.id}"] .dgm-disc`);
            return el ? el.getBoundingClientRect().left : null;
          };
          const top = (d.nodes || []).map((n) => ({ id: n.id, person: ['user', 'users'].includes(n.icon), x: left(n) })).filter((n) => n.x != null);
          const people = top.filter((n) => n.person);
          const others = top.filter((n) => !n.person);
          if (!people.length || !others.length) return null;
          const edge = Math.min(...others.map((n) => n.x));
          return { bad: people.filter((n) => n.x > edge + 4).map((n) => n.id), ids: people.map((n) => n.id) };
        }, sel);
        if (pl) check(!pl.bad.length, `level ${lvl}: people start on the left (${pl.ids.join(', ')})${pl.bad.length ? `; ${pl.bad.join(', ')} drawn right of another top-level component` : ''}`);
      }
      await fig.screenshot({ path: path.join(args.out, `${v.name}-level${lvl}.png`) });
    }

    if (v.interact) {
      await page.click(`${sel} .dgm-lvl[data-level="1"]`);
      await page.waitForFunction((s) => !document.querySelector(s).classList.contains('is-stepping'), sel, { timeout: 30000 });
      await page.waitForTimeout(900);
      const stage = await (await page.$(`${sel} .dgm-stage`)).boundingBox();
      // The player's tab hangs from the top of the canvas: only what is below it counts as in view.
      const tabsBox = null;
      const topClear = tabsBox ? tabsBox.y + tabsBox.height - stage.y + 8 : 10;
      const visible = async (css) => {
        for (const el of await page.$$(`${sel} ${css}`)) {
          const r = await el.boundingBox();
          if (r && r.x > stage.x + 10 && r.y > stage.y + topClear && r.x + r.width < stage.x + stage.width - 10 && r.y + r.height < stage.y + stage.height - 10) return [el, r];
        }
        return [null, null];
      };
      // Expand on click.
      const [coll] = await visible('.dgm-node.is-collapsible');
      if (coll) {
        const before = await page.$$eval(`${sel} .dgm-group`, (x) => x.length);
        // Stable layout: component centers (diagram units) and the camera, before and after.
        const snap = () =>
          fig.evaluate((f) => {
            const d = f._dgm;
            const c = {};
            for (const [id, p] of d.pos) c[id] = p.c || [p.x + p.w / 2, p.y + p.h / 2];
            return { stable: d.stable, cam: { ...d.cam }, c };
          });
        const s0 = await snap();
        const cid = await coll.getAttribute('data-id');
        await coll.click();
        await page.waitForTimeout(1600);
        const after = await page.$$eval(`${sel} .dgm-group`, (x) => x.length);
        check(after > before, `click expands a component (groups ${before} → ${after})`);
        await fig.screenshot({ path: path.join(args.out, 'expanded.png') });
        if (s0.stable) {
          // Each component's anchor point (`c`, its layout center) on screen, before and after.
          const s1 = await snap();
          const scr = (s, id) => [s.cam.x + s.cam.k * s.c[id][0], s.cam.y + s.cam.k * s.c[id][1]];
          const [a, b] = [scr(s0, cid), scr(s1, cid)];
          const moved = Math.hypot(a[0] - b[0], a[1] - b[1]);
          check(moved < 2, `stable layout: the opened component stays where it was on screen (moved ${moved.toFixed(1)}px)`);
          const sign = (v) => (Math.abs(v) < 0.5 ? 0 : Math.sign(v));
          const flipped = Object.keys(s0.c).filter(
            (id) => id !== cid && s1.c[id] && [0, 1].some((i) => sign(s0.c[id][i] - s0.c[cid][i]) !== sign(s1.c[id][i] - s1.c[cid][i]))
          );
          check(!flipped.length, `stable layout: the others stay on their side of it${flipped.length ? ` (crossed: ${flipped.join(', ')})` : ''}`);
          await fig.evaluate((f, id) => f._dgm.toggle(id), cid);
          await page.waitForTimeout(1600);
          const s2 = await snap();
          const off = Object.keys(s0.c).filter((id) => !s2.c[id] || Math.hypot(s0.c[id][0] - s2.c[id][0], s0.c[id][1] - s2.c[id][1]) > 0.5);
          check(!off.length, `stable layout: closing it puts every component back${off.length ? ` (not back: ${off.join(', ')})` : ''}`);
          const back = Math.hypot(scr(s2, cid)[0] - a[0], scr(s2, cid)[1] - a[1]);
          check(back < 2, `stable layout: and on screen it is where it started (${back.toFixed(1)}px off)`);
          // Open it again, as the rest of the walk expects.
          await fig.evaluate((f, id) => f._dgm.toggle(id), cid);
          await page.waitForTimeout(1600);
        }
      } else note('no expandable component in view at level 1');
      // Protocol card on hover.
      const [, pr] = await visible('.dgm-pill');
      if (pr) {
        await page.mouse.move(pr.x + pr.width / 2, pr.y + pr.height / 2);
        await page.waitForTimeout(2200);
        const shown = await page.$eval(`${sel} .dgm-card`, (c) => !c.hidden && c.textContent.length > 10);
        check(shown, 'hovering an arrow shows its protocol card');
        check(await page.$eval(`${sel} .dgm-card`, (c) => !!(c.querySelector('.dgm-card-why') || '').textContent), 'the card says why the connection exists');
        await fig.screenshot({ path: path.join(args.out, 'card.png') });
        await page.mouse.move(2, 2);
        await page.waitForTimeout(400);
        // Click the pill: the side panel shows the connection with its certificates.
        await page.mouse.click(pr.x + pr.width / 2, pr.y + pr.height / 2);
        await page.waitForTimeout(700);
        const certs = await page.$eval(`${sel} .dgm-panel`, (p) => !p.hidden && { n: p.querySelectorAll('.dgm-cert').length, any: !!p.querySelector('.dgm-certs') });
        const ex = await page.$eval(`${sel} .dgm-panel`, (p) => ({ groups: [...p.querySelectorAll('.dgm-ex-grp .dgm-ex-tag')].map((t) => t.textContent), msgs: p.querySelectorAll('.dgm-ex-msg').length, on: !!p.querySelector('.dgm-ex-grp.is-on') }));
        if (ex.msgs) check(ex.groups.length > 0 && ex.on, `the arrow's panel plays one exchange: ${ex.groups.join(' → ')} (${ex.msgs} messages)`);
        if (certs && certs.any) check(certs.n > 0, `clicking an arrow opens its panel with ${certs.n} certificate card(s)`);
        else note('the clicked arrow has no `certs`');
        const order = await page.$eval(`${sel} .dgm-panel`, (p) => {
          const ex = p.querySelector('.dgm-exchange'); const c = p.querySelector('.dgm-certs');
          const d = p.querySelector('details.dgm-cert');
          if (d) d.querySelector('summary').click();
          return { first: !ex || !c || !!(ex.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_FOLLOWING), closed: !d || !p.querySelector('details.dgm-cert[open]:not(:first-of-type)'), opens: !d || d.open };
        });
        check(order.first && order.opens, 'the exchange comes before the certificates, which open on a click');
        await fig.screenshot({ path: path.join(args.out, 'edge-panel.png') });
        await page.click(`${sel} .dgm-panel-close`).catch(() => {});
      } else note('no protocol pill in view at level 1');
      // Detail panel.
      const [leaf] = await visible('.dgm-node.has-detail:not(.is-collapsible)');
      if (leaf) {
        await leaf.click();
        await page.waitForTimeout(800);
        check(await page.$eval(`${sel} .dgm-panel`, (p) => !p.hidden && p.textContent.length > 20), 'clicking a component opens its detail panel');
        const facts = await page.$eval(`${sel} .dgm-panel`, (p) => p.querySelector('.dgm-facts') && {
          lead: !!p.querySelector('.dgm-lead')?.textContent.trim(), how: !!p.querySelector('.dgm-how'),
          reach: !!p.querySelector('.dgm-links, .dgm-api'), badge: p.querySelector('.dgm-status')?.textContent || '' });
        if (facts) check(facts.lead && facts.how && facts.reach, `the panel shows a lead sentence, how it works and a link or API${facts.badge ? ` (badge: ${facts.badge})` : ''}`);
        else note('the clicked component has no `facts`');
        await fig.screenshot({ path: path.join(args.out, 'panel.png') });
        await page.click(`${sel} .dgm-panel-close`);
      } else note('no detail component in view at level 1');
      // Legend, footer and glossary: every class, zone and boundary the data uses has a legend entry; `meta`
      // fills the footer; every glossary term is listed and underlined in the panels.
      const notation = await page.$eval(sel, (f) => {
        const d = JSON.parse(f.querySelector('.dgm-data').textContent);
        const walk = (ns, out = []) => { for (const n of ns || []) { out.push(n); walk(n.children, out); } return out; };
        const all = walk(d.nodes);
        const legend = [...f.querySelectorAll('.dgm-legend span')].map((s) => s.className || 'kind');
        const want = { 'dgm-lg-data': Object.keys(d.data_classes || {}).length, 'dgm-lg-tag': new Set(all.map((n) => n.trust).filter(Boolean)).size, 'dgm-lg-box': all.some((n) => n.boundary === 'network') ? 1 : 0, 'dgm-lg-ha': all.some((n) => n.ha) ? 1 : 0 };
        const miss = Object.entries(want).filter(([c, k]) => legend.filter((x) => x === c).length !== k).map(([c]) => c);
        return { miss, entries: legend.length, meta: !!d.meta, metaText: f.querySelector('.dgm-meta')?.textContent.trim() || '',
          terms: Object.keys(d.glossary || {}).length, listed: f.querySelectorAll('.dgm-menu-glossary dt').length };
      }, sel);
      check(!notation.miss.length, `the legend explains the notation used (${notation.entries} entries${notation.miss.length ? `; missing ${notation.miss.join(', ')}` : ''})`);
      if (notation.meta) check(notation.metaText.length > 10, `the footer shows scope, as of and sources (${notation.metaText.slice(0, 60)}…)`);
      else note('no `meta:` (scope, as_of, owner, sources), so there is no footer');
      if (notation.terms) {
        check(notation.listed === notation.terms, `the Glossary menu lists ${notation.listed} of ${notation.terms} terms`);
        const abbr = await page.evaluate((s) => {
          const f = document.querySelector(s);
          const leaves = [...f.querySelectorAll('.dgm-node.has-detail')];
          return leaves.length;
        }, sel);
        if (abbr) {
          const n = await page.evaluate(async (s) => {
            const f = document.querySelector(s);
            for (const g of f.querySelectorAll('.dgm-node.has-detail:not(.is-collapsible)')) {
              g.dispatchEvent(new MouseEvent('click', { bubbles: true }));
              await new Promise((r) => setTimeout(r, 120));
              const k = f.querySelectorAll('.dgm-panel abbr.dgm-abbr').length;
              if (k) return k;
            }
            return 0;
          }, sel);
          check(n > 0, `glossary terms are underlined with their meaning in a component's panel (${n})`);
          await page.click(`${sel} .dgm-panel-close`).catch(() => {});
          await page.waitForTimeout(400);
        }
      } else note('no `glossary:`');
      // View tabs: each reveals and highlights its own arrows.
      const tabs = await page.$$eval(`${sel} .dgm-vtab`, (x) => x.map((b) => b.dataset.view));
      for (const v of tabs.filter(Boolean)) {
        await page.click(`${sel} .dgm-vtab[data-view="${v}"]`);
        await page.waitForTimeout(1800);
        const r = await page.evaluate((s) => {
          const f = document.querySelector(s);
          const boxes = [...f.querySelectorAll('.dgm-node')].map((n) => {
            const m = /translate\(([-\d.]+)px, ([-\d.]+)px\)/.exec(n.style.transform) || [0, 0, 0];
            const h = n.querySelector('.dgm-hit');
            return { x: +m[1], y: +m[2], w: +h.getAttribute('width'), h: +h.getAttribute('height') };
          });
          let over = 0;
          for (let i = 0; i < boxes.length; i++)
            for (let j = i + 1; j < boxes.length; j++) {
              const a = boxes[i];
              const b = boxes[j];
              if (a.x + 3 < b.x + b.w && b.x + 3 < a.x + a.w && a.y + 3 < b.y + b.h && b.y + 3 < a.y + a.h) over++;
            }
          return { hot: f.querySelectorAll('.dgm-link.is-view').length, links: f.querySelectorAll('.dgm-link').length, faded: f.querySelectorAll('.is-faded').length, over };
        }, sel);
        if (v === '*') check(r.faded === 0 && r.over === 0, `Show all draws every view's arrows (${r.links}), nothing faded, no overlaps`);
        else check(r.hot > 0 && r.over === 0, `view tab "${v}" highlights ${r.hot} arrow(s), no overlaps`);
        await fig.screenshot({ path: path.join(args.out, `view-${v === '*' ? 'all' : v}.png`) });
      }
      if (tabs.length) {
        await page.click(`${sel} .dgm-vtab[data-view=""]`);
        await page.waitForTimeout(1500);
      }
      // Sidebar: Levels, Views (if any) and Use cases (if more than one) are collapsible menus; the zoom,
      // Fit and fullscreen buttons sit at its foot and stay in view.
      const side = await page.$eval(sel, (f) => ({
        menus: [...f.querySelectorAll('.dgm-menu')].map((m) => m.className.match(/dgm-menu-(\w+)/)[1]),
        foot: [...f.querySelectorAll('.dgm-side-foot [data-act]')].map((b) => b.dataset.act),
        tabsOnCanvas: !!f.querySelector('.dgm-stage .dgm-vtab, .dgm-toolbar')
      }));
      check(side.menus[0] === 'levels' && !side.tabsOnCanvas && ['zoom-in', 'zoom-out', 'fit', 'full'].every((a) => side.foot.includes(a)),
        `sidebar menus ${side.menus.join(', ')}; ${side.foot.join(', ')} at its foot; nothing on top of the canvas`);
      const head = await page.$(`${sel} .dgm-menu-levels .dgm-menu-head`);
      await head.click();
      const shut = await page.$eval(`${sel} .dgm-menu-levels .dgm-menu-items`, (x) => !x.offsetParent);
      await head.click();
      const back = await page.$eval(`${sel} .dgm-menu-levels .dgm-menu-items`, (x) => !!x.offsetParent);
      check(shut && back, 'a menu head folds and unfolds its items');
      await fig.screenshot({ path: path.join(args.out, 'sidebar.png') });
      // Zoom.
      const t0 = await page.$eval(`${sel} .dgm-view`, (g) => g.getAttribute('transform'));
      await page.click(`${sel} [data-act="zoom-in"]`);
      await page.waitForTimeout(300);
      check((await page.$eval(`${sel} .dgm-view`, (g) => g.getAttribute('transform'))) !== t0, 'zoom button changes the view');
      // Zoom lock: the zoom buttons, Ctrl + scroll and Fit keep the scale; unlocking zooms again.
      const scale = () => page.$eval(`${sel} .dgm-view`, (g) => +/scale\(([^)]+)\)/.exec(g.getAttribute('transform'))[1]);
      await page.click(`${sel} [data-act="zoom-lock"]`);
      const k0 = await scale();
      const btnOff = await page.$eval(`${sel} [data-act="zoom-in"]`, (b) => b.disabled);
      const st = await page.$(`${sel} .dgm-stage`);
      const sb = await st.boundingBox();
      await page.mouse.move(sb.x + sb.width / 2, sb.y + sb.height / 2);
      await page.keyboard.down('Control');
      await page.mouse.wheel(0, -400);
      await page.keyboard.up('Control');
      await page.click(`${sel} [data-act="fit"]`);
      await page.waitForTimeout(700);
      check(btnOff && Math.abs((await scale()) - k0) < 1e-3, 'zoom lock holds the scale (buttons off, Ctrl + scroll and Fit only pan)');
      await (await page.$(`${sel} .dgm-side-foot`)).screenshot({ path: path.join(args.out, 'zoom-locked.png') });
      await page.click(`${sel} [data-act="zoom-lock"]`);
      await page.click(`${sel} [data-act="zoom-in"]`);
      await page.waitForTimeout(300);
      check(Math.abs((await scale()) - k0) > 1e-3, 'unlocking the zoom lets the buttons zoom again');
      // The player's controls are in the step box (bottom right), which shows while a use case runs.
      // A click on a use case opens it and plays; the checks below open it directly when it has gone.
      const openPlayer = async () => {
        await page.$eval(sel, (f) => { if (!f.querySelector('.dgm-banner.is-on')) f._dgm.showBox(true); });
        await page.waitForSelector(`${sel} .dgm-banner.is-on .dgm-controls`, { state: 'visible', timeout: 3000 });
      };
      const ctl = async (a) => {
        await openPlayer();
        await page.click(`${sel} .dgm-banner [data-act="${a}"]`);
      };
      // Pick a use case for a check that steps by hand: the click plays it, so pause it straight away.
      const pick = async (i = 0) => {
        const b = (await page.$$(`${sel} .dgm-scn`))[i];
        if (!b) return;
        await b.click();
        await page.$eval(sel, (f) => { f._dgm.stop(); f._dgm.k = -1; });
      };
      const goStep = (k) => page.$eval(sel, (f, i) => { f._dgm.stop(); f._dgm.showStep(i, true); }, k);
      const stepCount = () => page.$eval(sel, (f) => f._dgm.steps.length);
      // Use cases close the open groups they don't use, and put the reader's layout back afterwards.
      if (info.tour) {
        // No box before a use case is played; a click on a use case opens it across the bottom of the
        // canvas, the description on the left and the controls in a 2 x 4 grid on the right (on a phone,
        // in a row under the description), and plays; its close button stops and hides it.
        const idle = await page.$eval(`${sel} .dgm-banner`, (b) => !b.classList.contains('is-on'));
        check(idle, 'no player box before a use case is played');
        const layout0 = await page.$$eval(`${sel} [data-kind="group"]`, (x) => x.length);
        await page.click(`${sel} .dgm-scn`);
        await page.waitForTimeout(2500);
        const pos = await page.$eval(sel, (f) => {
          const st = f.querySelector('.dgm-stage').getBoundingClientRect();
          const b = f.querySelector('.dgm-banner').getBoundingClientRect();
          const c = f.querySelector('.dgm-banner .dgm-controls');
          return {
            on: f.querySelector('.dgm-banner').classList.contains('is-on'),
            playing: f._dgm.playing,
            right: Math.round(st.right - b.right),
            left: Math.round(b.left - st.left),
            bottom: Math.round(st.bottom - b.bottom),
            w: Math.round(b.width),
            sw: Math.round(st.width),
            ctl: !!c && c.getBoundingClientRect().bottom <= b.bottom + 1,
            beside: !!c && c.getBoundingClientRect().left > f.querySelector('.dgm-banner-main').getBoundingClientRect().right - 1,
            rows: c ? new Set([...c.querySelectorAll('.dgm-btn')].map((x) => Math.round(x.getBoundingClientRect().top))).size : 0,
            old: !!f.querySelector('.dgm-player, .dgm-dot'),
          };
        });
        check(pos.on && pos.playing, 'a click on a use case opens the player box and plays it');
        const phone = pos.sw < 560;
        check(
          pos.right < 24 && pos.left < 24 && pos.bottom < 24 && pos.ctl && !pos.old && (phone ? pos.rows <= 2 : pos.beside && pos.rows === 2),
          `the box spans the bottom of the canvas (${pos.w} of ${pos.sw}px), the controls ${phone ? 'under the description' : 'beside it in 2 rows'}`,
        );
        await fig.screenshot({ path: path.join(args.out, 'player-open.png') });
        await page.click(`${sel} .dgm-banner-close`);
        await page.waitForTimeout(2500);
        const closed = await page.$eval(sel, (f) => !f.querySelector('.dgm-banner').classList.contains('is-on') && !f._dgm.playing);
        check(closed && (await page.$$eval(`${sel} [data-kind="group"]`, (x) => x.length)) === layout0, 'the close button stops the use case, hides the box and puts the layout back');
        const lvls = await page.$$(`${sel} .dgm-lvl`);
        await lvls[lvls.length - 1].click();
        await page.waitForFunction((s) => !document.querySelector(`${s}.is-stepping`), sel, { timeout: 20000 }).catch(() => {});
        await page.waitForTimeout(900);
        const openGroups = () => page.$$eval(`${sel} [data-kind="group"]`, (x) => x.length);
        const before = await openGroups();
        await pick();
        await ctl('next');
        await page.waitForTimeout(1500);
        const during = await openGroups();
        const hidden = await page.$$eval(`${sel} .is-faded`, (x) => x.length);
        const tabOn = await page.$eval(`${sel} .dgm-vtab.is-on`, (b) => b.dataset.view).catch(() => null);
        check(hidden === 0 && (tabOn === '*' || !tabs.length), `while a use case runs Show all is on and no view tab fades anything (${hidden} faded by a view, tab ${tabOn})`);
        await ctl('prev');
        await page.waitForTimeout(1500);
        const after = await openGroups();
        if (during < before) check(true, `a use case closes groups it doesn't use (${before} → ${during} open)`);
        else note(`the first use case uses every open group (${before} open)`);
        check(after === before, `rewinding the use case restores the reader's layout (${after} of ${before} open groups)`);
      }
      // Lock mode: on level 1 with one group opened by hand, a use case plays without opening or
      // closing anything and without moving a component; the packet (or a pulse) still runs.
      if (info.tour && (await page.$(`${sel} [data-act="lock"]`))) {
        const lvls = await page.$$(`${sel} .dgm-lvl`);
        await lvls[Math.min(1, lvls.length - 1)].click();
        await page.waitForFunction((s) => !document.querySelector(`${s}.is-stepping`), sel, { timeout: 20000 }).catch(() => {});
        await page.waitForTimeout(900);
        const closed = await page.$(`${sel} .dgm-node.is-collapsible`);
        if (closed) {
          await closed.click();
          await page.waitForTimeout(1200);
        }
        const layout = () =>
          page.$eval(sel, (f) => ({
            open: [...f.querySelectorAll('.dgm-group')].map((g) => g.dataset.id).sort().join(','),
            pos: [...f.querySelectorAll('.dgm-node')].map((n) => `${n.dataset.id}@${n.style.transform}`).sort().join('|'),
          }));
        const before = await layout();
        await ctl('lock');
        await page.waitForTimeout(300);
        check(await page.$eval(`${sel} [data-act="lock"]`, (b) => b.getAttribute('aria-pressed') === 'true'), 'the padlock turns lock mode on');
        await pick();
        await page.waitForTimeout(600);
        const steps = Math.min(4, await stepCount());
        let same = true;
        let moved = false;
        for (let i = 0; i < steps; i++) {
          await ctl('next');
          const ran = await page
            .waitForFunction((s) => document.querySelector(`${s} .dgm-packet, ${s} .is-pulsing`), sel, { timeout: 6000, polling: 50 })
            .then(() => true, () => false);
          moved ||= ran;
          if (i === 0) await fig.screenshot({ path: path.join(args.out, 'step-locked.png') });
          await page.waitForTimeout(2200);
          const now = await layout();
          same &&= now.open === before.open && now.pos === before.pos;
        }
        check(same, `lock mode keeps the layout through ${steps} step(s) (open groups: ${before.open || 'none'})`);
        check(moved, 'lock mode still moves a packet (or pulses a closed component)');
        for (let i = 0; i <= steps; i++) {
          await ctl('prev');
          await page.waitForTimeout(150);
        }
        await page.waitForTimeout(1200);
        check((await layout()).open === before.open, 'rewinding a locked use case leaves the layout as it was');
        // Lock mode: consecutive steps inside one closed component are one step, with one card listing them,
        // and the use case's count in the menu drops to match.
        const grp = await page.$eval(sel, (f) => {
          const d = f._dgm;
          const cur = d.scenarios.indexOf(d.scn);
          for (let i = 0; i < d.scenarios.length; i++) {
            d.selectScenario(i);
            const k = d.steps.findIndex((x) => x.merged);
            if (k >= 0) return { i, k, raw: d.rawSteps.length, now: d.steps.length, n: d.steps[k].merged.length, meta: f.querySelectorAll('.dgm-scn-meta')[i].textContent };
          }
          d.selectScenario(cur);
          return null;
        });
        if (grp) {
          check(grp.now < grp.raw && grp.meta.startsWith(`${grp.now} step`), `lock mode groups ${grp.n} steps inside one closed component: ${grp.raw} → ${grp.now} steps, and the menu says ${grp.meta}`);
          await page.$eval(sel, (f) => f._dgm.showBox(true));
          await goStep(grp.k);
          await page.waitForTimeout(3500);
          const card = await page.$eval(sel, (f) => ({
            n: f.querySelector('.dgm-banner-n').textContent,
            title: f.querySelector('.dgm-banner-title').textContent,
            items: f.querySelectorAll('.dgm-banner-text strong').length,
          }));
          check(card.n === `${grp.k + 1}/${grp.now}` && card.title.includes(`${grp.n} steps`) && card.items >= grp.n, `one card lists the grouped steps ("${card.title}", ${card.n})`);
          await fig.screenshot({ path: path.join(args.out, 'step-grouped.png') });
          await page.$eval(sel, (f) => f._dgm.closeBox());
          await page.waitForTimeout(1200);
        } else note('lock mode groups no steps at this layout (no two consecutive steps inside one closed component)');
        // At every level, grouping never folds a use case of two or more steps into a single step.
        const short = await page.$eval(sel, async (f) => {
          const d = f._dgm;
          const cur = d.scenarios.indexOf(d.scn);
          const lvl = d.level;
          const open = new Set(d.expanded);
          const bad = [];
          for (let lv = 0; lv <= d.maxLevel; lv++) {
            await d.stepToLevel(lv);
            for (let i = 0; i < d.scenarios.length; i++) {
              d.selectScenario(i);
              if (d.rawSteps.length >= 2 && d.steps.length < 2) bad.push(`${d.scn.id}@${lv}`);
            }
          }
          await d.stepToLevel(lvl);
          d.expanded = open;
          await d.relayout({});
          d.selectScenario(cur);
          return bad;
        });
        check(!short.length, `in lock mode every use case keeps at least two steps at every level${short.length ? ` (one step: ${short.join(', ')})` : ''}`);

        await ctl('lock');
        await page.waitForTimeout(600);
        if (grp) {
          const back = await page.$eval(sel, (f, i) => {
            f._dgm.selectScenario(i);
            return f._dgm.steps.length === f._dgm.rawSteps.length;
          }, grp.i);
          check(back, 'unlocked, every step plays on its own again');
          await page.$eval(sel, (f) => f._dgm.selectScenario(0));
        }
      }
      // Use cases: the picker switches scenario, and Next animates a packet along the step.
      if (info.tour) {
        const scn = await page.$$(`${sel} .dgm-scn`);
        if (scn.length > 1) {
          const t0 = await page.$eval(sel, (f) => f._dgm.scn.title);
          await scn[1].click();
          await page.waitForTimeout(1200);
          check((await page.$eval(sel, (f) => f._dgm.scn.title)) !== t0, `use-case picker switches scenario (${scn.length} use cases)`);
        }
        await ctl('next');
        const stepped = await page
          .waitForFunction((s) => document.querySelector(`${s} .dgm-packet`), sel, { timeout: 8000, polling: 50 })
          .then(() => true, () => false);
        check(stepped, 'Next animates the step (a packet travels its arrow)');
        await fig.screenshot({ path: path.join(args.out, 'step-next.png') });
        // Focus: only the step's own arrows, pills and labels stay clear; the rest fade to a trace.
        if (!(await page.$eval(sel, (f) => (JSON.parse(f.querySelector('.dgm-data').textContent).focus === false)))) {
          await page.waitForTimeout(400);
          const fx = await page.$eval(sel, (f) => {
            const op = (el) => parseFloat(getComputedStyle(el).opacity);
            const links = [...f.querySelectorAll('.dgm-link')];
            const now = links.filter((l) => l.classList.contains('is-now'));
            const rest = links.filter((l) => !l.classList.contains('is-now') && !l.classList.contains('is-hot'));
            const pills = [...f.querySelectorAll('.dgm-pill:not(.is-now), .dgm-link-label:not(.is-now)')];
            return {
              on: f.classList.contains('is-focus'),
              now: now.length,
              clear: now.every((l) => op(l) > 0.9),
              faint: rest.filter((l) => op(l) > 0.2).length,
              pills: pills.filter((p) => op(p) > 0.2).length,
              rest: rest.length,
            };
          });
          check(
            fx.on && (fx.now === 0 || fx.clear) && fx.faint === 0 && fx.pills === 0,
            `while a step plays only its path stays clear (${fx.now} arrow(s) clear, ${fx.rest - fx.faint} of ${fx.rest} others faded${fx.pills ? `, ${fx.pills} pill(s) or label(s) not faded` : ''})`,
          );
        }
        check(await page.$eval(`${sel} .dgm-banner`, (b) => b.classList.contains('is-on') && b.textContent.length > 3), 'the action banner shows what the step does');
        check(
          await page.$eval(`${sel} .dgm-banner`, (b) => b.querySelector('.dgm-banner-title').textContent.length > 1 && b.querySelector('.dgm-banner-text').textContent.length > 10),
          'the step card shows the step title and its description',
        );
        // The packet: a frame with a header strip and its protocol; Inspect (and a press on a moving
        // packet) pauses and opens the packet inspector, layer by layer; it follows the steps.
        await ctl('next');
        const shape = await page
          .waitForFunction((s) => {
            const g = document.querySelector(`${s} .dgm-packet`);
            return g && { body: !!g.querySelector('.dgm-packet-body'), hdr: !!g.querySelector('.dgm-packet-hdr'), tag: g.querySelector('.dgm-packet-tag')?.textContent || '', dot: !!g.querySelector('circle') };
          }, sel, { timeout: 8000, polling: 50 })
          .then((h) => h.jsonValue(), () => null);
        check(shape && shape.body && shape.hdr && shape.tag && !shape.dot, `the moving packet is a framed packet with its protocol on it (${shape ? shape.tag : 'none seen'})`);
        // Press the packet where nothing covers it (on a narrow canvas it can travel under the player box).
        // Hit-test and press in the same tick: the packet keeps moving, so a click sent a round trip later
        // can land behind it. The pointer events go to whatever element is at that point, as a real press.
        let pressed = null;
        for (let t = 0; t < 60 && !pressed; t++) {
          pressed = await page.$eval(sel, (f) => {
            for (const g of f.querySelectorAll('.dgm-packet')) {
              const r = g.querySelector('.dgm-packet-body').getBoundingClientRect();
              const x = r.left + r.width / 2;
              const y = r.top + r.height / 2;
              const hit = document.elementFromPoint(x, y);
              if (hit?.closest('.dgm-packet') !== g) continue;
              const o = { bubbles: true, cancelable: true, composed: true, clientX: x, clientY: y, button: 0, pointerId: 1, pointerType: 'mouse', isPrimary: true };
              hit.dispatchEvent(new PointerEvent('pointerdown', o));
              hit.dispatchEvent(new PointerEvent('pointerup', o));
              hit.dispatchEvent(new MouseEvent('click', o));
              return { x, y };
            }
            return null;
          });
          if (!pressed) await page.waitForTimeout(100);
        }
        if (!pressed) note('no moving packet was uncovered long enough to press (it travelled under the player box)');
        if (pressed) {
          await page.waitForTimeout(500);
          const st = await page.$eval(sel, (f) => ({ playing: f._dgm.playing, insp: f._dgm.inspecting && !f.querySelector('.dgm-panel').hidden, layers: f.querySelectorAll('.dgm-pk-layer').length }));
          check(!st.playing && st.insp && st.layers >= 3, `pressing a moving packet pauses and opens the inspector (${st.layers} layers)`);
        }
        // An arriving packet rests on its target (about 2 s at 1x), so it can be pressed.
        const rest = await page.$eval(sel, async (f) => {
          const d = f._dgm;
          d.closePanel?.();
          d.stop();
          d.speed = 1;
          d.showStep(Math.max(0, d.steps.findIndex((x) => x.groups.length)), true);
          const t0 = performance.now();
          let a = null;
          while (performance.now() - t0 < 12000) {
            const n = f.querySelectorAll('.dgm-packet.is-arrived').length;
            if (n && a == null) a = performance.now();
            if (a != null && !n) return Math.round(performance.now() - a);
            await new Promise((r) => setTimeout(r, 40));
          }
          return a == null ? -1 : 12000;
        });
        check(rest >= 1500 && rest < 4000, `an arriving packet rests on its target for ${rest} ms before the next hop`);
        // Drag lock: dragging and the arrow keys keep the view; Play does not move the camera either.
        await page.$eval(sel, (f) => f._dgm.closeBox());
        await page.waitForTimeout(1500);
        await page.$eval(sel, (f) => f.querySelector('[data-act="drag-lock"]').click());
        const cam = () => page.$eval(sel, (f) => JSON.stringify(f._dgm.cam));
        const c0 = await cam();
        const sb = await page.$eval(`${sel} .dgm-stage`, (s) => { const r = s.getBoundingClientRect(); return { x: r.left + r.width * 0.3, y: r.top + r.height * 0.2 }; });
        await page.mouse.move(sb.x, sb.y);
        await page.mouse.down();
        await page.mouse.move(sb.x + 90, sb.y + 60, { steps: 6 });
        await page.mouse.up();
        await page.focus(`${sel} .dgm-stage`);
        await page.keyboard.press('ArrowLeft');
        await page.waitForTimeout(300);
        const c1 = await cam();
        await page.$eval(sel, (f) => { f._dgm.showBox(true); f._dgm.showStep(Math.min(1, f._dgm.steps.length - 1), true); });
        await page.waitForTimeout(2500);
        const c2 = await cam();
        check(c0 === c1 && c1 === c2, 'drag lock: dragging, the arrow keys and Play leave the view where it was');
        await page.$eval(sel, (f) => f._dgm.closeBox());
        await page.waitForTimeout(1200);
        await page.$eval(sel, (f) => f.querySelector('[data-act="drag-lock"]').click());
        await page.$eval(sel, (f) => { f._dgm.showBox(true); f._dgm.showStep(Math.min(1, f._dgm.steps.length - 1), true); });
        await page.waitForTimeout(400);
        await openPlayer();
        await ctl('inspect');
        await page.waitForTimeout(500);
        const insp = await page.$eval(sel, (f) => ({
          on: f._dgm.inspecting && !f.querySelector('.dgm-panel').hidden,
          names: [...f.querySelectorAll('.dgm-pk-layer .dgm-pk-name')].map((x) => x.textContent),
          at: f._dgm.inspectAt && f._dgm.inspectAt.i,
        }));
        check(insp.on && insp.names.includes('Network') && insp.names.includes('Application'), `Inspect opens the packet inspector on the current step (${insp.names.join(', ')})`);
        await fig.screenshot({ path: path.join(args.out, 'inspector.png') });
        // The first hop in the diagram with recorded content (a step's `packets`, an arrow's packet / reply).
        const withPk = await page.$eval(sel, (f) => {
          const d = f._dgm;
          for (let i = 0; i < d.scenarios.length; i++) {
            const scn = d.scenarios[i];
            const mode = (scn.modes || [{ id: 'default' }])[0].id;
            const steps = scn.steps.filter((x) => !x.when || x.when === mode);
            for (let k = 0; k < steps.length; k++) {
              const refs = [...(steps[k].edges || []), ...(steps[k].path || [])].map(String);
              for (let j = 0; j < refs.length; j++) {
                const rev = refs[j].startsWith('~');
                const e = d.edgeById.get(rev ? refs[j].slice(1) : refs[j]);
                if ((steps[k].packets && steps[k].packets[refs[j]]) || (e && (rev ? e.reply : e.packet))) return { i, k, j };
              }
            }
          }
          return null;
        });
        if (withPk) {
          await page.$eval(sel, (f, w) => {
            f._dgm.selectScenario(w.i);
            f._dgm.showBox(true);
          }, withPk);
          await goStep(withPk.k);
          await page.waitForTimeout(300);
          await page.$eval(sel, (f, w) => {
            f._dgm.stop();
            f._dgm.inspect(w.k, w.j, true);
          }, withPk);
          await page.waitForTimeout(400);
          const c = await page.$eval(sel, (f) => ({
            raw: (f.querySelector('.dgm-pk-raw code, .dgm-pk-payload code') || {}).textContent || '',
            src: !!f.querySelector('.dgm-pk-src'),
          }));
          check(c.raw.length > 5 && c.src, `a hop with a recorded packet shows its content and where it comes from (${c.raw.split('\n')[0].slice(0, 50)})`);
          const box = await page.$eval(sel, (f, k) => f.querySelector('.dgm-banner-n').textContent === `${k + 1}/${f._dgm.steps.length}`, withPk.k);
          check(box, 'the player box shows the step being inspected');
          await fig.screenshot({ path: path.join(args.out, 'inspector-content.png') });
          // The inspector follows the steps while it is open.
          if (withPk.k + 1 < (await stepCount())) {
            await ctl('next');
            await page.waitForTimeout(800);
            check((await page.$eval(sel, (f) => f._dgm.inspectAt && f._dgm.inspectAt.i)) === withPk.k + 1, 'the inspector follows the next step');
          }
        } else note('no hop has a recorded packet (`packets` on a step, or `packet` / `reply` on an arrow)');
        await page.$eval(sel, (f) => f._dgm.closePanel());
        await page.$eval(sel, (f) => f._dgm.stop());
        await pick();
        await openPlayer();
        // Details: the box swaps the card's short text for the step's `detail` (3 to 10 lines).
        const box = await page.$(`${sel} .dgm-toggle-details:not([hidden]) input`);
        if (box) {
          // The first use case (and step, in its first mode) that has a `detail`.
          const found = await page.$eval(sel, (f) => {
            const d = JSON.parse(f.querySelector('.dgm-data').textContent);
            const scns = d.scenarios || [d.tour];
            for (let i = 0; i < scns.length; i++) {
              const mode = (scns[i].modes || [{ id: 'default' }])[0].id;
              const k = scns[i].steps.filter((x) => !x.when || x.when === mode).findIndex((x) => x.detail);
              if (k >= 0) return { i, k };
            }
            return null;
          });
          const pickers = await page.$$(`${sel} .dgm-scn`);
          if (found && pickers[found.i]) {
            await pickers[found.i].click();
            await page.waitForTimeout(1200);
          }
          const withDetail = found ? found.k : -1;
          if (withDetail >= 0) {
            const wasOn = await box.isChecked();
            const width = () => page.$eval(`${sel} .dgm-banner`, (b) => b.getBoundingClientRect().width);
            await goStep(withDetail);
            await page.waitForTimeout(2500);
            const w0 = await width();
            if (!wasOn) {
              await openPlayer();
              await box.click();
            }
            await page.waitForTimeout(400);
            const card = await page.$eval(`${sel} .dgm-banner`, (b) => {
              const st = b.closest('.dgm-stage').getBoundingClientRect();
              const r = b.getBoundingClientRect();
              return { on: b.classList.contains('is-detailed'), len: b.querySelector('.dgm-banner-text').textContent.length, inside: r.bottom <= st.bottom && r.height < st.height * 0.6, h: r.height, scn: b.querySelector('.dgm-banner-scn').textContent };
            });
            check(card.on && card.len > 60, `Details shows the step's longer description (${card.len} chars)`);
            check(card.inside && (await width()) >= w0, `with Details on, the same card on the canvas grows a little (${Math.round(card.h)}px high)`);
            await fig.screenshot({ path: path.join(args.out, 'step-details.png') });
            await openPlayer();
            await box.click();
            await page.waitForTimeout(300);
            const off = await page.$eval(`${sel} .dgm-banner`, (b) => ({ long: b.classList.contains('is-detailed'), inside: !!b.closest('.dgm-stage') }));
            check(!off.long && off.inside, 'unticking Details goes back to the short text, on the canvas');
            if (wasOn) {
              await openPlayer();
              await box.click();
            }
          } else note('Details box shown, but no use case has a step with `detail` in its first mode');
          // Every step of every use case (each mode): Details must change the card (its `detail`, or its hops).
          const same = await page.$eval(sel, (f) => {
            const d = f._dgm;
            const keep = { scn: d.scn, mode: d.mode, steps: d.steps, details: d.details };
            const out = [];
            for (const sc of d.data.scenarios || [d.data.tour]) {
              for (const m of sc.modes || [{ id: 'default' }]) {
                const steps = sc.steps.filter((x) => !x.when || x.when === m.id);
                steps.forEach((x, i) => {
                  const g = { ...x, groups: [] };
                  for (const ref of [...(x.edges || []), ...(x.path || [])]) {
                    const r = String(ref); const rev = r.startsWith('~'); const id = rev ? r.slice(1) : r; const e = d.edgeById.get(id);
                    if (e) g.groups.push([{ id, rev, e, from: rev ? e.to : e.from, to: rev ? e.from : e.to }]);
                  }
                  const long = d.detailOf(g);
                  if (!long || long.trim() === String(x.text || '').trim()) out.push(`${sc.id || sc.title} #${i + 1}`);
                });
              }
            }
            Object.assign(d, keep);
            return out;
          });
          check(same.length === 0, same.length ? `Details changes nothing on ${same.join(', ')}` : 'Details changes the card on every step');
        } else note('no step has `detail`, so there is no Details box');
        // The last step of the first use case: its outcome is celebrated.
        await pick();
        await page.waitForTimeout(600);
        await goStep((await stepCount()) - 1);
        const won = await page
          .waitForFunction((s) => document.querySelector(`${s} .dgm-burst`) && /is-(success|done|fail)/.test(document.querySelector(`${s} .dgm-banner`).className), sel, { timeout: 70000, polling: 100 }) // each hop rests 2 s on its target
          .then(() => true, () => false);
        check(won, 'the last step shows its outcome (banner + celebration)');
        await page.waitForTimeout(250);
        await fig.screenshot({ path: path.join(args.out, 'outcome.png') });
        // The box goes 5 s after the last step.
        await page.waitForTimeout(6500);
        check(await page.$eval(`${sel} .dgm-banner`, (b) => !b.classList.contains('is-on')), 'the player box goes about 5 s after the last step');
        await page.waitForTimeout(2500);
        await ctl('prev');
        await page.waitForTimeout(300);
        await pick();
        await page.waitForTimeout(800);
        await ctl('play');
        const moved = await page
          // a first step with no packet stays up to 25 s while Details is on (reading time), so wait past that
          .waitForFunction((s) => document.querySelector(`${s} .dgm-packet`), sel, { timeout: 40000, polling: 100 })
          .then(() => true, () => false);
        check(moved, 'tour plays (a pointer travels an arrow)');
        // Play runs only the selected use case: after its last step it stops on the same use case.
        if (!(await page.$eval(sel, (f) => f._dgm.data.loop === true))) {
          const before = await page.$eval(sel, (f) => f._dgm.scn.id || f._dgm.scn.title);
          await page.$eval(sel, (f) => { const d = f._dgm; d.stop(); d.k = Math.max(-1, d.steps.length - 2); d.play(); });
          const ended = await page
            .waitForFunction((s) => !document.querySelector(s)._dgm.playing, sel, { timeout: 60000, polling: 250 })
            .then(() => true, () => false);
          const after = await page.$eval(sel, (f) => f._dgm.scn.id || f._dgm.scn.title);
          check(ended && after === before, `Play stops after the selected use case's last step (stayed on "${after}")`);
        }
        await pick();
        await ctl('play');
        await page.waitForTimeout(4000);
        check(await page.$eval(sel, (f) => f._dgm.playing && f.querySelector('.dgm-banner').classList.contains('is-on')), 'the player box stays open while the use case plays');
        await fig.screenshot({ path: path.join(args.out, 'tour.png') });
        await ctl('play');
        // Collapsing the use-case sidebar and the player gives their room to the canvas; both come back.
        const stageW = () => page.$eval(`${sel} .dgm-stage`, (x) => x.clientWidth);
        const hasNav = await page.$(`${sel} [data-act="side-collapse"]`).then((x) => x && x.isVisible());
        if (hasNav) {
          const w0 = await stageW();
          await page.click(`${sel} [data-act="side-collapse"]`);
          await page.waitForTimeout(200);
          const w1 = await stageW();
          const scnHidden = await page.$$eval(`${sel} .dgm-scn`, (xs) => xs.every((x) => !x.offsetParent));
          check(w1 > w0 + 50 && scnHidden, `folding the sidebar widens the canvas (${w0} → ${w1}px)`);
        }
        const foot = await page.$$eval(`${sel} .dgm-side-foot .dgm-btn`, (xs) => xs.filter((x) => x.offsetParent).length);
        check(foot >= 4, `the folded sidebar keeps the zoom, Fit and fullscreen buttons (${foot})`);
        await fig.screenshot({ path: path.join(args.out, 'collapsed.png') });
        if (hasNav) await page.click(`${sel} [data-act="side-collapse"]`);
      }
    }
    if (v.interact) {
      // Fullscreen: the canvas takes the window's height, not a fixed one, and unfolds the sidebar; Esc
      // leaves and folds it again.
      if (sideNav && !(await folded())) await page.click(`${sel} [data-act="side-collapse"]`);
      await page.click(`${sel} [data-act="full"]`);
      await page.waitForTimeout(900);
      if (sideNav) check(!(await folded()), 'fullscreen unfolds the sidebar');
      const seen = await page.$eval(sel, (f) => {
        const st = f.querySelector('.dgm-stage').getBoundingClientRect();
        const ns = [...f.querySelectorAll('.dgm-node')].filter((n) => n.getBoundingClientRect().width > 0);
        const inside = ns.filter((n) => { const r = n.getBoundingClientRect(); return r.right > st.left && r.left < st.right && r.bottom > st.top && r.top < st.bottom; });
        return { k: f._dgm.cam.k, n: ns.length, inside: inside.length };
      });
      check(seen.k > 0 && seen.inside >= Math.min(2, seen.n), `fullscreen shows the diagram (${seen.inside} of ${seen.n} components in view, zoom ${seen.k.toFixed(2)})`);
      const vh = page.viewportSize().height;
      const sh = await page.$eval(`${sel} .dgm-stage`, (x) => x.getBoundingClientRect().height);
      check(sh > vh * 0.6, `fullscreen gives the canvas the window's height (${Math.round(sh)} of ${vh}px)`);
      await fig.screenshot({ path: path.join(args.out, 'fullscreen.png') });
      await page.keyboard.press('Escape');
      await page.waitForTimeout(600);
      if (await page.$eval(sel, (x) => x.classList.contains('is-full'))) await page.click(`${sel} [data-act="full"]`);
      await page.waitForTimeout(300);
      check(!(await page.$eval(sel, (x) => x.classList.contains('is-full'))), 'fullscreen closes again');
      if (sideNav) check(await folded(), 'leaving fullscreen folds the sidebar again');
    }
    check(errors.length === 0, `no script errors${errors.length ? ': ' + errors.slice(0, 3).join(' | ') : ''}`);
    console.log(`[${v.name}]\n  ` + checks.join('\n  '));
    await page.close();
  }
  await browser.close();
  console.log(`${failed ? 'FAILED' : 'OK'}: screenshots in ${args.out}`);
  process.exit(failed ? 1 : 0);
})();
