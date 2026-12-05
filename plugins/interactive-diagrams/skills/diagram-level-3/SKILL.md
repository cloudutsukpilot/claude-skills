---
name: diagram-level-3
description: >-
  Create an interactive architecture diagram with everything diagram-level-2 does (nested levels, pan
  and zoom, facts panels, protocol:port arrows, certificates, the exchange on the wire, view tabs)
  plus guided use cases: the reader picks a story (sign in, place an order, deploy, an alert, a batch
  job, a failure), Play sends a packet hop by hop along the real arrows and back, each step opens the
  groups it needs and shows a banner line, and the last step celebrates the outcome (success or
  fail); a use case can have an alternative mode (cache hit, declined card) and components can sit on
  a world map. Output is one self-contained HTML page built from diagrams/<name>/diagram.yml and
  checked in a real browser. Use it when the user asks for an "animated" diagram, a "walkthrough",
  "use cases", "scenarios", a "guided tour", "show the request flow step by step", "simulate a
  failure", a request's journey through the system, a geo/multi-region map, or says "level 3", or
  wants to add stories to a level-1 or level-2 diagram.
---

# Interactive diagram: Level 3 (stories)

| Level | Skill | Adds |
|---|---|---|
| 1 | diagram-level-1 | Components in levels, facts panels, arrows with why, protocol and port |
| 2 | diagram-level-2 | Certificates on every arrow, the exchange on the wire, view tabs |
| **3** | **diagram-level-3** | Use cases: packets travel the arrows step by step, with outcomes; a packet inspector |

Level 3 includes everything in levels 1 and 2. To raise an existing diagram, keep its file and add
the missing keys (certificates and views first if it is level 1).

## 0. Paths

`PLUGIN` = two folders above this skill's base directory (it holds `engine/`, `scripts/`,
`reference/`, `templates/`, `examples/`). Read `PLUGIN/reference/workflow.md` once.

## 1. Intake

Everything levels 1 and 2 ask, plus: which activities the reader should be able to replay (2 to 6),
the order of the hops in each (including the replies) and any alternative path worth a second mode.
For a map: the region of each component.

## 2. Model

Follow `PLUGIN/reference/structure.md`, `PLUGIN/reference/connections.md`, then
`PLUGIN/reference/stories.md`: one activity per use case, one action per step, every reply travels
back (`~id`), every step has `title`, `action` and `text` (1 or 2 sentences: what the step does
and why), every step has `detail` (3 to 10 lines, shown with the player's Details box; a step
without one only lists its hops there; for a semi-technical audience, as What happens / Why it
matters / How, per `stories.md`), and the last step has `result` and `outcome`. For the packet
inspector, record what 1 to 3 hops per use case carry (`packets` on the step: `line`, `headers`,
`body`), copied from the code or an API schema with `source`, or marked `illustrative: true`;
placeholders for every token or key. Add any arrow a real hop needs; never let a packet jump. Set `lock: true` when the use
cases should play on the start level without opening groups (the reader can toggle the padlock).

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

New diagram: copy `PLUGIN/templates/level-3.yml` to `diagrams/<name>/diagram.yml` and replace every
`<…>`. Keys: `PLUGIN/reference/data-format.md`. Full example: `PLUGIN/examples/web-shop/diagram.yml`.

## 4. Validate

`python3 "$PLUGIN/scripts/validate.py" diagrams/<name>/diagram.yml --level 3`; fix every error and
warning (at level 3 a diagram needs at least one use case, paths must be continuous and requests
must show their response or be `oneway`).

## 5. Build

`python3 "$PLUGIN/scripts/build.py" diagrams/<name>/diagram.yml` → `diagrams/<name>/index.html`.

## 6. Check in a real browser

Run `setup.sh` and `preview.cjs` as in `workflow.md` step 6. Read `light-desktop-level1.png`, the
deepest level, `panel.png`, `card.png`, `edge-panel.png`, the `view-*.png` files, `step-next.png`
(a packet on its arrow and the step card), `player-open.png` (the player box across the bottom of
the canvas, the controls in a 2 x 4 grid on its right), `step-details.png` (the same box with Details ticked, taller, the
description readable), `step-locked.png` (lock mode: the same packet on the
reader's layout, nothing opened), `inspector.png` (the packet inspector's layers),
`inspector-content.png` (a recorded packet's message and payload), `step-grouped.png` (lock mode:
consecutive steps inside one closed component on one card, when the layout has any) and `outcome.png`. In `step-next.png` only the step's own arrows, pills and labels are clear and the
rest of the wiring is a faint trace (the preview checks it; `focus: false` turns the fading off).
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

Paths, what each level and view shows, each use case in one line, facts you could not verify, the
preview result, and the saved `layout.yml`, the published page and the pull request when you ran
steps 7 and 8. Commit only when asked (publishing counts).
