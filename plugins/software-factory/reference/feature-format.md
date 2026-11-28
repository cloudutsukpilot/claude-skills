# Feature files: the factory's queue

Every repo keeps its feature requests in one folder, one Markdown file per feature:

```
docs/
  features/
    README.md                   optional: a line saying what this folder is
    001-reading-time.md
    002-not-found-page.md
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
| `agent` | no | The coding tool that works this feature: `claude` (Claude Code, the default) or `copilot` (GitHub Copilot CLI). Without it the feature takes its phase's tool (`phases: {<plan>/<n>: {agent: …}}` in `docs/project.yaml`), else the project's (`agent:` there), else `claude`. `factory.py agent-for <feature>` prints the tool and where it comes from; a copilot job is driven by `factory.py drive` (README, *Coding tool*). |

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
now, while you can answer them in the file.

## Status

| Status | Who sets it | Meaning |
|---|---|---|
| `draft` | you | Being written. The factory ignores it. |
| `ready` | you | Queued. `/factory run` picks it up. **Only `ready` on the base branch runs**: setting it is your approval to spend a job on it. |
| `done` | the factory's PR | The builder sets it, and adds a `## Factory` section (job id, date, what was built and what was left out), in the feature's own pull request. Merging the PR closes the feature. |
| `rejected` | you | Won't do. Add one line under `## Notes` saying why. |

While a job runs, its state (intake, building, waiting for you) lives in the job, not in this file:
`/factory status` shows it. The factory never edits a feature file on the base branch.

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

`/factory check` checks the shape of `phase:`, `subtasks:` and `agent:`. It doesn't check that the phase
exists in the plan: portfolio-map does that, and shows a feature whose phase is unknown under *Unassigned*.

## Linking from a plan

A plan's Progress table points at the feature files that deliver each step:

```markdown
| 2. Reading time | In progress | #41 | [feature 001](../features/001-reading-time.md) |
```

## A feature that needs other repos

A job works in one repo. When a feature needs changes in another repo, write a feature file there too
and say in `## Notes` which feature it pairs with. Intake reports cross-repo needs it finds.
