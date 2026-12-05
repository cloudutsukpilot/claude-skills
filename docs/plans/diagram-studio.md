# Plan: diagram studio (arrange a generated diagram by hand)

**Status (2026-12-06):** In progress. Steps 0 to 4 are merged: the template fix (#59, 1.15.2), hand
placement (#60, 1.16.0), edit mode (#61, 1.17.0), the studio server (#62, 1.18.0) and the skill steps with
`publish.py` (#65, 1.19.0). Step 5 (release and the first real diagram, Terraform Drift) is in progress.

## Goal

The diagram-level-1/2/3 skills build the first version of a diagram (ELK places everything). The owner then
opens it in an editor, moves components and groups and changes their size, and saves. Claude merges the
saved arrangement, rebuilds the page, checks it in a browser and adds it to the blog post or repo that
needs it.

## Decisions (2026-12-03)

| Question | Decision |
|---|---|
| Editor | An edit mode (`?edit=1`) in the existing engine, not a separate app. What is arranged is exactly what is published; levels, groups, pills, views and use cases keep working |
| Where it runs | `scripts/studio.py`, a Python stdlib server Claude starts on the Spark when a diagram is ready and stops after Save; opened over Tailscale or the LAN. No deploy, no auth |
| What can be changed | Placement and size only. Labels, arrows, facts and use cases still change through Claude editing `diagram.yml` |
| Levels | One arrangement per container: a group's children are placed once and keep that place at every level; opening a group still nudges its neighbours (stable layout) |
| Blog output | The built `index.html` under `assets/diagrams/<name>/` in the blog, embedded with an iframe. The blog's own engine (`_data/diagrams`, `cloudutsuk-diagram`) is not changed |

## Design

```
skill (level 1/2/3) → diagram.yml → build.py → index.html (ELK first layout)
studio.py serves index.html?edit=1 → drag / resize → Save → layout.yml (sidecar)
publish: merge layout.yml → validate → build → preview.cjs → copy to the target repo → PR
```

- **`layout.yml`** sits next to `diagram.yml` and holds only geometry, so Claude can rewrite the content
  without losing the arrangement:
  ```yaml
  containers:            # __root = the top level; else a group id
    __root: {web: {x: -320, y: 0}, api: {x: 0, y: 40}}
    k8s:    {api-pod: {x: -90, y: 0}}
  sizes:                 # optional, per component
    api: {scale: 1.3}
    k8s: {w: 640, h: 420}   # minimum frame size of an open group
  ```
  Positions are centers relative to the container's center, the unit `baseLayouts()` already keeps.
- **Engine:** `baseLayouts()` uses pinned positions where `layout.yml` has them and ELK for the rest (a
  component added later is still placed); `leafSize()` and the group frame honour `sizes`. Edit mode adds
  drag (component or whole group frame), a resize handle, snap to grid, undo/redo, "reset this container
  to auto" and Save (POST to the studio). Reader mode is unchanged.
- **`build.py`** merges `layout.yml` when present; **`validate.py`** warns about ids in it that no longer
  exist and about overlapping pinned siblings.
- **`preview.cjs`** keeps its shape and overlap checks on the arranged result.

## Progress

| Step | Status | PRs | Left |
|---|---|---|---|
| 0. Template check fix, needed by the pre-PR checks (1.15.2) | Done (2026-12-06) | #59 | |
| 1. `layout.yml` format, engine reads it, `build.py` merge, `validate.py` checks, docs (1.16.0) | Done (2026-12-06) | #60 | |
| 2. Edit mode in `diagram.js` (drag, resize, snap, undo, reset, Save) (1.17.0) | Done (2026-12-06) | #61 | |
| 3. `scripts/studio.py` (serve, `POST /__studio/layout`, validate, write `layout.yml`, rebuild, stop) (1.18.0) | Done (2026-12-06) | #62 | Checked: `edit-check.cjs --studio 1` against a live studio, a rejected Save (422, nothing written), the Origin check (403), stop after Save (exit 0), `--host tailscale`, `preview.cjs` on the rebuilt page |
| 4. Skills: an "Adjust" step in level 1/2/3 and a publish step (blog: `assets/diagrams/<name>/` + iframe in the post) (1.19.0) | Done (2026-12-06) | #65 | |
| 5. Release (version bump, tag), install on the Spark, first real diagram arranged and published | In progress (2026-12-06) | this PR (1.19.1, a logo fix the first diagram found) | Tag `interactive-diagrams-v1.19.1`; the owner arranges the Terraform Drift diagram in the studio; publish it into "Terraform Drift: How it works" (blog PR) |

Waiting on you: arranging the Terraform Drift diagram in the studio and pressing Save; then merging this PR and the blog PR.
