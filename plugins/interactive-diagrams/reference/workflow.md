# Workflow shared by every level

Every diagram skill runs the same nine steps; only steps 2 and 3 differ by level. Steps 7 (adjust) and 8
(publish) run when the owner wants them.

`PLUGIN` is the plugin folder: two levels above the skill's base directory (it holds `engine/`,
`scripts/`, `reference/`, `templates/` and `examples/`).

## Standard layout of a diagram

```
diagrams/<name>/
├── diagram.yml     # the source: the only file you edit
├── index.html      # built by build.py: one self-contained page (commit it, or rebuild in CI)
└── logos/          # optional: local logo files referenced as `icon: logos/<file>.svg`
```

`<name>` is lowercase with dashes (`payments-platform`); it becomes the DOM id `dgm-<name>` and the
preview's `--id`. Put `diagrams/` at the root of the user's current project unless they name another
place. Never put preview screenshots in the project.

## 1. Intake

Get the facts before drawing. Read what the user points at (docs, a README, IaC, Kubernetes
manifests, docker-compose, Helm values, code). Then list what is still missing and **ask the user in
one message**, grouped: components and where they run, protocols and ports, hostnames/URLs, (level 2)
who terminates TLS and which CA issues each certificate, (level 3) which activities to show as use
cases. Don't guess a fact you can't find; mark it `planned`, leave the optional key out, or ask.

## 2. Model, 3. Write

Start from `PLUGIN/templates/level-<N>.yml` (copy it to `diagrams/<name>/diagram.yml`) and follow the
level's rules: [structure.md](structure.md) (1), + [connections.md](connections.md) (2),
+ [stories.md](stories.md) (3). Every key: [data-format.md](data-format.md). A complete example:
`PLUGIN/examples/web-shop/diagram.yml`.

## 4. Validate

```bash
python3 "$PLUGIN/scripts/validate.py" diagrams/<name>/diagram.yml --level <N>
```

Fix every error and every warning (or tell the user why a warning stays). Needs Python 3 and PyYAML
(`pip install pyyaml` if the import fails).

## 5. Build

```bash
python3 "$PLUGIN/scripts/build.py" diagrams/<name>/diagram.yml      # → diagrams/<name>/index.html
```

It validates first and refuses to build on errors. The page works offline except for ELK (layout,
from jsDelivr) and Font Awesome (sidebar and player icons, from cdnjs).

If `diagrams/<name>/layout.yml` exists (the owner's hand placement), the build uses its positions and
sizes; see "Hand placement" in [data-format.md](data-format.md). Never delete or rewrite it when the
content changes: a new component is placed beside the arranged ones and `validate.py` names it.
The owner arranges it in step 7.

## 6. Check in a real browser

```bash
eval "$(bash "$PLUGIN/scripts/setup.sh")"        # once per machine: playwright-core + a Chromium
OUT="${TMPDIR:-/tmp}/diagram-preview/<name>"
CHROME=$CHROME node "$PLUGIN/scripts/preview.cjs" --url "file://$PWD/diagrams/<name>/index.html" --id <name> --out "$OUT"
```

`setup.sh` prints `SETUP FAILED: …` with the fix when npm or a Chromium is missing (for example
`cd ~/.cache/interactive-diagrams && npx playwright-core install chromium`). The preview checks, in
light, dark and phone views: layout at every level with no overlapping components, expand on click
(with the stable layout: the opened component stays put on screen, the others stay on their side of it,
and closing it puts every component back),
every level's shape (width ÷ height between 0.5 and 2.0, so the diagram is a rectangle, not a strip),
the hover card, the component panel, the arrow panel (exchange first, certificates below), view tabs,
the sidebar (Levels, Views and Use cases menus that fold, the zoom buttons at its foot, folding the
whole sidebar, which opens folded and unfolds in fullscreen), zoom, the zoom lock and the drag lock, the start level, the player box (opened by a use case, closed by its button, gone after the end) and the use cases,
fullscreen (the diagram in view) and no script errors. It exits 1 on any failure.

Every level's line also gives its **shape** (`width ÷ height`); from level 1 down it must stay between
0.5 and 2.0, or the preview fails. Fix a wide diagram as in "Shape" in [structure.md](structure.md):
stack the big sibling groups (`direction: down`), wrap the top row (`wrap: true`), grid a fan-out
(`arrange: flow`, `cols: 2`).

Read at least `light-desktop-level1.png`, the deepest level, `panel.png` and `card.png`; at level 2
also `edge-panel.png` and the `view-*.png` files; at level 3 also `player-open.png`, `step-next.png`, `step-details.png`, `step-locked.png` and `outcome.png`. `sidebar.png` and `collapsed.png` show the sidebar open and folded.
Fix what looks wrong (overlaps, a level with too many components, unreadable labels), rebuild and
check again.

## 7. Adjust (when the owner wants to arrange it)

After the first good preview, offer the owner the studio: they move components and groups and change
their size in the browser, and you keep doing the content. Placement and size are all it changes;
labels, arrows, facts and use cases still change through `diagram.yml`.

```bash
python3 "$PLUGIN/scripts/studio.py" diagrams/<name>/diagram.yml --host tailscale   # or 127.0.0.1 (default)
```

- Run it **in the background** and give the owner the address it prints (`http://<host>:8940/`, which
  opens the page in edit mode). `--host tailscale` binds the machine's Tailscale address so they can open
  it from another machine; if that fails (no Tailscale), use the default `127.0.0.1` on the machine they
  sit at. Port in use: `--port <another>` (or `--port 0` for any free one).
- Tell them how: drag to move (a group by its header), the corner handle to resize, arrow keys to nudge,
  double-click to open a group, Auto to give a container back to the automatic layout, Save (or Ctrl+S).
- **Wait for it to exit.** It stops after the first good Save, with `layout.yml` written next to
  `diagram.yml` and `index.html` rebuilt (exit 0). A Save the validator rejects changes nothing: the page
  shows why and the studio keeps running. Exit 2 means the page could not be built at start.
- Then run step 6 again on the arranged page and read the screenshots: the shape and overlap checks
  apply to the hand placement too.

Never delete or rewrite `layout.yml` when the content changes: a component added later is placed beside
the arranged ones and `validate.py` names it, so offer the studio again. Without the studio, `?edit=1` on
the built page downloads `layout.yml` instead ("Edit mode" in [data-format.md](data-format.md)).

## 8. Publish (when the diagram goes into a site)

When the diagram is for a blog post or a repo's docs, publish the built page into that site's repo:

```bash
python3 "$PLUGIN/scripts/publish.py" diagrams/<name>/diagram.yml --site <site repo> --post <post file>
```

It builds the page (with `layout.yml`), copies it to `<site>/assets/diagrams/<name>/index.html`
(`--dest` for another folder; logos are inlined, so the one file is all the site needs) and embeds it in
the post with an iframe:

```html
<iframe src="/assets/diagrams/<name>/index.html" title="<name> diagram" style="width:100%;height:860px;border:0" loading="lazy" allowfullscreen></iframe>
```

- Where it goes: put a line `<!-- diagram: <name> -->` in the post where the diagram belongs, and the
  iframe goes right after it; `--append` puts it at the end instead. With neither, it exits 1 and changes
  nothing. A post that already embeds the page is left as it is (the copy updated the page), so publish
  again after every change. `--height` sets the iframe's height (default 860).
- Keep the sources (`diagram.yml`, `layout.yml`) out of the site's published files. In a Jekyll site
  make the diagram under a folder starting with `_` (`_diagrams/<name>/`), which Jekyll does not publish.
  A page without front matter is copied as it is.
- Run the site's own checks (its build and link checker) and open the page through the site's local
  server, not only `file://`.
- Publishing is the owner's request to commit: commit on a branch in the site's repo and open a pull
  request, following the repo's rules. Never push to its main branch.

## 9. Report

Tell the user: the file paths, what each level shows, the views and use cases, what you could not
verify (facts marked planned or left out), the preview result and the screenshots you read, and, when
you ran steps 7 and 8, the saved `layout.yml`, the published page and the pull request. Commit only when
the user asks (publishing counts).
