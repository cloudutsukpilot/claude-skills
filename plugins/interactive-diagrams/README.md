# interactive-diagrams

Explorable architecture diagrams as **one self-contained HTML page**, written as data (YAML),
validated, built and checked in a real browser. Three skills, each a tier that builds on the last:

| Level | Skill | Adds |
|---|---|---|
| 1 | [diagram-level-1](skills/diagram-level-1/SKILL.md) | Components nested in levels (level 0 = context; click to expand), a sidebar of collapsible menus (Levels, Views, Use cases) with zoom, Fit and fullscreen at its foot (folded on load, unfolded in fullscreen), pan and zoom (with a zoom lock), automatic ELK layout that stays put (opening a component grows it in place and only nudges its neighbours), icons or logos, a facts panel per component (status, summary, how, where, when, links, API), arrows with why, protocol:port pills, colours per kind and moving dots for streams |
| 2 | [diagram-level-2](skills/diagram-level-2/SKILL.md) | Certificates on every arrow (issuer, validity, storage, trust) or why there is none; the full exchange on the wire as a looping sequence diagram (TCP → TLS 1.3 / mTLS → HTTP, gRPC, OIDC, Kafka, MQTT, SSH, WireGuard …); views for cross-cutting arrows |
| 3 | [diagram-level-3](skills/diagram-level-3/SKILL.md) | Guided use cases: a packet (a small frame with its protocol) travels hop by hop and back; press it, or the magnifier, to inspect it layer by layer (network, transport, TLS, application, payload); a click on a use case plays it in a player box across the bottom of the canvas (the step's short text, or with the Details box a longer description, and the controls in a 2 x 4 grid on its right); each packet rests 2 s on its target so it can be pressed; a drag lock keeps the view still, gone 5 s after the last step, success/fail outcomes, alternative modes; lock mode plays them on the reader's layout without opening groups, and consecutive steps inside one closed component become one step with one card;  optional world-map backdrop |

Example: [examples/web-shop](examples/web-shop/) — `diagram.yml` and the built `index.html`.

## Use without Claude

```bash
cp templates/level-1.yml diagrams/my-system/diagram.yml          # edit it
python3 scripts/validate.py diagrams/my-system/diagram.yml --level 1
python3 scripts/build.py diagrams/my-system/diagram.yml          # → diagrams/my-system/index.html
```

To arrange a diagram by hand, start the studio and open the address it prints:

```bash
python3 scripts/studio.py diagrams/my-system/diagram.yml            # http://127.0.0.1:8940/ ; --host tailscale
```

Drag components and groups, resize them by the corner handle and Save: the studio checks the placement,
writes `layout.yml` next to `diagram.yml`, rebuilds `index.html` and stops. Without the studio, open the
built page with `?edit=1`; Save then downloads `layout.yml` to put next to `diagram.yml` before building
again. `build.py` merges it and `validate.py` checks it (format: "Hand
placement" in [reference/data-format.md](reference/data-format.md)).

Requirements: Python 3 with PyYAML. For the browser check (`scripts/preview.cjs`): Node.js and a
Chromium (`scripts/setup.sh` installs `playwright-core` into `~/.cache/interactive-diagrams` and finds
one). The built page loads ELK from jsDelivr and Font Awesome from cdnjs; everything else is inline.

To publish it into a site (a blog post, a repo's docs), put `<!-- diagram: my-system -->` in the post where
it belongs and run:

```bash
python3 scripts/publish.py diagrams/my-system/diagram.yml --site ../my-blog --post _posts/my-post.md
```

It builds the page, copies it to `assets/diagrams/my-system/index.html` in the site and embeds it after the
marker with `<iframe src="/assets/diagrams/my-system/index.html" …>`; commit that in the site's repo. Any
other site: copy `index.html` into its static files and embed it with an iframe.

## Layout

| Path | What |
|---|---|
| `skills/diagram-level-{1,2,3}/SKILL.md` | The three skills (same nine sections each: steps 7 adjust and 8 publish are in `reference/workflow.md`) |
| `reference/workflow.md` | Standard diagram layout, commands, checks: shared by every level |
| `reference/structure.md`, `connections.md`, `stories.md` | The rules each level adds |
| `reference/data-format.md` | Every key, with the level that introduces it |
| `reference/protocols-ports.md` | Default ports and communication kinds |
| `templates/level-{1,2,3}.yml` | Starters that validate cleanly at their level |
| `engine/diagram.js` | The engine: model, levels, stable layout (ELK base layouts, local push, orthogonal arrow router), SVG, pan/zoom, panels, cards, use cases, geo |
| `engine/src/diagram.scss` → `engine/diagram.css` | Styles (light and dark), every class prefixed `dgm-` |
| `engine/template.html` | The page shell build.py fills |
| `engine/world.json` | Land outlines for the geo backdrop |
| `scripts/validate.py`, `build.py`, `preview.cjs`, `setup.sh` | Validate, build, browser check, check setup |
| `scripts/studio.py` | The diagram studio: serves one diagram in edit mode; Save validates, writes `layout.yml`, rebuilds |
| `scripts/publish.py` | Builds a diagram, copies the page into a site (`assets/diagrams/<name>/`) and embeds it in a post with an iframe |
| `scripts/edit-check.cjs` | Browser check of edit mode on the example (`?edit=1`), against a stub or a running studio (`--studio 1`) |

## Changing the engine

Edit `engine/diagram.js` and `engine/src/diagram.scss` together, then rebuild the CSS:

```bash
sass --no-source-map --style=expanded engine/src/diagram.scss engine/diagram.css
```

`validate.py` reads ICONS, PALETTE, KINDS, PROTO_KIND, CARDS, FACTS, STATUS, CERT_KEYS and CERT_TYPES
from `diagram.js`, so a new icon or protocol needs no validator change. Keep every class and id
prefixed `dgm-`. Rebuild and re-run `preview.cjs` on the example before a PR, and bump the version
([docs/adding-a-skill.md](../../docs/adding-a-skill.md)).

The engine colours itself from three host variables, `--dgm-host-bg`, `--dgm-host-text` and
`--dgm-host-heading` (set in `template.html` for light and dark).
