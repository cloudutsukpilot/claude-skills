---
name: diagram-level-1
description: >-
  Create an interactive, explorable architecture diagram of any system as one self-contained HTML page:
  components nest in levels of detail (level 0 is the system in its context, each level opens one more
  layer, click a component to expand or collapse it), the canvas pans and zooms like a map, layout is
  automatic (ELK), components are icons or real logos, every component's side panel shows its status,
  a lead sentence, how it works, where, when, links and its API, and arrows carry protocol:port pills,
  colours per kind of communication and moving dots for streams. The diagram is data
  (diagrams/<name>/diagram.yml), validated, built into diagrams/<name>/index.html and checked in a
  real browser. This is the default level. Use it when the user asks for an "architecture diagram",
  "interactive diagram", "explorable diagram", "zoomable diagram", "C4-style diagram", "diagram with
  levels", "drill-down" or "system map", or says "level 1". For certificates, TLS details and view
  tabs use diagram-level-2; for animated use cases or a guided walkthrough use diagram-level-3.
---

# Interactive diagram: Level 1 (structure)

| Level | Skill | Adds |
|---|---|---|
| **1** | **diagram-level-1** | Components in levels, facts panels, arrows with why, protocol and port |
| 2 | diagram-level-2 | Certificates on every arrow, the exchange on the wire, view tabs |
| 3 | diagram-level-3 | Use cases: packets travel the arrows step by step, with outcomes |

A level-1 diagram can be raised to level 2 or 3 later without changing what it already has.

## 0. Paths

`PLUGIN` = two folders above this skill's base directory (it holds `engine/`, `scripts/`,
`reference/`, `templates/`, `examples/`). Read `PLUGIN/reference/workflow.md` once: it has the
standard layout, commands and checks every level shares.

## 1. Intake

Topic, scope and the source of truth (docs, code, IaC, manifests the user points at). Ask for what is
missing in one message: the main components and where they run, how they connect (protocol, port),
hostnames and consoles, the region and network (VNet/VPC, subnets), which data is sensitive (PHI,
PII, card data) and where it rests, replicas and failover, and who owns the diagram. Never invent a
fact.

## 2. Model

Follow `PLUGIN/reference/structure.md`: a C4-style tree (level 0 = 3 to 9 components), `status` and
`facts` on every component, arrows between the deepest components with `why`, `proto` and `port`.
Default ports: `PLUGIN/reference/protocols-ports.md`.

**Hosting:** group every component by where it is hosted ("Group by where it is hosted" in
`PLUGIN/reference/structure.md`): cloud provider → its services and clusters → cluster control plane
and one group per namespace → pod; one group per SaaS vendor; on-prem in its own group; only people at
the top level on their own.

**Boundaries and data:** name the region and, where the facts give it, the network (VNet/VPC,
subnet, `boundary: network`); put `trust:` on each zone and `via:` on every arrow that crosses one;
mark stores and arrows with the `data:` classes they hold or carry; add `ha:` where replicas, zones
or failover are known ("Boundaries, data and availability" in `PLUGIN/reference/structure.md`).
**Legend, metadata, glossary:** add `meta:` (scope, as_of, owner, sources) and a `glossary:` for
every acronym `validate.py` lists.

**Shape:** plan a rectangle, not a strip ("Shape" in `PLUGIN/reference/structure.md`): place groups
by their open size, stack big sibling groups with `direction: down`, wrap a top row of more than about
four with `wrap: true`, and grid a fan-out with `arrange: flow`, `cols: 2`.

## 3. Write

Copy `PLUGIN/templates/level-1.yml` to `diagrams/<name>/diagram.yml` and replace every `<…>`. Keys:
`PLUGIN/reference/data-format.md`.

## 4. Validate

`python3 "$PLUGIN/scripts/validate.py" diagrams/<name>/diagram.yml --level 1`; fix every error and
warning.

## 5. Build

`python3 "$PLUGIN/scripts/build.py" diagrams/<name>/diagram.yml` → `diagrams/<name>/index.html`.

## 6. Check in a real browser

Run `setup.sh` and `preview.cjs` as in `workflow.md` step 6. Read `light-desktop-level1.png`, the
deepest level's screenshot, `panel.png` and `card.png`; fix overlaps or crowded levels and rebuild.
The preview also prints each level's shape: from level 1 down, width ÷ height must stay between 0.5 and
2.0 (it fails otherwise); fix the layout keys above, rebuild and check again.

## 7. Adjust (offer it)

Ask the owner whether they want to arrange the diagram by hand. If so, run
`python3 "$PLUGIN/scripts/studio.py" diagrams/<name>/diagram.yml --host tailscale` **in the background**,
give them the address it prints and how to use it (drag, corner handle to resize, double-click a group,
Save), and wait for it to exit: it stops after the first good Save with `layout.yml` written and
`index.html` rebuilt. Then run step 6 again. Details: `workflow.md` step 7. Never delete `layout.yml`.

## 8. Publish (when it goes into a site)

For a blog post or a repo's docs: put `<!-- diagram: <name> -->` in the post where the diagram belongs,
then `python3 "$PLUGIN/scripts/publish.py" diagrams/<name>/diagram.yml --site <site repo> --post <post>`
(copies the page to `assets/diagrams/<name>/` and embeds it with an iframe). Run the site's own checks,
then commit on a branch and open a pull request in the site's repo. Details: `workflow.md` step 8.

## 9. Report

Paths, what each level shows, facts you could not verify, the preview result, and the saved `layout.yml`, the published page and the pull request when you ran
steps 7 and 8. Commit only when asked (publishing counts).
