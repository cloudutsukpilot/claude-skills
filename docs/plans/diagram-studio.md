# Plan: diagram studio (arrange a generated diagram by hand)

**Status (2026-12-04):** In progress. Steps 1 (hand placement, 1.16.0), 2 (edit mode, 1.17.0) and 3 (the
studio server, 1.18.0) are built and checked on stacked branches on top of the template fix (#59, 1.15.2); their
PRs open in order. Step 4 (skill wiring) is next.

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
| 0. Template check fix, needed by the pre-PR checks (1.15.2) | In progress (2026-12-04) | #59 | Merge |
| 1. `layout.yml` format, engine reads it, `build.py` merge, `validate.py` checks, docs (1.16.0) | In progress (2026-12-04) | branch `diagram-studio-layout` | Rebased on 1.15.2 and checked again (2026-12-04). Open the PR after #59 |
| 2. Edit mode in `diagram.js` (drag, resize, snap, undo, reset, Save) (1.17.0) | In progress (2026-12-04) | branch `diagram-studio-edit` | Rebased and checked again: `edit-check.cjs` (18 checks), `preview.cjs`. Open the PR after step 1's |
| 3. `scripts/studio.py` (serve, `POST /__studio/layout`, validate, write `layout.yml`, rebuild, stop) (1.18.0) | In progress (2026-12-04) | branch `diagram-studio-server` | Built and checked: `edit-check.cjs --studio 1` against a live studio (saved file equals the posted one), a rejected Save (422, nothing written), the Origin check (403), stop after Save (exit 0), `--host tailscale`, `preview.cjs` on the rebuilt page. Open the PR after step 2's |
| 4. Skills: an "Adjust" step in level 1/2/3 and a publish step (blog: `assets/diagrams/<name>/` + iframe in the post) | Next | — | |
| 5. Release (version bump, tag), install on the Spark, first real diagram arranged and published | Planned | — | |

Waiting on you: merging #59, then the PRs for steps 1, 2 and 3 in that order (each is stacked on the one before).
