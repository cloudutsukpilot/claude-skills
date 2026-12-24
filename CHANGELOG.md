# Changelog

Versions are per plugin and tagged `<plugin>-v<version>`.

## software-factory 0.20.1 — 2026-12-24

The readiness check knows components written on one line. `docs/project.yaml` may list a component as
`- {id: backend-api, name: "Backend - APIs", parent: backend}` (portfolio-map's templates do); `factory.py` read
only `- id:` block entries, so a task naming such a component was refused ("component 'backend-api' is not in
docs/project.yaml"). `component_ids` and `component_paths` read both.

## project-manager 0.3.5 — 2026-12-22

`epic.py` writes front matter values that YAML reads back as written. Before, `epic.py set FILE "title=Fix: retry #12"`
wrote `title: {'Fix': 'retry'}`: the value was read as YAML on the command line, so `: ` made a mapping and ` #` started
a comment.

- `set` takes a value as text, as written. Only `true`/`false`, a plain integer or decimal, a `[flow, list]` and a
  `"quoted"` or `'quoted'` string are read as YAML. A list YAML can't read (`prs=[#12, repo#13]`) is split on commas.
  `yes`, `on`, `null`, `~` and `012` stay text now; `key=` still removes a key.
- Every writer (`set`, `new-task`, `new-phase`, the backlog `PHASE.md`, `adr new`, `adr fix`, `migrate-feature`)
  double-quotes a value that a plain scalar would misread: empty, leading or trailing spaces, a leading indicator
  (`` -?:,[]{}#&*!|>'"%@` ``), `: ` or ` #` inside, a trailing `:`, a line break or tab, or text YAML reads as
  another type (`true`, `no`, `null`, `12`, `012`, `1.0`, `.inf`). In a flow list `,[]{}` are quoted too. `\` and `"`
  are escaped. Dates (`YYYY-MM-DD`) and other safe text stay unquoted, so existing files don't change.
- Tests: `set` and `new-task`/`new-phase` round trips with `:`, `#`, quotes, backslashes and YAML keywords.

## interactive-diagrams 1.19.0 — 2026-12-06

The skills use the diagram studio and publish into a site. (Step 4 of the diagram studio,
`docs/plans/diagram-studio.md`.)

- Every level skill has two new steps, in `reference/workflow.md` and each `SKILL.md`: **7. Adjust** offers
  the owner the studio (run in the background, give them its address, wait for the Save, preview again) and
  **8. Publish** puts the page into a site; Report is now step 9.
- New `scripts/publish.py diagrams/<name>/diagram.yml --site <repo> [--post <post>] [--dest …] [--append]`:
  builds the page (with `layout.yml`), copies it to `<site>/assets/diagrams/<name>/index.html` and embeds it
  in the post with an iframe after a `<!-- diagram: <name> -->` marker (or at the end with `--append`). A
  post that already embeds the page is left as it is; a post with no place for it changes nothing (exit 1).
  It never commits.
- Pre-PR checks: a publish of the example into a scratch site.

## interactive-diagrams 1.18.0 — 2026-12-04

The diagram studio: `scripts/studio.py` serves one diagram in edit mode and saves what was arranged.
(Step 3 of the diagram studio, `docs/plans/diagram-studio.md`.)

- `python3 scripts/studio.py diagrams/<name>/diagram.yml [--host 127.0.0.1 | tailscale | 0.0.0.0] [--port 8940]`
  builds the page and serves it; `/` opens `index.html?edit=1`. Python standard library only.
- Save POSTs to `/__studio/layout`: the studio checks the file with `validate.py --layout` on a temporary copy,
  replaces `layout.yml` only if it passes, rebuilds `index.html`, and answers `{"message": …}` for the toolbar.
  A rejected Save answers 422 with the validator's errors and changes nothing.
- It stops after the first good Save (exit 0), so a skill can start it in the background and wait;
  `--keep-running` keeps it up for more rounds.
- No login: it serves only the built page (never the folder), accepts a Save only from its own page (Origin
  check), only as text up to 1 MB, and binds to 127.0.0.1 unless told otherwise.
- `edit-check.cjs --studio 1` runs the edit-mode check against a running studio instead of a stub; added to
  the pre-PR checks.

## interactive-diagrams 1.17.0 — 2026-12-03

Edit mode: arrange a built diagram in the browser and save the arrangement as `layout.yml`. (Step 2 of the
diagram studio, `docs/plans/diagram-studio.md`.)

- `?edit=1` on the page (or `data-edit` on the figure) adds an edit toolbar above the canvas. Click selects;
  drag moves a component, or an open group with everything in it; the corner handle scales a component
  (0.5 to 3) or resizes an open group's frame; arrow keys nudge; snap to an 8-unit grid; undo and redo;
  Auto gives a container back to the automatic layout; Reset all drops the arrangement. Double-click
  opens and closes groups.
- Save (or Ctrl+S) POSTs `layout.yml` to `__studio/layout` (the studio server, next step); without a server
  it downloads the file. The page warns before closing with unsaved changes.
- The first change in a container saves all its children where they are drawn, so nothing else moves; in
  a container arranged by hand, open groups push neighbours only as far as a 16-unit margin.
- The ELK layout is computed once per page; a change re-applies only the placement, so a drop redraws at
  once.
- `scripts/edit-check.cjs`: a browser check of all of the above on the example, including the saved file;
  added to the checks before a PR. Reader mode is unchanged (`preview.cjs` passes as before).

## software-factory 0.20.0 — 2026-12-20

Live view and take control: the factory half of portfolio-map's *Watch* and *Take control* on a running job (plan
phase 19). infra-local `host/portfolio-terminal` reads the job on the host and runs the owner's terminal in its
worktree; the factory pauses the job, refuses to move it while the owner has it, and restarts it from a hand-back.

- **New state `paused-by-owner`.** `factory.py pause <job> --by <login> [--json]` takes a running job (not one in
  `resolve`) or one at `needs-human`: it stops the step's process and its driver with their child processes, or,
  when the `/factory` session that drives it also drives other jobs, pauses it at that session's next call. `job.json`
  keeps `paused: {by, at, stage, round, step, head, safe, how}`.
- **Refusals while paused.** Every command that moves a job or runs its steps (`advance`, `gate`, `qa-done`,
  `review-done`, `finish`, `drive`, `run-step`, `started`, `retry`, `feedback`, `reject`, …) exits 3 with
  `PAUSED: … paused-by-owner`. `drive` stops when the job is paused under it. `queue` lists the job as `paused`.
  SKILL.md: leave a paused job alone and carry on with the others.
- **`factory.py handback <job> --by <login> [--auto] [--json]`** (stdin: the owner's note). Refuses a dirty
  worktree, another branch, or a branch rewritten since the pause. Writes `handover.md` (who, when, the note, the
  commits made during the takeover, the files they changed), logs a `taken-over` event, and restarts the paused step
  with `Reason: the owner took over: handover.md.`; `prompt` adds `Handover: handover.md`. Commits after the gate, or
  a takeover at `needs-human`, start a new build round instead, so the owner's commits go through the gate, QA,
  reviewers and approver. `--json` prints how to drive the job again.
- **Who drives a job**: `job.json` `driver` (`drive`, the calling Claude Code session, or `FACTORY_DRIVER_PID`), and a
  copilot step's process in `running.pid`. **Where the host finds jobs**:
  `<cache>/software-factory/jobs/<repo>-<tag>/<job>.json`.
- **Status**: a paused job is published at the stage it paused in, with an optional `paused: {by, at, step}` in
  `factory-status/v1` and `· paused by @login` in the commit status description.
- Agents: `reference/where-you-work.md` and the builder read `handover.md` when the owner took over.
- Tests: `tests/test_take_control.py`.

## software-factory 0.19.0 — 2026-12-20

Specs and design, with ideas from OpenSpec and Spec Kit in the factory's own formats (plan phase 18,
`docs/plans/software-factory-specs.md`). Neither tool is installed or called.

- **Living specs** (`specs.enabled`, default on): `docs/specs/<component>.md`, one `### R-<component>-NNN <title>`
  block per requirement (a SHALL statement, `- Scenario:`, `- Check:`). The spec writer reads the component's file
  and lists `## Spec changes` in spec.md (`### ADDED|MODIFIED|REMOVED R-…`, each ADDED or MODIFIED with
  `- Criteria:`). `finish` merges the changes whose criteria the last QA round ticked into `docs/specs/`, as one
  commit in the job's branch, and names them in the PR comment (those left out too). `factory-status/v1` gains an
  optional `spec_changes` (the merged ids). New `reference/specs-format.md`; `init --specs` writes
  `docs/specs/README.md`.
- **Consistency check** (`specs.consistency`, default on): `advance <job> build` from `spec` refuses a spec whose
  criteria don't cite the requirements they show (`1. [R1] …`), whose requirements or Done when checks aren't covered
  under the new `## Coverage` section, or whose spec changes don't fit `docs/specs/`. `factory.py spec-check <job>`
  runs it without moving the job. A quick job's script-written spec skips it.
- **Plan step** (`plan.complex`, default on; `plan.standard`, default off): new agent `planner` and stage `plan`
  (published as `spec`, `spec · plan`). Complex jobs go spec → plan → critique → build; a REVISE sends the spec to
  the writer, then the plan back to the planner (`Revise the plan. Reason: critique.md.`). `advance` refuses a
  plan.md without its five sections or a line per criterion under `## How it is tested`, and a build.md without
  `## Plan deviations` when there is a plan. `models.planner` (opus). `drive` runs the planner on copilot jobs.
- **Bug mode**: `type: bug` on a feature or task (or intake's `TYPE: bug`). The builder commits a failing
  reproduce test first and names it in build.md (`## Reproduce test`); the gate runs it at that commit (must fail)
  and at the head (must pass), `## Bug: red-green` in checks.md (`bugs.red_green`, `bugs.timeout_minutes`). qa.md
  says `BUG: verified | partial | failed`; `finish` escalates anything but verified. `factory-status/v1` gains an
  optional `type` (`bug`). `check` refuses a `type:` other than feature or bug.
- **Principles**: `docs/principles.md` (`- P-1 <rule>`, at most 15) reaches the spec writer, critic, planner,
  builder, reviewers and approver; decision.md then needs `## Principles`, and a `P-n broken` line makes `finish`
  escalate. `principles-check` validates the file; `init --specs` writes a template to fill in with the owner.
- **Spec critic**: new finding kinds `contradiction` (the spec changes a living requirement without saying so) and
  `principle`; it reads plan.md when there is one.
- **`factory.py specs-check [--base <ref>]`**: validates `docs/specs/` and warns when a branch changes a
  component's files (`paths:` in `docs/project.yaml`) but not its spec. `init --propose-checks` offers it,
  commented, in checks.sh when `docs/specs/` exists; the gate exports `FACTORY_PLUGIN` to checks.sh.
- Tests: `tests/test_specs_design.py` (28 tests); the other suites' spec fixtures use the new format, and the
  complex-tier tests cover the planner (`drive` too).

The plan's open questions were settled with its proposals: specs per component, the plan step on complex jobs only
by default, the red-green rule blocking (with a switch), principles in `docs/`, and no backfill of existing
components (their specs grow from jobs).

## software-factory 0.18.0 — 2026-12-06

A run that can be paused waits for the answer to intake's questions instead of ending (Agent Substrate, homelab-gitops
decision D7).

- `FACTORY_WAIT_FOR_ANSWER=<command>`: a job that reaches `needs-info` runs `factory.py await-answer <job>`, which
  starts the command once, detached, with `{"job", "feature", "questions": [{"n", "question", "options",
  "recommended"}], "markdown"}` on stdin. The command blocks until it has the answer and prints it on stdout; the
  answer is kept as `answer-<k>.md` (the `/factory answer` path) and the job goes back to intake in the same run.
  Each call waits at most 9 minutes and prints `waiting` until the command ends.
- A non-zero exit, an empty answer or `FACTORY_WAIT_FOR_ANSWER_TIMEOUT` (minutes; unset or 0: no limit) leaves the
  job in `needs-info`, as before. Without the setting nothing changes.
- `queue` prints `answers wait`, `advance <job> needs-info` names the command to run, intake's prompt line says
  `Answers: wait.`, and a copilot job's `drive` waits the same way.

## interactive-diagrams 1.16.0 — 2026-12-03

A diagram can be arranged by hand: a `layout.yml` next to `diagram.yml` keeps where each component sits and
how big it is, so the automatic layout is only the first draft. (Step 1 of the diagram studio,
`docs/plans/diagram-studio.md`; the editor that writes the file comes next.)

- `layout.yml`: `containers` (per container, each child's center relative to the container's center, as the
  stable layout keeps it) and `sizes` (`scale` for a component, `w`/`h` for an open group's frame). Format:
  "Hand placement" in `reference/data-format.md`.
- The engine places a listed container's children at their saved centers instead of ELK, `arrange: flow` or
  bands; a child the file doesn't list goes in a column to the right. Scaled components reserve their scaled
  size, so arrows and neighbours make room. Opening a component still nudges its neighbours as before.
- `build.py` merges the file (`--layout PATH`, `--no-layout`); `validate.py` checks it (unknown containers and
  ids, numbers, scale 0.5 to 3, w/h only on groups) and warns about unplaced children.
- `preview.cjs` still fails on overlaps; for a diagram arranged by hand the shape check only gives notes.

## interactive-diagrams 1.15.2 — 2026-12-04

- `validate.py`: the templates' `meta.as_of` placeholder (`<YYYY-MM-DD, …>`) is a warning, not an error, so the
  three templates pass the pre-PR checks again. Any other value that is not a date is still an error.

## interactive-diagrams 1.15.1 — 2026-12-03

People always start on the left.

- 1.15.0 only asked authors to write people first, but the layout places components by their arrows, so people
  could still land on the right. The engine now puts every top-level person (icon `user` or `users`, a component or
  a group) in the first column of both layouts; `people: auto` at the top level lets the arrows decide instead.
- `preview.cjs` checks it at every level: a person drawn right of another top-level component fails the preview.
- `structure.md` says how to keep the shape when the people move: drop a top-level `wrap: true` that would stack
  them under the rest, and balance with `direction: down` inside the big groups.

## software-factory 0.17.1 — 2026-12-03

The agents run git as `git -C <worktree> …`, so a job also works in an unattended run.

- Claude Code asks before a `cd` into another repository followed by `git`, whatever the allow rules say. In CI's
  `dontAsk` mode that is a refusal, so `cd <worktree> && git …` failed there. `where-you-work.md` now says to run
  git with `-C` and never after a `cd` in the same command, and the builder, reviewer, approver, resolver and insights
  agents' own git commands use it.

## interactive-diagrams 1.15.0 — 2026-12-03

Cleaner pictures, and the boundaries, data and metadata that AWS, Azure, Google Cloud and C4 guidance expect.

- The canvas shows only each component's icon and name. `sub` is now the side panel's subtitle; `subs: canvas`
  at the top level brings the old second line back.
- Network and hosting: `structure.md` spells out each provider's nesting (AWS Region → VPC → AZ → subnet; Azure
  region → VNet → subnet; Google Cloud project → VPC → subnet), keeps global services outside the network and
  always names the region. `boundary: network` draws a VNet, VPC or subnet group with a dashed frame. People go
  first, on the left.
- Trust zones: `trust:` (internet, partner, corporate, private) puts a tag on a group's frame. An arrow between
  zones names the gateway it passes through in `via:`; `validate.py` lists the crossings without one.
- Sensitive data: `data_classes:` (PHI, PII, card data …) and `data:` on stores and arrows add coloured tags to the
  components and pills, chips to the panel and a line to the card, so the diagram shows where the data rests and
  where it flows.
- Availability: `ha:` (`replicas`, `zones`, `dr`) adds a `×3 · 3 zones` badge and panel chips.
- Legend: generated from every piece of notation the diagram uses (arrow kinds, planned components, dashed
  arrows, network boundaries, trust zones, data classes, availability, gateways), as C4 asks.
- Metadata: `meta:` (`scope`, `as_of`, `owner`, `sources`) shows as a footer under the legend; `validate.py` warns
  when it is missing or `as_of` is more than 180 days old.
- Glossary: `glossary:` underlines each term with its meaning in panels and cards and lists them in a Glossary
  menu; `validate.py` lists the acronyms used without an entry, and terms that never appear.
- `preview.cjs` checks that the legend covers the notation, the footer shows and the glossary is listed and
  underlined. The templates, the three skills, `data-format.md`, `connections.md` and the web-shop example use it
  all. `build.py` writes dates in the data as text.

## interactive-diagrams 1.14.0 — 2026-12-03

While a use case plays, the reader sees one path at a time, and components are grouped by where they are hosted.

- During each step only that step's arrows, protocol pills and labels stay clear (and a little thicker); every
  other arrow, pill and label, including the ones earlier steps travelled, fades to a faint trace (8 %).
  Components keep their look. The wiring comes back when the use case ends or is closed. Hovering a faded arrow
  still shows it and its card.
- Components are grouped by where they are hosted. `structure.md` spells it out: a cloud provider holds its
  services, its identity service and its clusters; a cluster holds a control-plane group and one group per
  namespace; code in one pod stays inside that pod's group; each SaaS vendor (GitHub, JFrog …) gets a group; on-prem
  has its own; only people stand alone at the top level. `validate.py` warns about any other top-level component
  that is not a group (process maps with `arrange: flow` or bands are exempt), and the three skills point to it.
- `focus: false` at the top level keeps the old behaviour (every arrow visible while a use case plays);
  `validate.py` checks it is true or false.
- `preview.cjs` checks it on the step it already plays: the step's arrows are clear and every other arrow, pill
  and label is faded. `stories.md`, `data-format.md` and the level-3 skill describe it.

## interactive-diagrams 1.13.0 — 2026-12-03

Diagrams keep a rectangle's shape instead of spreading into a wide strip.

- `preview.cjs` measures every level's drawn extent (groups and components) and prints its shape. From level 1
  (or the start level) down to the deepest level, width ÷ height must stay between 0.5 and 2.0, or the preview
  fails; level 0 only gets a note. The failure line says which way to fix it.
- `reference/structure.md` has a new "Shape" section: place groups by their open size, stack big sibling groups
  with `direction: down`, wrap a long top row with `wrap: true` and `aspect`, grid a fan-out with
  `arrange: flow` and `cols: 2`, then measure and adjust. The three skills point to it in their Model and Check
  steps, and `workflow.md` and `data-format.md` explain the shape line, `wrap`/`aspect`, and that top-level
  `arrange: flow` turns every group into rows.
- The web-shop example stacks its edge, apps and data tiers, so it passes the new check (4.8 → 1.2 at level 1).

## software-factory 0.17.0 — 2026-12-01

Intake's questions come with answers to pick from.

- A NEEDS-INFO `## Questions` entry is the question, then `- Options: …` and `- Recommended: <answer>. <why>`, so
  the user (or portfolio-map's *Answer…*, which pre-fills the recommendation) can accept it in one step. The
  section still starts each question with `N.`, so readers that count or quote questions are unchanged.
- Intake treats answers in the feature itself as answers: in its body, or in a `## Comments` entry that answers its
  earlier questions (portfolio-map writes one headed "Answers to intake's questions"), and doesn't ask them again.

## project-manager 0.3.4 — 2026-11-30

Five fixes from job-hunter-agent's ADR clean-up (#165):

- `adr fix` keeps a superseded ADR superseded. A bare `status: superseded`, or a `**Status:** Superseded` line,
  becomes `superseded by NNNN` from the body's "Superseded by [ADR NNNN]". When the body names no successor, it
  becomes `deprecated` with a note. Before, it quietly became `proposed`.
- `gaps` finds decisions kept under a `### Decisions` subsection or a bold `**Decisions (date):**` line inside another
  section when no ADR link follows. Before, only `##` sections were checked.
- `adr new` slugs stop at the title's first clause break (`:`, `;`, `,`, a dash or a bracket) when the title is longer
  than the slug's seven words. More prepositions, determiners and pronouns are trimmed from the end (`behind`, `no`,
  `each` …): `0039-deployed-on-the-homelab-platform-cluster`, `0040-questions-with-no-approved-answer`.
- `adr index` keeps a note written by hand after a title or status in the index (`Title (amends 0005)`, `accepted
  (in part)`) while that title or status is unchanged. A changed value drops its note.
- `plugins/project-manager/.claude-plugin/plugin.json` is in the repo, at the marketplace's version. A local exclude
  rule had kept it out, so the copy on disk still said 0.3.2.

## software-factory 0.16.0 — 2026-11-30

The owner's approval from portfolio-map's board (homelab-gitops ADR 0132): a task dragged to *Ready* there is built
without a `ready: true` PR.

- `factory.py create <feature> --approved-by <login> [--approved-at <ISO-8601 UTC>]` takes a task on the base branch
  with `status: todo` and no `ready: true`, and a docs/features/ file in `draft` or `ready`. It still refuses done,
  rejected, in-progress and blocked, a file that isn't on the base, and one with a job. The login must be a GitHub
  login (letters, digits, single inner hyphens, at most 39); the time is UTC, not in the future, and defaults to now.
  A flag given twice is refused. The flags combine with `--issue-key`/`--issue-url`.
- `job.json` keeps `approval: {"by", "at", "source": "board"}`, or `{"source": "file"}` when the file's own `ready`
  started the job (a job from before 0.16.0 has none, and reads as before).
- `factory-status/v1` gets an optional `approval: {"by", "at"}`, and `adopt` restores it (else from the PR body's
  line), so a job updated on another checkout still names its approval when it closes the task.
- The PR body and the task's `factory` comment carry `Marked ready on the board by @<login> at <YYYY-MM-DD HH:MM> UTC.`
- `factory.py check <feature> --approved-by <login>` runs the readiness check on such a task (and prints an
  `approval:` line).
- `/factory run <feature> --approved-by <login>` and `/factory check … --approved-by <login>` pass the flag through.
  `factory.py queue` is unchanged: a plain run never builds a task without `ready: true`.

## project-manager 0.3.3 — 2026-11-30

Phases are shown as 1, 2, 3 …; folder names stay as they are:

- The Progress table is `| # | Phase | Status | PRs | What is left |`, one row per non-backlog phase in folder order:
  `| {ordinal} | [{title}]({dir}/PHASE.md) | {status} | {prs} | {left} |`, the ordinal counting from 1, the link text
  the title alone. The same bytes as portfolio-map's `epic render`. `render` writes it; `check` and `render --check`
  also accept the old table (`| Phase | Status | PRs | What is left |`, `[NN. title]`) while repos move over, and
  report either one stale when its rows no longer match.
- `status` shows each phase's ordinal next to its folder number (`PHASE 2 (15)`), and `status --json` has `ordinal`.
  Commands still take folders and paths.
- `reference/epic-format.md`, `writing.md` and `setup.md`: folder numbers are a sort key with gaps (a phase between
  `10` and `20` is `15`, nothing renamed), task numbers are repo-wide so a phase holds any number of tasks, and people
  see ordinals.

Fixes from four repo migrations on 2026-11-30:

1. `set FILE status todo` (no `=`) deleted `status`. A pair without `=` is now refused, and nothing changes.
2. `migrate-feature --move-only` makes the phase folder when it doesn't exist yet, so the PHASE.md can come in the
   convert commit (setup step 4.1).
3. `evidence` and `history` count a branch's number only for this repo's own task branches: `factory/NNN-…`,
   `portfolio/…-NNN-…`, or a `*/NNN-slug` branch whose slug is the task's. A bare number in another branch
   (homelab-gitops's `feature/021-followups` for portfolio-map's feature 021) or a fork's branch names nothing.
4. `infra-local #129` (with a space) and `infra-local#129` are another repo's PR, and a bare `#N` after one on the same
   line (`… seen on #62`) is that repo's too. Repo names come from `docs/project.yaml` relations, every `<repo>#N` in
   `epic/`, or a name with `-`, `_` or `.`.
5. `merged_prs()` asks for up to 10 000 PRs (gh pages through them; platform-wardens has about 450, 200 missed the
   older ones), and `evidence` fetches a PR a task cites by number when the list doesn't hold it.
6. `evidence` suggests `check` (read the code), not `in-progress`, when no PR names a task but every check is ticked and
   every file it names exists: work built before PRs were used.
7. A PR whose diff only deletes in the task's files (or is titled as a removal and deletes more than it adds) doesn't
   build the task: it is listed as "cited, removal only" in `evidence` and the history comment.
8. `migrate-feature` leaves future and recurring checks unticked on a done feature: before or by a date or an end,
   every / each …, re-applied, renewed, next …, annual, recurring.
9. `history`, `set` and `comment` take a path relative to the current directory too, when it lands under
   `<repo>/epic/`.
10. `updated:` is today in UTC, the clock of the comment headings, and git dates (`created`, the history comment) are
    read in UTC. `set` and `migrate-feature` never write an `updated` before `created`.
11. `comment` refuses only real HTML (an HTML comment, a known tag, or a tag with attributes); placeholders like `<n>`
    and `<sub-plan>` are written as inline code, so portfolio-map's check passes too. Every refusal prints
    `error: …` on stderr and exits 1.
12. `adr new` slugs end on a word, without trailing stop words (`…-wardens-wheel`, not `…-wardens-wheel-the`).
13. `adr new` adds only its own row to `docs/adr/README.md`; `adr index` is the full rewrite.
14. `adr fix` takes a whole `**Status:**` paragraph, its continuation lines included.
15. `## Options not chosen` (and `Options rejected`, `Rejected options`, `Rejected alternatives`) is renamed to
    `## Considered options` and put in order, instead of a stub being added.
16. `inventory` shows the phase each feature maps to: its `phase:`, else the old plan row that links it (`plan/3`),
    with the `epic/` phase whose `legacy_ids` hold it (`plan/3 -> epic/20-…`), or `unplaced`.
17. The history comment's *Planned:* date is the first commit that added the old plan row (its link or title) or any
    file of the task's number, not the onboarding PR that wrote the feature file.

## software-factory 0.15.0 — 2026-11-29

- Task files in `epic/` (portfolio-map's `portfolio-epic/v1`, homelab-gitops ADR 0129) are queued and built like
  feature files: `epic/<NN-slug|backlog>/NNN-slug.md` with `status: todo` and `ready: true` on the base branch. The
  phase is the folder (`phase` in `job.json`, `Task: … phase 10` on every prompt line), the phase's `PHASE.md`
  `agent:` picks the coding tool between the task's and the project's (`agent-for` says `phase 10`), priority names
  order the queue, `## Done when` is a checkbox list that QA reports item by item, and images are the phase
  folder's `assets/NNN-*`. `docs/features/` is still read (until the plan's phase 6), so both layouts work.
- `check` knows the task rules: `status: todo` with `ready: true`, no retired `phase:`, `plan:`, `subtasks:`, `id:`
  or `order:`, a priority name, a `component:`, every Done when line a checkbox, `## Comments` headings in the
  format. `init-check` takes `epic/EPIC.md` in place of `docs/features` and `docs/plans`; `/factory init` writes
  neither for such a repo, and `/factory new` writes a task file (`templates/task.md`) in the phase or `backlog/`.
- A task is closed by `factory.py`, not the builder: `finish` commits, scans and pushes one change to the task in
  the job's branch before the PR is marked ready (`status: done`, `ready` removed, `updated`, the checks QA verified
  ticked, one `### <time> UTC · @<login> · factory · job <id> · round <n>` entry under `## Comments` from the
  approver's summary, and the Status cell of the phase's row in EPIC.md's Progress table). A job that runs out of
  rounds in QA or review gets a `· needs-human` entry. Each entry is written once per job, round and event; the
  login is `FACTORY_COMMENT_LOGIN`, else gh's, else EPIC.md's `owner`. `adopt` finds a task file as it finds a
  feature file. Checked against portfolio-map's `epic check` on its `epic-demo` fixture.

## project-manager 0.3.2 — 2026-11-29

- Decisions are ADRs in `docs/adr/` in every repo, in homelab-gitops's MADR format (front matter `id`, `title`,
  `status`, `date`, `deciders`, `related_repos`; `# NNNN. Title`; Context, Decision, Considered options,
  Consequences; a `README.md` index), and `epic/` only links them from a node's `## Decisions` section.
  Platform-wide decisions stay in homelab-gitops. `reference/adr.md`, `templates/adr.md`, `templates/adr-README.md`,
  and a `## Decisions` section in the EPIC.md and PHASE.md templates.
- `epic.py adr list|check|index|new|migrate|fix`. `check` applies homelab-gitops `check_adrs.py`'s rules (it agrees
  on homelab-gitops's 126 ADRs); `new --node` writes the next ADR and links it from the phase; `migrate` moves
  `docs/decisions/` to `docs/adr/` with `git mv` (numbers kept, status lines turned into front matter, sections
  renamed, reordered and stubbed, the index written, links across the repo fixed); `fix` does the same in place for
  `docs/adr/` files that fail.
- `gaps` flags a phase or the Epic that keeps a *Decided* section of its own, or a `## Decisions` line that isn't an
  ADR link. setup turns old plans' *Decided* sections into ADRs; place writes an ADR with work that makes a
  decision.

## project-manager 0.3.1 — 2026-11-29

Fixes from the first real setup (portfolio-map #87):

- Level-3 components get the area's name in the title (`Docs - Manifest schema`, not `Docs - API reference -
  Manifest schema`).
- `migrate-feature` leaves live checks (a real site, the cluster, the owner, after a deploy) unticked on a done
  feature, doesn't carry `status: ready` over as `ready: true` (`--keep-ready` does), rewrites relative links for the
  new folder (a link to a moved task follows it) and reports the ones that don't resolve.
- `migrate-feature --move-only`, then a convert in place: setup moves the features in a renames-only commit first, so
  git keeps every file's history and `history` its *Planned:* line.
- `evidence` and `history` count PRs a task cites (`#57`, `<repo>#57`), keep a blocked task blocked until it is fully
  built, and report a `created` later than the first merge (`--fix-created` moves it back).
- `new-phase` works before `epic/` exists and writes `priority: medium` and the reporter as assignee.
- setup and update: a phase-level check that is still left gets a task of its own, since the board shows a phase Done
  once all its tasks are; a setup PR merges with rebase (or a merge commit), never squash, so the renames-only
  commit survives; the `E() { … }` function for zsh; a note that portfolio-map's ports of the evidence and
  title code follow this plugin.

## project-manager 0.3.0 — 2026-11-29

- `setup` checks every moved task against the repo instead of copying the old file's status: `epic.py evidence`
  lists, per task, where and when it was planned and with which status, the merged and open PRs and the commits that
  name it (by number, by its branch, or a focused change to its file; bulk edits of many feature files don't count),
  whether the files it names exist, and the status that points to. Each task is then rewritten to say what was built
  or what is left, with its real status and ticked checks.
- A history comment per task (`epic.py history FILE [--now TEXT] --write`): planned (when, where, as what, with which
  status), built (the PRs and their main files), checks, and where it stands now.
- Plain titles led by the area: `UI - sidebar: Failed syncs with a Retry button`. `new-task` and `migrate-feature`
  add the label from the task's component (`--plain-title`, `--keep-title` to skip); `check` warns on a title that
  reads like an id and on a task title without its area. `reference/writing.md` says how titles, summaries,
  descriptions, statuses and the history comment read.
- `update` takes only the open items (`todo`, `in-progress`, `blocked`): `status --open`, `evidence --open`, and
  `gaps [--open]`, which lists what each item lacks against the format (area in the title, summary, What, Why, Done
  when checks, an area for its component, template TODOs); it rewrites those where needed and leaves closed items
  alone.

## project-manager 0.2.0 — 2026-11-29

- Standard areas: `templates/areas.yaml` and `reference/areas.md`. 10 areas (UI, Backend, AI and agents, Data and
  storage, CI/CD, Infrastructure, Security, Observability, Quality, Docs) with 54 sub-areas (UI - sidebar, UI - main
  view, UI - tabs, Backend - APIs, Backend - request processing, Database - schema, Database - indexing, CI/CD -
  workflows, CI/CD - secrets …), each with a hint and the words that point to it; the areas each repo type starts
  with; and how a feature splits into one task per area. They are components in `docs/project.yaml` (area at level 1,
  sub-area or domain component at level 2 with `parent:`), so the schema doesn't change. Checked against the 109
  components of the 13 onboarded repos and the features of four of them.
- `setup` builds the component tree from the areas and gives existing components an area as parent (ids kept);
  `place` classifies a request into areas (`epic.py areas --match`) and splits a feature into one task per area.
- `epic.py areas [--match TEXT] [--type T]`: the catalogue for the repo's type with what the repo already has, or
  the sub-areas and components a request's words point to.

## project-manager 0.1.0 — 2026-11-29

- New plugin. The `project-manager` skill keeps a repo's plan in `epic/` (portfolio-map's `portfolio-epic/v1`:
  `EPIC.md`, a `PHASE.md` per `NN-slug/` phase folder, an `NNN-slug.md` file per task, mirrored to Jira as Epic,
  Story and Sub-task), with three modes: `setup` (a new repo, or an onboarded repo's `docs/plan.md`, `docs/plans/*`,
  `docs/features/*` and `docs/worklog/*` moved into `epic/` with `git mv` and removed), `update` (statuses, PRs,
  checklists and what is left from merged and open PRs) and `place` (a feature request filed in its phase and task in
  the work's branch before the work starts), plus `check` and `status`.
- `scripts/epic.py`: `status`, `check` (the same results as portfolio-map's `epic check` on its fixture), `render`
  (EPIC.md's Progress table, identical to portfolio-map's), `next`, `new-phase`, `new-task`, `set`, `comment`,
  `inventory`, `migrate-feature` (front matter converted, sub-tasks and Done when bullets as checkboxes, the work log
  as comments) and `prs`. Tests in `tests/test_epic.py`.

## software-factory 0.14.0 — 2026-11-29

- Secret scan with gitleaks (config `gate.secret_scan`, default `true`; `gate.gitleaks_bin`, default `gitleaks`).
  `advance <job> gate` scans the commits it is about to push and refuses the push when one adds a secret: nothing is
  sent, and `secret-scan.md` tells the builder to remove it and rewrite those unpushed commits. `gate` scans every
  commit the branch adds after the repo's checks (`origin/<base>..HEAD`, added lines only): a secret still in the
  branch fails the gate, one only in pushed history goes to `needs-human` (rotate it; the factory never rewrites
  pushed history). `insights-done` scans its docs/memory commit and drops it on a finding.
- The scan can't be silenced by the branch: gitleaks runs on the repository's git folder with the base branch's
  `.gitleaks.toml` (gitleaks' defaults without one) and `.gitleaksignore`, `--ignore-gitleaks-allow` and `--redact`.
  The `## Secret scan` table in `checks.md` names rule, file, line and commit, never the secret.
- A job that changes `.gitleaks.toml` or `.gitleaksignore`, or adds a `gitleaks:allow` comment, gets the security
  reviewer whatever intake flagged, and `finish` turns the approver's RECOMMEND into ESCALATE. The builder, the
  security lens and the approver say so: remove a secret, never allowlist it.
- Without gitleaks the push and the gate fail with a clear message (install it, or turn the scan off); `init-check`
  lists it.
- `factory.py init --propose-checks [--print]`: a `.factory/checks.sh` proposed from the commands
  `.github/workflows/*.yml` runs on pull requests, each block naming its workflow, job and step; unsure ones
  commented out with the reason; steps needing secrets, services, a deploy or only the network left out and listed;
  `package.json` scripts, `pyproject.toml` tools, Makefile and Taskfile targets, `go.mod` and `*.tf` as hints. It
  writes `checks.proposed.sh` when the repo already has a `checks.sh`. PyYAML when installed, else a built-in parser
  for the YAML subset workflows use. `/factory init` asks the user to confirm the file before committing it.
- Copilot steps: `FACTORY_COPILOT_ALLOW_TOOLS` names a file of Copilot CLI patterns (`write`, `shell(uv:*)`, …) that
  replace `--allow-all-tools` with one `--allow-tool` each (the homelab runners' command allowlist by repo type); the
  deny rules stay and win. Unset, nothing changes.
- Tests: `tests/test_secret_scan.py` (a planted fake AWS-style key, generated at runtime, fails the gate and refuses
  the push on a scratch repo with a bare origin and a stub `gh`; history-only findings; a secret already on the base;
  the base's ignore file applies and the branch's doesn't; the job's own allowlist escalated; gitleaks missing; the
  scan off; the copilot allowlist; the real gitleaks when installed, else a stub that redacts the same way) and
  `tests/test_init_checks.py` (Python with uv, Node, Terraform and Go workflows, with PyYAML and the built-in
  parser). The other test harnesses get a clean gitleaks stub (`tests/stubs.py`).

## software-factory 0.13.0 — 2026-11-29

- Adopting a job from its PR. `factory.py update <job> [--pr N]` on a checkout with no `.factory/jobs/<job>/` (a
  runner, which never keeps a job's state between runs) rebuilds a minimal job from the open factory PR first, then
  updates it as before: the base merged into the branch (never a rebase, never a force-push), the resolver on a
  conflict, the checks, a normal push, the status published; the PR is never merged. `factory.py adopt <job>
  [--pr N]` does only the rebuild. The PR is `--pr`, else `FACTORY_UPDATE_PR`, else the one open PR on a
  `factory/NNN-*` branch.
- What adoption reads: `gh pr view` (state, draft, head and base, fork, body, changed files) and the
  `factory-status/v1` comment. The job id and issue key come from the status, else the branch (`factory/NNN-slug`,
  `factory/NNN-KEY-slug`); the feature file from the status, else the `docs/features/NNN-*.md` the PR changes, else
  the base; the stage from the status (`done` + `recommend` → `recommended`, `escalate` → `needs-human`; with no
  comment, ready → `recommended`, draft → `needs-human`); the round and round budget from `round` / `max_rounds`.
  Refused: a closed or merged PR, a fork, a branch that isn't a factory branch or is another job's, a status that
  says the job is still running or was rejected, a status naming another branch, a main checkout on the PR's branch.
- An adopted job has no `spec.md` or `build.md`: `adopted.md` keeps the PR's description and last status,
  `resolve-context.md` says so, and the resolver's prompt line has `Adopted: from PR #N`. An update whose resolution
  changed more than the conflict hunks stops at `needs-human` after the push (QA and the reviewers can't run again
  without the spec) instead of going to the gate. The republished status keeps the subtask counts the job last
  published.
- GitHub Copilot CLI deny rules: Copilot matches a `git` or `gh` shell rule on the first subcommand only (`copilot
  help permissions`, 1.0.112), so `shell(gh pr merge)` and `shell(git -c)` never matched. The rules are now
  `shell(gh pr|api|repo|secret|variable|workflow|release)`, `shell(git push)`, `shell(git config)` and
  `github-mcp-server(merge_pull_request)` (with `--disable-builtin-mcps` as before). No step needs `gh`. The gh shim,
  the push block and the merge scan of each step's log remain the enforcement. `reference/copilot-cli.md` updated.
- Tests: `tests/test_adopt.py` (a runner's fresh clone, a bare origin and a stub `gh` answering `pr view`, `pr list`
  and the comments: a conflicting update adopted, resolved and pushed back to `recommended`, a clean update, a
  resolution beyond the hunks, a Jira-key branch with `FACTORY_UPDATE_PR`, the PR found by branch, no status
  comment, and each refusal); `tests/test_coding_tool.py` checks every shell rule names only a first subcommand.

## software-factory 0.12.0 — 2026-11-29

- Complexity tiers: `quick`, `standard`, `complex`. A feature may carry `complexity:` in its front matter (a hint);
  intake decides the tier (`TIER:` in `intake.md`, with a `## Tier` reason, required when it overrides the hint),
  and `advance <job> spec` records `tier`, `tier_source` and `tier_reason` in `job.json`. Without either, the job is
  `tiers.default` (`standard`); older intake.md files without `TIER:` keep working.
- Quick: no spec writer. `factory.py` writes a short `spec.md` from intake's numbered `## Acceptance criteria`, else
  the feature's `## Done when`, and moves the job from intake straight to `build`. Only the code lens reviews it
  (`tiers.quick.reviewers`, `always_reviewers` still apply); QA still runs every criterion. Quick needs `RISK: low`
  and no `security` surface: refused when intake chose it, downgraded to standard when it was only the hint (also
  when there are no criteria to write the spec from). The approver escalates a quick job that grew past its tier.
- Complex: a new `spec-critic` agent (`agents/spec-critic.md`, `models.spec-critic`, Opus) reviews `spec.md` after
  the spec writer and writes `critique.md` (`CRITIQUE: OK | REVISE`, findings `- S-1 [gap|untestable|edge-case|
  assumption] … Fix: …`), checked by `factory.py critique-done`. On `REVISE` the spec writer gets one revision
  round (`Revise the spec. Reason: critique.md.`) and answers each finding under `## Critique`; `advance … build`
  refuses a revision that skips one. `tiers.complex.critic_rounds` (1) bounds the passes (older critiques are kept
  as `critique-k.md`), `tiers.complex.reviewers` adds lenses. New internal stage `critique`, published as `spec`
  (`spec · critique`).
- References and images: `references:` in the front matter (repo paths, folders, globs) and images in
  `docs/features/assets/NNN-<name>.<ext>` or linked in the feature's text are recorded at `create` (`references`,
  `images` in `job.json`) and passed to intake, the spec writer, the spec critic and the builder on the paths
  line (`References: …. Images: ….`). `/factory check` validates them (relative repo paths that match a file,
  linked images present, only images in `assets/`) and prints `complexity:` and `references:` lines.
- Both orchestration paths follow the tier: SKILL.md section 3 and the copilot `drive` loop (a `spec-critic`
  Copilot agent is rendered with the others).
- Status: `factory-status/v1` gains an optional `tier`. Additive: the schema name is unchanged.
- Config: `tiers.enabled`, `tiers.default`, `tiers.quick.reviewers`, `tiers.complex.critic_rounds`,
  `tiers.complex.reviewers`, `models.spec-critic`.
- Tests: `tests/test_tiers.py` (the decision and its refusals, the quick spec, routing per tier, the critique
  format and answers, references and images, and each tier on a real git repo through the session's commands and
  through `drive` with a stub `copilot`).

## software-factory 0.11.0 — 2026-11-29

- Coding tool per feature: `claude` (Claude Code, the default) or `copilot` (GitHub Copilot CLI). `agent:` in a
  feature's front matter is live: the feature's `agent:`, else its phase's in `docs/project.yaml`
  (`phases: {<plan>/<n>: {agent: …}}`), else the project's `agent:`, else `FACTORY_DEFAULT_AGENT` or `claude`.
  `factory.py agent-for <feature>` prints the tool and where it comes from; `create` records it in `job.json`
  (`agent`, `agent_source`); `queue` marks copilot rows `agent copilot`; `check` prints an `agent:` line.
- A copilot job is driven by `factory.py drive <job>`: the stages, step lines, done commands, refusals, retries
  and timeouts of SKILL.md section 3, by script, with every agent step run by `factory.py run-step <job> <step>
  --tool copilot`: `agents/<role>.md` rendered as a Copilot CLI custom agent in `$COPILOT_HOME/agents/`
  (`factory.py copilot-agents`), one `copilot -p` per step with `--no-ask-user`, `--allow-all-tools` and the deny
  rules as `--deny-tool` patterns, `--secret-env-vars` for the tokens, `--add-dir` limited to the plugin, the repo,
  the job folder and the worktree, and the JSONL log and transcript in `.factory/jobs/<job>/copilot/`. Around each
  step: a `gh` shim that refuses merges, git config that sends the step's pushes nowhere, a merge scan of the log,
  and a check for Copilot `Co-authored-by` trailers; a merge call or a trailer stops the job at `needs-human`.
  `factory.py copilot-check` (and `drive`/`run-step` first) needs the CLI, `COPILOT_GITHUB_TOKEN` in a
  non-interactive run (no fallback to Claude Code) and `"includeCoAuthoredBy": false`. The reviewers of a round run
  one after another under Copilot. The Claude Code path is unchanged.
- Config: `copilot.models` (the job's model names mapped to Copilot model ids; empty keeps Copilot's default) and
  `copilot.step_timeout_minutes` (60).
- `reference/copilot-cli.md`: what the copilot path relies on, with sources (headless login: a user-owned
  fine-grained token with the Copilot Requests permission, so not the org-owned owner token).
- Tests: `tests/test_coding_tool.py` (resolution order and the `phases:` forms, the rendered agents and their tools,
  the command line and deny rules, merge calls in a log, the trailer setting, and `drive` on real git repos with a
  stub `copilot` and `gh`: intake to `recommended`, a failed step retried, a merge call stopped, no token refused
  before anything runs, a claude job not driven).

## software-factory 0.10.0 — 2026-11-29

- Jira issue keys. A job can work a Jira issue: `factory.py create <feature> --issue-key KEY [--issue-url URL]`,
  or `FACTORY_ISSUE_KEY` (with `FACTORY_ISSUE_URL`, `FACTORY_ISSUE_SUBTASKS` and `FACTORY_ISSUE_FEATURE`, which
  limits the key to one feature) in the environment. The key is kept in `job.json`; the branch is
  `factory/NNN-KEY-slug` (still `factory/NNN-*`), the commits `factory.py` makes start `KEY: `, the builder,
  resolver and insights agents get `Issue: KEY.` in their prompt line and start their commit subjects with it, the
  PR title starts `KEY ` and the PR body links the issue (only the key when no URL is known) and its sub-task keys.
  GitHub for Jira's Development panel then lists the branch, commits and PR. Without a key nothing changes.
- Feature sub-tasks in QA. The feature's sub-tasks (its `subtasks:` list, else its top-level `## Done when`
  bullets, by the same rule as portfolio-map) are listed in the QA prompt, and `qa.md` reports each under
  `## Feature sub-tasks` (`1. [x] <sub-task> — criteria 1, 3`). `qa-done` refuses a report that leaves the section
  out, skips a sub-task, or ticks one without naming criteria that passed; the sub-tasks don't change the verdict.
- Status: `factory-status/v1` gains optional `issue_key`, `subtasks_done` (1-based indices of the feature's
  sub-tasks the newest `qa.md` ticks) and `subtasks_total`. Additive: the schema name is unchanged. portfolio-map's
  Jira sync closes those Sub-tasks.
- Tests: `tests/test_issue_keys.py` (names with and without a key, the env and the flag, the PR title and body on a
  real git repo with a stub `gh`, the sub-task parser, the qa.md section and its refusals, the status fields).

## software-factory 0.9.0 — 2026-11-29

- Memory. Each repo keeps its jobs' lessons in `docs/memory/`: `gotchas.md`, `co-changes.md`, `patterns.md` and a
  `README.md` (templates in `templates/memory/`, format in `reference/memory-format.md`). Entries are
  `### G-1 <title>` headings with `date`, `source` (job and PR), optional `components` (ids from
  `docs/project.yaml`), `paths`, `keywords` and `used`, and at most six lines of text. Each file has a line budget
  (`memory.budget_lines`, 120): over it, the least used and oldest entries are dropped.
- An `insights` stage between a passing review round and the approver. The new `insights` agent (`agents/insights.md`,
  `models.insights`, Sonnet) reads the job's history and diff and commits the lessons a later job would need to
  `docs/memory/` as one commit on the job's branch, or nothing, and writes `insights.md`
  (`INSIGHTS: UPDATED | NONE`). `factory.py insights-done` checks the commit (one, on the reviewed head, only
  `docs/memory/`), the format and each new entry's source, counts `used`, prunes to the budget, runs the checks and
  pushes; → `approve`. Memory never holds a job back: failing checks drop the commit, recovery skips the step after
  its retries, and `factory.py insights-skip` skips it by hand. Published as stage `review` (description
  `review · insights`), so `factory-status/v1` readers need no change.
- Prediction. `factory.py prompt <job> intake|builder` adds a "Before you start" checklist of the memory entries that
  match the feature's component, the files the feature and spec name, or an entry's keywords (plain matching),
  also written to the job's `checklist.md` (`memory.checklist_max`, 8). The builder answers each item under
  `## Before you start` in `build.md`, and `advance … gate` refuses a `build.md` that skips one. `/factory check`
  writes one for intake's preflight.
- New commands: `factory.py insights-done`, `insights-skip`, `memory-check [<dir>]` (validate a `docs/memory/`
  folder) and `checklist <job or feature file>`. `/factory init` also writes `docs/memory/`. Config: `memory.enabled`
  (true), `memory.budget_lines` (120), `memory.checklist_max` (8), `models.insights` (sonnet). Tests:
  `tests/test_memory.py`, including two features in a row on a real git repo where the second gets the first's
  lesson in its builder prompt.

## software-factory 0.8.0 — 2026-11-29

- Conflict resolver. When the gate finds the job's branch conflicts with its base, the job goes to a new `resolve`
  stage instead of back to the builder, without using a round: `factory.py` merges the base into the branch in
  the job's worktree (`git merge --no-commit`, never a rebase, so every push stays a normal push), records the
  conflicted files and writes `resolve-context.md` (the commits and PR titles on each side). The new `resolver`
  agent (`agents/resolver.md`, `models.resolver`, Opus) resolves each file keeping both sides' intent, commits the
  merge, runs `.factory/checks.sh` and writes `resolve.md` (per file: what each side changed, the resolution, a
  confidence).
- `factory.py resolve-done <job>` checks the merge commit is the one it started, that no conflict markers are
  left and that the checks pass, then pushes the branch and sends the job back to the gate. `RESOLVE: UNRESOLVED`,
  a `low` confidence, or checks still failing after `resolve.retries` (2) more tries → `needs-human`, with the
  merge undone (the attempt kept on the local branch `factory-resolve/<job>`) and nothing pushed.
- `factory.py update <job>` (`/factory update`) for a PR waiting for the owner (`recommended`, `needs-human`) that
  fell behind or conflicts after other merges: a clean merge is committed, checked and pushed; a conflict goes
  to the resolver. The PR stays where it was: back to its stage with the approver's verdict kept when only the
  conflict hunks changed, otherwise through the gate, QA, reviewers and approver again with a fresh round budget.
  Never a merge of the PR; the never-merge guards are unchanged.
- Published status: stage `resolve` (commit status `pending`) while the resolver works. Readers that don't know
  it should show it as `gate`.
- Config: `resolve.enabled` (default true; false keeps the old gate failure), `resolve.retries` (2),
  `models.resolver` (opus), `recovery.resolve_timeout_minutes` (30). The resolver step has the same retry,
  backoff and timeout recovery as the others; a gate's resolve that gave up is recovered by running the gate
  again.
- Untracked files in a worktree (what the checks leave, such as `__pycache__/`) no longer block a merge of the
  base.
- The builder, reviewers and approver read `resolve.md` when there is one. Tests: `tests/test_resolve.py` (real git
  repos, a stub `gh`, and a check that no `gh` call in any resolve flow merges).

## software-factory 0.7.0 — 2026-11-29

- A `qa` stage between a passing gate and the reviewers. The new `qa` agent (`agents/qa.md`, Sonnet by default,
  `models.qa`) exercises every numbered acceptance criterion in `spec.md`: the command or tests that cover it, the
  app or CLI on the job's own port, Playwright for a page when the repo has it (`qa.ui`: `auto`, `playwright` or
  `none`; `qa.commands` for how to run the app). It writes `round-N/qa.md` with one line per criterion,
  `N. [x]|[ ] <criterion> — <evidence>`, and screenshots next to it.
- `factory.py qa-done <job>` checks the report against the spec (every criterion, in order, each with evidence;
  the verdict matching the boxes) and moves the job: all `[x]` → `review`, any `[ ]` → `build` with the report as
  the next round's input (counted against `max_rounds`), or `needs-human` when the rounds are used up. The gate
  moves a passing job to `qa`; `qa.enabled: false` keeps the old gate → review flow.
- The published status shows `stage: qa`, and `subtasks.done` counts the criteria the newest `qa.md` marks `[x]`
  (`build.md` before QA has run, as before). The builder, reviewers and approver read `qa.md`.
- Recovery. `factory.py started <job> <step>` records when an agent step starts; `factory.py retry <job> <step>`
  counts a failed step (rate limit, API error, no output file) and sets the next attempt after
  `recovery.backoff_minutes` (1, 5, 15), up to `recovery.retries` (3), then `needs-human`; `factory.py wait`
  sleeps until it is due. `factory.py watch` reports a builder past `recovery.build_timeout_minutes` (60) or QA
  past `recovery.qa_timeout_minutes` (30); `factory.py timeout` records it, writes the agent's last state to
  `round-N/timeout-<step>-k.md` and allows one more attempt, then `needs-human`. Every retry and timeout is in
  the job's history. `factory.py recover <job>` (`/factory recover`) sends a job recovery gave up on back to its
  stage. The orchestrator's rules for all of it, including non-interactive runs, are in `SKILL.md` section 3a.
- `/factory check`'s feature format notes how to write **Done when** lines that QA can exercise.
- Tests: `tests/test_qa_recovery.py`.

## software-factory 0.6.0 — 2026-11-29

- Plans, phases and sub-tasks in the feature format (`reference/feature-format.md`): an optional `phase:`
  names the plan phase a feature delivers, as `<plan slug>/<phase number>` (`plan/11`, `blog-ux/2`: the plan
  file's stem and the number its Progress row starts with), and an optional `subtasks:` lists the feature's
  sub-tasks as plain strings; without it, the `## Done when` bullets are the sub-tasks. portfolio-map's Plan
  view and its Jira sync read them (repo = Epic, phase = Story, feature = Task, sub-task = Sub-task), with the
  ids `<repo>/phase/<plan slug>/<n>`, `<repo>/feature/<NNN>` and `<repo>/feature/<NNN>/subtask/<i>`.
- Reserved for later: `agent:` (`claude` or `copilot`, the coding tool for the feature) and a `## Work log`
  section (terminal session summaries). Both are accepted and unused.
- `/factory check` (`feature_problems`) checks the shape of `phase:`, that `subtasks:` is a non-empty list of
  plain strings (block or `[a, b]` form; an unquoted `a: b`, number or boolean is refused), and that `agent:`
  is `claude` or `copilot`. Tests: `plugins/software-factory/tests/test_feature_format.py`.
- The feature template and the plans README mention `phase:` and `subtasks:`.

## software-factory 0.5.0 — 2026-11-29

- The factory refuses to merge in code. `factory.py merge …` always exits 1 with `REFUSED: the software
  factory never merges`, and every `gh` call `factory.py` makes is checked first: `gh pr merge`, a REST
  `pulls/<n>/merge` or `merges` call, and the GraphQL `mergePullRequest`, `enablePullRequestAutoMerge` and
  `mergeBranch` mutations are refused before they run. A session's token may now be the owner's own
  (homelab-gitops ADR 0128), which GitHub Free lets merge a private repo's pull requests.
- The README's *Never merges* lists the deny rules a session that runs `/factory` should have, and the
  orchestrator's rules name the merge calls it must never make.
- Tests: `tests/test_never_merge.py`.

## software-factory 0.4.0 — 2026-11-29

- Job status on the pull request. Once a job has a PR, every stage change (and finish, feedback and reject)
  publishes its status there, so a board can show jobs that ran on a CI runner, whose `.factory/jobs/` is gone:
  a commit status `factory` on the PR head (`pending` while running, `success` on recommend, `failure` when it
  needs you or was rejected, `error` when `factory.py` crashed; description like `build · round 2/3 · 3/5
  subtasks`) and one PR comment, edited in place, starting with `<!-- portfolio-factory-status -->` and holding a
  `factory-status/v1` JSON block (job, feature, branch, stage, round, subtasks, outcome, updated, trace URL).
- Best effort through `gh api`: a failure is a warning and never fails the job. Config `publish_status` (default
  `true`) turns it off; `factory.py publish <job>` publishes again; `FACTORY_PUBLISH_DRY_RUN=1` prints instead of
  sending.
- Commit statuses rather than a check run: the Checks API takes only GitHub App tokens, and the factory runs with
  the owner's token.
- First tests for the plugin: `plugins/software-factory/tests/test_status.py` (unittest, stdlib only).

## interactive-diagrams 1.12.0 — 2026-11-24

- The sidebar opens folded on every page load (to the strip of zoom, Fit and fullscreen buttons), so
  the canvas has the room; the reader's earlier choice is no longer remembered. Fullscreen unfolds it,
  and leaving fullscreen puts it back as it was.
- Fix: with the player box open, entering fullscreen zoomed to a negative scale and the diagram
  vanished. The camera still framed steps for the old corner box (the room left of it); it now frames
  them in the room above the full-width box.
- `preview.cjs` checks that the sidebar opens folded, that fullscreen unfolds it and shows the diagram,
  and that leaving fullscreen folds it again.

## interactive-diagrams 1.11.0 — 2026-11-24

- The player box spans the bottom of the canvas: the description takes the width on the left and the
  box grows with it (up to a cap, then it scrolls); the controls sit on the right in a 2 x 4 grid with
  the mode and Details toggles under it, and the close button is in the box's corner. On a phone the
  controls are a row under the description. With a side panel open the box sits left of it while the
  canvas leaves it 460px, otherwise over the panel's foot.
- A packet rests on its target for 2 s (at 1x) when its hop ends, breathing softly, so it can be
  pressed and inspected; Play waits for it before the next hop.
- Drag lock: a hand at the foot of the sidebar, beside the zoom lock, or `drag_lock: true`. While it is
  on, dragging and the arrow keys don't pan, and use cases don't move the camera to each step, to the
  outcome or back at the end: the packets travel across the view the reader framed. Zoom and Fit work.
- Lock mode keeps a use case at two steps or more. When every hop of a use case stays inside one closed
  component (at level 0 a whole use case can sit inside "Homelab"), grouping would leave a single card
  and Play would have nothing to step through; such a use case now plays every step on its own.
- `preview.cjs` checks, in lock mode at every level, that no use case of two or more steps becomes one;
  that the box spans the canvas with the controls beside the description in 2 rows; that a packet
  rests about 2 s on its target; and that with drag lock on, dragging, the arrow keys and Play leave
  the view where it was. Its outcome check waits up to 70 s, as each hop now rests 2 s.

## interactive-diagrams 1.10.0 — 2026-11-23

- Lock mode groups steps by the closed components of the reader's layout. Consecutive steps whose every
  hop starts and ends inside the same closed component (the ones that only pulse it) play as one step:
  one card, "Inside Backend · 3 steps", lists each step's title and text (each `detail` with Details on);
  the `n/N` count and the use case's step count in the menu drop to match; the banner line names the
  step that is moving; the packet inspector has a tab for every hop of the group; auto-play stays long
  enough to read the list. Opening the component, a deeper level, or unlocking shows every step again,
  and the player keeps its place. Unlocked, use cases open components and play every step as before.
- Each hop keeps its own packet (`packets` on its step), so a grouped step's inspector shows them all.
- `preview.cjs` checks, in lock mode, that a use case with such steps is shorter, that its card lists
  the grouped steps with the right count, and that unlocking plays every step again.
- `preview.cjs`: the press on a moving packet hit-tests and presses in the same tick. A click sent a
  round trip later could land behind the packet, so the check failed about one run in three.

## interactive-diagrams 1.9.0 — 2026-11-23

- The use-case pointer is now a packet: a small frame with a header strip and the arrow's protocol on
  it (`HTTPS`, `gRPC`, `Redis` …), upright so it reads on any arrow, with a chevron showing which way it
  travels; requests in `accent2`, replies green.
- Packet inspector. A press on a moving packet, or the new magnifier in the player's controls, pauses
  the use case and opens the side panel on that step's hops (a tab per hop), layer by layer: Network,
  Transport (TCP/UDP and ports), Security (TLS/mTLS and its certificates, or why there is none),
  Application (the protocol's message, then the packet's own first line and headers) and Payload (the
  body, its size, Copy). The step counts as reached, so Next and Play continue from the next one; the
  inspector follows the steps until another panel opens.
- When the canvas has no room for the player box beside an open side panel (a blog post's column, a
  phone), the box sits over the panel's foot and the panel gets that much room at its bottom, so the
  controls stay usable and all of the panel's content still scrolls into view.
- New optional keys: `packets` on a step (`{<edge id> | ~<edge id>: packet}`) and `packet` / `reply` on an
  arrow, each `{summary, line, headers, body, lang, note, source, illustrative}`. Without them every hop
  still shows the layers its arrow describes. `validate.py` checks the keys, that each `packets` key is a
  hop of its step, asks for `source` or `illustrative: true`, and rejects anything that looks like a live
  token or key. The web-shop example records five packets.
- `build.py` adds the Inspect button to the controls; `preview.cjs` checks the packet's shape, pressing a
  moving packet, Inspect, a recorded packet's content and that the inspector follows the next step.

## interactive-diagrams 1.8.0 — 2026-11-23

- The player's controls move into the step card, which becomes a narrow box (about 22rem) in the
  canvas's bottom-right corner, instead of a drawer hanging from the top of the canvas plus a card across
  the bottom. Its head has `n/N`, the use case and a close button; then the step's title, the banner line
  and the description; the controls (play, previous, next, restart, speed, padlock, mode, Details) at its
  foot. Details makes the same box taller.
- A click on a use case in the sidebar plays it and opens the box; the box stays while the use case runs
  (also when paused) and goes 5 s after the last step, or at once with the close button, which stops the
  use case and restores the reader's layout. A single use case is now listed in the menu too, since a
  click there is how it starts.
- While the box is up, the camera frames each step in the room left of it.
- `build.py` renders the controls inside `.dgm-banner`; the `.dgm-player` drawer and `.dgm-step-n` are
  gone. `preview.cjs` checks the box: none before a use case, opened and playing on a click, in the
  bottom-right corner with the controls at its foot, the close button, open while playing, gone 5 s after
  the end.

## interactive-diagrams 1.7.2 — 2026-11-23

- Details always changes the step card. Before, it showed `detail` only on steps that had one, so on a
  diagram with a few details (wardens: 9 of 60 steps) ticking it seemed to do nothing. A step without
  `detail` now shows its `text` and then each hop it makes: from → to, protocol:port and the arrow's
  `why` (a reply whose request is in the same step is folded into it). The box is offered whenever a
  step has a `detail` or a hop. `validate.py` now names, per use case, the steps without `detail`, and
  the docs ask for `detail` on every step. `preview.cjs` checks that Details changes every step's card.

## interactive-diagrams 1.7.1 — 2026-11-23

- Play runs only the use case the reader picked: after its last step (and the outcome's pause) the player
  stops and the diagram goes back to the reader's layout, instead of moving on to the next use case.
  `loop: true` now plays the same use case again. `preview.cjs` checks that Play stops on the same use case.
- The step card shows only while a use case runs: none before it is played, every step while it plays
  or is stepped through, and it goes 5 seconds after the last step completes (the player also waits those
  5 seconds before it puts the reader's layout back). It now spans the canvas's whole width at the bottom
  (left of the side panel when one is open) instead of sitting in the middle. `preview.cjs` checks all three.

## interactive-diagrams 1.7.0 — 2026-11-23

- One sidebar on the left: **Levels**, **Views** and **Use cases** are collapsible menus (each head
  folds its items; the choice is remembered per diagram), and the zoom lock, zoom in, zoom out, Fit and
  fullscreen buttons sit at its foot, always in view while the menus scroll. The `«` toggle folds the
  whole sidebar to a strip that keeps those buttons. The toolbar above the diagram and the view tabs
  on top of the canvas are gone, so the canvas starts at the top.
- Zoom lock: the padlock at the sidebar's foot holds the current zoom. While it is locked the zoom
  buttons are off, Ctrl + scroll, pinch and `+`/`-` don't zoom (a hint says the zoom is locked), and the
  camera moves of levels, opening a component, Fit and use cases only pan, centred on the point they
  aimed at. Dragging still moves around. `zoom_lock: true` opens the diagram locked at its opening zoom.
- The player moved to the top of the canvas: a tab with the play state and the step `n/N` hangs from
  its top edge, and hovering it (clicking on touch, or keyboard focus) drops the controls down. They fold
  back when the pointer leaves and whenever a use case starts playing. The per-step dots are gone: the
  `n/N` count is the progress.
- One description: the caption under the canvas is gone and the step card on the canvas carries
  everything (the step's `n/N` and title, the use case's title on the right, the action line, the
  text). Before the first step the card introduces the use case. With Details on, the same card grows a
  little (wider and taller, a long `detail` scrolls inside it) instead of moving under the canvas.
- `preview.cjs` checks the sidebar (menus, a menu folding, the buttons at its foot, folding the whole
  sidebar), the zoom lock, the player drawer (closed by default, opens on hover, folds while playing)
  and the merged card, with `sidebar.png`, `player-open.png`, `zoom-locked.png` and `collapsed.png`.

## interactive-diagrams 1.6.1 — 2026-11-22

- Arrow labels no longer sit on other arrows' pills. With `layout: auto`, ELK kept room only for the
  protocol pill, beside the arrow, and the renderer then drew the pill on the line with the text label
  18px above it, so two close parallel arrows collided: in the web-shop example's level 0 the "paid"
  label of the Payments webhook covered the "HTTPS :443" pill of the charge arrow. ELK now keeps an
  inline box centered on the line that holds the pill and its label, and both layouts place pills and
  labels with one pass (`placeLabels`) that checks each label as its own box, as wide as its text,
  against components and every pill and label placed before; a label on an arrow without a pill is
  placed the same way. The stable layout (the default) keeps its component positions.

## software-factory 0.3.0 — 2026-11-21

- `/factory init` also writes `docs/plans/README.md` (from the new `templates/plans-README.md`), so every repo keeps
  its plans in the same folder: one file per plan, each with a Progress table whose rows link the feature files that
  deliver them. A plan already kept elsewhere (often a single `docs/plan.md`) stays where it is and the README links
  it. `factory.py init-check` reports a missing `docs/plans`.

## interactive-diagrams 1.6.0 — 2026-11-21

- Bands for flow diagrams: `bands:` (top level or a group) lists horizontal swimlanes, `band:` puts a
  component in one. The main band keeps the main path in rows; every other band is a single row in the
  order written, each component slid under the components it connects to, so arrows run straight down
  between bands instead of converging in the middle of the main row. Labelled top-level bands are drawn
  as swimlanes with a header column (light and dark), and Fit includes them.
- Hubs: in a flow container with no `band:` set, a component that receives arrows from 3 or more
  siblings and leads to at most one moves to its own band below the main path (`hubs: false` keeps
  it in place).
- The validator checks `bands`, `band` and `hubs`.

## interactive-diagrams 1.5.0 — 2026-11-21

- `arrange: flow` (top level, or `arrange:` on one group): components are laid out like a flowchart
  page instead of by their arrows: in the order they are written, left to right in rows of `cols`, rows
  top to bottom, every row top-aligned. The top level defaults to one row, a group to rows of up to 4.
  An opened group grows right and down from its closed box, pushing the rest of its row right and the
  rows below down; closing it restores the layout exactly. For process maps, where ELK's layered
  placement put the phases on a staircase because of the arrows that skip ahead or loop back.
  Stable layout only; the default stays `layered`. The validator checks `arrange` and `cols`.

## software-factory 0.2.0 — 2026-11-20

- `/factory check <feature>` (`factory.py check`): is a feature ready to run with nobody to ask? It checks
  the fixed rules (frontmatter, `status: ready`, non-empty What, Why and Done when, a `component:` that is
  in `docs/project.yaml`, the repo set up for the factory), then runs intake as a preflight
  (`Mode: preflight`) that asks every question an unattended run would have to guess. Nothing is written
  to the repo and no job is created.
- Non-interactive runs: with `FACTORY_NON_INTERACTIVE=1`, `factory.py queue` prints `mode non-interactive`,
  every agent prompt line ends with `Mode: non-interactive`, intake and the builder decide with stated
  `## Assumptions` instead of asking or blocking, and the orchestrator never waits for a reply. For the
  homelab's label-triggered CI (homelab-gitops `portfolio-tasks.yaml`).
- Feature files may name a `component:` and the extra `plugins:` a CI run should load.

## interactive-diagrams 1.4.1 — 2026-11-20

- Stable layout: opening a component inside an open group no longer moves that group back to its base
  position. Before, the component opened last and its open ancestors were pinned at their base centers,
  so when a level opened several groups at once (and one had been pushed aside), opening a component
  in the pushed group sent it back and pushed its neighbours the other way: on 4 of 7 blog diagrams,
  opening some components put a neighbour on its other side. The layout is now replayed in the order
  components were opened, each step starting from the one before, so a box pushed earlier stays where
  it is. Closing still restores the layout exactly.

## interactive-diagrams 1.4.0 — 2026-11-20

- Stable layout, the new default for every level: opening or closing a component no longer lays out the
  whole diagram again. Each container's children are placed once (ELK, as closed components, with
  every arrow lifted to them); an opened component grows around its own center and only the components
  it would touch are pushed straight away from it, cascading outward. The component you opened stays
  at the same place on screen: the camera doesn't pan, and zooms out around it only if it no longer
  fits. Closing it puts everything back exactly.
- New orthogonal arrow router for the stable layout (A* around the components, fewest bends, parallel
  arrows in their own lanes) and pill placement that avoids other pills and components. An arrow's
  label now sits just above its pill.
- `layout: auto` keeps the old behaviour (full ELK relayout on every change). `map:` diagrams are
  unchanged.
- `preview.cjs` checks the stable layout: the opened component stays put on screen, the others stay
  on their side of it, and closing it restores every position.

## software-factory 0.1.1 — 2026-11-19

- `/factory run` trusts the queue: a `new` row becomes a job and a `resume` row is driven from its stage. The orchestrator no longer guesses from git
  history that a feature is already built (the commit that added the feature file named it, so the first
  real run on a repo started nothing). Intake still rejects a feature that already exists.
- The skill writes the script's full command each time instead of `F="python3 …"; $F …`, which doesn't
  split into words in zsh.

## software-factory 0.1.0 — 2026-11-19

- New plugin. `/factory` (skill `software-factory:factory`) runs feature files from `docs/features/`
  through intake → spec → build → gate → routed reviewers → approver, and ends each as a reviewed pull
  request that you merge; the factory never merges.
- Agents: `intake`, `spec-writer`, `builder`, `reviewer` (lenses `code`, `security`, `ui`, `infra`,
  `docs`), `approver`.
- `scripts/factory.py`: the only writer of job state; refuses illegal moves; worktrees, the gate
  (`.factory/checks.sh`, protected paths, merge conflicts), push and draft PR, `escalate_paths`, sync.
- Standard formats: feature files (`reference/feature-format.md`) and per-repo `.factory/`
  (`reference/repo-setup.md`).

## interactive-diagrams 1.3.0 — 2026-11-10

- Step card with Details on: the card moves out of the canvas and sits under it at the figure's full
  width, shows the whole description without a scroll box and covers no component (the camera no
  longer keeps room for it). With Details off it floats at the canvas bottom as before. In full
  screen a long description scrolls inside the card.
- `reference/stories.md`: how to write `detail` for a semi-technical reader (What happens / Why it
  matters / How, the function named in `code`, terms explained, gaps stated) and `details: true`.
- `preview.cjs`: checks the card sits under the canvas at full width with Details on, and back on the
  canvas with it off.

## interactive-diagrams 1.2.0 — 2026-11-09

- Step card: the banner at the bottom of the canvas becomes a card with the step's number and title,
  the banner line (`action`, then the outcome) and its description. The caption under the canvas now
  shows the use case's title and summary.
- `detail` on a step: 3 to 10 lines of Markdown, shown on the card instead of `text` when the reader
  ticks **Details** in the player. `details: true` starts ticked; the reader's choice is remembered in
  their browser. With Details on, auto-play stays long enough to read each detail (about 250 words a
  minute, at most 25 s, scaled by the speed button).
- The camera frames each step's components above the card.
- `validate.py`: `details` must be true or false; `detail` length (3 to 10 lines, under ~160 words),
  not a copy of `text`; a use case with no `detail` warns.
- `preview.cjs`: checks the card's title and description, ticks Details on a step with `detail` and
  saves `step-details.png`.
- `examples/web-shop`: `detail` on six steps.

## interactive-diagrams 1.1.0 — 2026-11-09

- Lock mode for use cases: a padlock in the player (or `lock: true` in `diagram.yml`) plays every
  use case on the reader's layout (their level, the components they opened, their view tab). Nothing
  opens or closes; the camera still moves to each step. A hop inside a closed component, or on an
  arrow the tab hides, pulses that component and the banner says so ("· inside Shop platform").
- Turning lock on in the middle of a use case puts the reader's layout back and keeps playing.
- `validate.py`: `lock` and `loop` must be true or false; `lock` without use cases warns.
- `preview.cjs`: a lock-mode check (level 1 + one group opened by hand) and `step-locked.png`.

## interactive-diagrams 1.0.0 — 2026-10-28

- First release, made generic from the Cloudutsuk blog's `cloudutsuk-diagram` skill.
- Three tiered skills: `diagram-level-1` (structure), `diagram-level-2` (connections: certificates,
  exchange cards, view tabs), `diagram-level-3` (stories: use cases, geo map).
- `scripts/build.py`: YAML → one self-contained HTML page (engine, styles, data and local logos
  inlined; `si:<slug>` for Simple Icons logos).
- `scripts/validate.py --level N`: checks what each tier promises; reads its tables from the engine.
- `scripts/preview.cjs`: browser check in light, dark and phone views, with screenshots.
- Starter templates per level and a complete example (`examples/web-shop`).
