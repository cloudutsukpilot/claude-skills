# Feature files: the factory's queue

A repo keeps its work in one of two layouts. **`epic/`** (portfolio-map's `portfolio/v2`, homelab-gitops ADR 0129):
one task file per piece of work in its phase's folder, see [Tasks in epic/](#tasks-in-epic) at the end.
**`docs/features/`** (`portfolio/v1`), the original queue, described first; the factory reads both until every repo
has moved to `epic/` (portfolio-map's plan `epic-layout`, phase 6).

Every repo on `docs/features/` keeps its feature requests in one folder, one Markdown file per feature:

```
docs/
  features/
    README.md                   optional: a line saying what this folder is
    001-reading-time.md
    002-not-found-page.md
    assets/                     optional: images for a feature, named <NNN>-<name>.<ext>
      001-sketch.png
  plans/                        one file per plan (README from /factory init); a Progress row links the feature file
```

Number features in order (`001`, `002`, …) with a short kebab-case slug. The number and slug never
change; the factory names the job, the branch (`factory/<number>-<slug>`, or `factory/<number>-<KEY>-<slug>` when the job works a Jira issue) and the worktree after them.

## The file

```markdown
---
title: Show reading time on blog posts
status: ready
plan: docs/plans/blog-ux.md
phase: blog-ux/2
priority: 2
complexity: quick
references:
  - _layouts/post.html
  - _includes/*.html
---

## What
What should exist when this is done, from the point of view of whoever uses it.

## Why
The problem it solves, or the plan step it delivers.

## Done when
Optional. Observable checks you already know you want, one per line.

## Notes
Optional. Pointers: files, earlier PRs, constraints, things not to touch.
```

| Field | Required | Meaning |
|---|---|---|
| `title` | yes | One line. |
| `status` | yes | See below. |
| `plan` | no | Path of the plan doc this feature delivers, relative to the repo root. |
| `priority` | no | Integer; lower runs first. Without it, the number decides. |
| `component` | no | The component id in `docs/project.yaml` (portfolio-map's manifest) this feature belongs to. `/factory check` refuses an id that isn't there. Lessons in `docs/memory/` tagged with it reach intake and the builder as the "Before you start" checklist ([memory-format.md](memory-format.md)). |
| `plugins` | no | Extra Claude Code plugins a CI run loads for this feature, as a list (`[interactive-diagrams]`). The CI workflow loads only plugins its profile allows. |
| `phase` | no | The plan phase this feature delivers, as `<plan slug>/<phase number>`: `plan/11`, `blog-ux/2`. See *Plans, phases and sub-tasks*. |
| `subtasks` | no | The feature's sub-tasks, as a list of strings. Without it, the bullets under `## Done when` are the sub-tasks. |
| `complexity` | no | A hint for the tier: `quick`, `standard` or `complex`. Intake decides the tier and may override the hint, saying why. See *Complexity tiers*. |
| `type` | no | `feature` (the default) or `bug`. A bug job commits a failing reproduce test before the fix, and the gate checks it fails before and passes after; give the steps in a `## Reproduce` section (what you do, what happens, what should happen). See *Bug jobs* in [specs-format.md](specs-format.md). Task files in `epic/` take it too. |
| `references` | no | Files the factory should read with the feature: a list of repo paths, folders (`docs/adr/`) and globs (`src/board/*.tsx`; `*` also crosses `/`), relative to the repo root. They reach intake, the spec writer, the spec critic and the builder. `/factory check` refuses an entry that is absolute, a URL, leaves the repo (`..`) or matches no file. |
| `agent` | no | The coding tool that works this feature: `claude` (Claude Code, the default) or `copilot` (GitHub Copilot CLI). Without it the feature takes its phase's tool (`phases: {<plan>/<n>: {agent: …}}` in `docs/project.yaml`), else the project's (`agent:` there), else `claude`. `factory.py agent-for <feature>` prints the tool and where it comes from; a copilot job is driven by `factory.py drive` (README, *Coding tool*). |

## Complexity tiers

`complexity:` is a hint; intake decides the tier, writes it in `intake.md` (`TIER:` and a `## Tier` reason) and
`job.json` (`tier`, `tier_source`, `tier_reason`):

- **quick**: a small, low-risk change with checks you can name now. No spec writer: the factory writes a short
  spec from intake's acceptance criteria, else from this file's `## Done when` bullets, so write them as checks.
  Only the code lens reviews it (configurable); QA still runs every criterion. Not for anything with risk above
  `low` or a security surface: such a feature runs as `standard` even with a quick hint.
- **standard**: the full flow. The default without a hint.
- **complex**: the full spec, then a plan (`plan.md`, the planner), then a spec critic (gaps, untestable
  criteria, missing edge cases, risky assumptions, contradictions with the living specs, broken principles) and one
  revision of the spec and the plan before the build.

Every spec the spec writer writes cites, per acceptance criterion, the requirements it shows and covers each of this
file's `## Done when` checks (or says why one is out of scope): write the checks so each can be covered. The format
is in [specs-format.md](specs-format.md).

## Images

Keep a feature's images (a sketch, a screenshot of the bug, a mock-up) next to it, in
`docs/features/assets/<NNN>-<name>.<ext>` with the feature's number (`.png`, `.jpg`, `.jpeg`, `.gif`, `.webp`,
`.svg`), committed in the feature's own PR. The factory finds them by the number; link them in the text too when
it helps (`![sketch](assets/001-sketch.png)`, relative to the feature file). They reach the same agents as
`references:`. `/factory check` refuses a linked image that isn't in the repo and a file in `assets/` with the
feature's number that isn't an image. Keep them small (a few hundred KB): they live in the repo's history.

A `## Work log` section is **reserved**: a later version writes a summary there of each terminal session
on the feature (the request, what changed, the steps and their results). The factory ignores it, and so do
its checks.

Only `## What` is required in the body. Write it like an issue: the factory's intake reads it, may
narrow it to a first slice that fits one pull request, and asks when only you can decide something.

A feature that runs **unattended** (CI, or `FACTORY_NON_INTERACTIVE=1`) also needs `## Why` and a
`## Done when` with checks a reviewer can verify, because nobody can answer intake's questions during the
run.

Name the files and folders you know the feature touches (in `## Notes`, in backticks): the "Before you start"
checklist matches them against the paths of earlier lessons in `docs/memory/`, as it does the spec's.

Write each **Done when** line as something a person could do and see: "`npm test` passes", "`/settings` shows
a theme toggle, and the choice survives a reload", "`mytool --help` lists `export`". The spec turns them into
numbered acceptance criteria, and the QA step runs every one of them (a command, the app on its own port,
Playwright for a page) before any reviewer looks: a line like "works well" or "is clean" can't be exercised
and fails QA. `/factory check <feature>` checks this, and runs intake as a preflight that asks its questions
now, while you can answer them in the file. Each question comes with its options and a recommended answer
(0.17.0). Answer in the body, or in a `## Comments` entry headed "Answers to intake's questions" (portfolio-map's
*Answer…* writes one): intake reads both the next time.

## Status

| Status | Who sets it | Meaning |
|---|---|---|
| `draft` | you | Being written. The factory ignores it, unless the owner marks it ready on portfolio-map's board (below). |
| `ready` | you | Queued. `/factory run` picks it up. **Only `ready` on the base branch runs**: setting it is your approval to spend a job on it. A `draft` the owner marks ready on portfolio-map's board runs too, with the approval passed as `--approved-by` (below). |
| `done` | the factory's PR | The builder sets it, and adds a `## Factory` section (job id, date, what was built and what was left out), in the feature's own pull request. Merging the PR closes the feature. |
| `rejected` | you | Won't do. Add one line under `## Notes` saying why. |

While a job runs, its state (intake, building, waiting for you) lives in the job, not in this file:
`/factory status` shows it. The factory never edits a feature file on the base branch.

**Marked ready on the board.** portfolio-map's board keeps the owner's *Ready* itself (homelab-gitops ADR 0132):
the file isn't changed and no PR is opened. The board passes the approval to the factory instead, as
`factory.py create <feature> --approved-by <login> [--approved-at <ISO-8601 UTC>]` (through
`/factory run <feature> --approved-by <login>`), and `check` takes the same flag. With it a task file needs only
`status: todo` and a feature file `status: draft` or `ready`; `done`, `rejected`, `in-progress` and `blocked` are
still refused, and so is a file that isn't on the base branch or already has a job. The login is a GitHub login
(letters, digits and single inner hyphens, at most 39) and the time, UTC and not in the future, defaults to now. `job.json` keeps `approval: {"by": "<login>",
"at": "<YYYY-MM-DDTHH:MM:SSZ>", "source": "board"}` (`{"source": "file"}` when the file's own `ready` started it;
a job from before 0.16.0 has none; the job's `factory-status/v1` comment publishes it as `approval: {"by", "at"}`, so
a job adopted on another checkout keeps it), and the PR body and a task's `factory` comment carry the line
`Marked ready on the board by @<login> at <YYYY-MM-DD HH:MM> UTC.` `factory.py queue` never lists such a file: only
a run named for it with the approval builds it.

## Plans, phases and sub-tasks

A repo's plans are Markdown files: `docs/plan.md`, and any others that `docs/project.yaml` lists under
`plans:` (portfolio-map's manifest). Each phase of a plan is a row of the first table under its
`## Progress` heading, and its id is **`<plan slug>/<number>`**:

- the slug is the plan file's name without `.md` (`plan` for `docs/plan.md`, `blog-ux` for
  `docs/plans/blog-ux.md`);
- the number is the one the row's first column starts with (`13. Owner identity` → `13`; `[001 Argo CD](…)` →
  `1`; `Phase 3: …` → `3`; `2b …` → `2b`), or the `#` column when the table has one. Rows that share a number are
  one phase.

A `## Phases` or `## Steps` table with the same numbers adds each phase's description (its sub-topics) and
**Done when**.

```markdown
---
title: Phase ids in the parser
status: draft
phase: plan/14
subtasks:
  - Parse the Progress table
  - "Ids: stable across syncs"
---
```

`subtasks:` is a YAML list of plain strings (quote one that has a colon or is only a number). Leave it out
and the top-level bullets under `## Done when` are the sub-tasks, in order. Trackers that mirror the plan
(portfolio-map's Jira sync) use the ids `<repo>/phase/<plan slug>/<n>`, `<repo>/feature/<NNN>` and
`<repo>/feature/<NNN>/subtask/<i>`, so a sub-task's id is its position in the list.

`/factory check` checks the shape of `phase:`, `subtasks:`, `agent:` and `complexity:`, and that `references:` and
the images exist. It doesn't check that the phase
exists in the plan: portfolio-map does that, and shows a feature whose phase is unknown under *Unassigned*.

## Linking from a plan

A plan's Progress table points at the feature files that deliver each step:

```markdown
| 2. Reading time | In progress | #41 | [feature 001](../features/001-reading-time.md) |
```

## A feature that needs other repos

A job works in one repo. When a feature needs changes in another repo, write a feature file there too
and say in `## Notes` which feature it pairs with. Intake reports cross-repo needs it finds.

## Tasks in epic/

A repo whose `docs/project.yaml` says `schema: portfolio/v2` keeps its plan and its work in `epic/` at the repo root,
in portfolio-map's `portfolio-epic/v1` format (its `docs/reference/epic-format.md` has every rule; the
project-manager plugin writes and checks it):

```
epic/
  EPIC.md                       the Epic: the repo, its goals, the generated Progress table
  10-board/
    PHASE.md                    a Phase: description, Done when, `agent:` for its tasks
    003-board-columns.md        a Task: what the factory builds
    assets/003-sketch.png       the task's images
  backlog/
    PHASE.md                    tasks with no phase yet
    007-export-csv.md
```

The factory treats a task file as it treats a feature file, with these differences:

| | `docs/features/` | `epic/` task file |
|---|---|---|
| Queued | `status: ready` | `status: todo` with `ready: true` (only the owner sets it), on the base branch |
| Marked ready on the board | `status: draft` or `ready`, with `--approved-by` | `status: todo` (no `ready: true`), with `--approved-by`; never queued by a plain run |
| Job, branch, worktree | `NNN-slug` from the file name | the same: the number is unique across the repo, so `/factory run 003` and `factory/003-*` don't change when a task moves to another phase |
| Phase | `phase: <plan>/<n>` | the folder: `10-board/` is phase `10`, `backlog/` is the backlog. `phase:`, `plan:`, `subtasks:`, `id:` and `order:` are refused |
| Priority | an integer, lower first | `highest`, `high`, `medium` (the default), `low`, `lowest`; the queue runs them in that order, then by number |
| Coding tool | `agent:`, else `phases:` in docs/project.yaml, else the project's | `agent:`, else the phase's `PHASE.md` `agent:` (`factory.py agent-for` says `phase 10`), else the project's |
| Sub-tasks | `subtasks:`, else the Done when bullets | the `- [ ]` checklist under `## Done when` (every item must be a checkbox); QA reports each one |
| Images | `docs/features/assets/NNN-*` | `assets/NNN-*` in the task's phase folder |
| Required for an unattended run | What, Why, Done when | the same, plus a `component:` from docs/project.yaml |
| Closing | the builder sets `status: done` and writes `## Factory` | `factory.py` closes it in the job's branch (below); the builder leaves the file alone |

**Closing a task.** When a job ends at the approver (`factory.py finish`, recommended or escalated), `factory.py`
commits one change to the task file in the job's own branch, pushes it and only then marks the PR ready:

- `status: done`, `ready: true` removed, `updated:` today;
- the `## Done when` checks QA verified (`## Feature sub-tasks` in the last `qa.md`) ticked, `- [x]`;
- one entry appended to `## Comments`, in the format's heading:

  ```markdown
  ### 2026-11-29 16:40 UTC · @SakharamS · factory · job 003-board-columns · round 2
  Recommended for merge after round 2, tier standard: PR #12.
  Marked ready on the board by @SakharamS at 2026-11-29 15:02 UTC.
  QA ticked 2 of 3 checks.

  Built:
  - …
  ```

  The *Marked ready on the board* line is there only for a job the board started (`approval` in `job.json`).
  The login is whose account the job writes as (`FACTORY_COMMENT_LOGIN`, else gh's login, else EPIC.md's `owner`).
  The body is the approver's `## Summary` (and `## For you` when it escalates), with `#` to `###` headings turned
  into `####` and HTML removed, at most 8000 characters; the pre-push secret scan covers it;
- EPIC.md's Progress row of the task's phase: only its Status cell, set from the files (portfolio-map's rule), so
  `portfolio-map epic check` still finds the table current.

A job that stops in `needs-human` because QA or the reviews used up its rounds gets an entry too (`· needs-human`
after the round), without the status change. Each entry is written once: a heading with the same job, round and
event already in the file means nothing is added, so running `finish` again changes nothing. The Jira sync posts
each entry to the task's Sub-task once, after the owner merges the PR. Earlier entries are never edited. A
rejected job's PR is closed, so it adds nothing.
