# place: put a request in its phase and task before working on it

When the user asks for a change in a repo that has `epic/`, the request gets a home in `epic/` before any other work:
an existing task, a new task in an existing phase, or a new phase. The work then happens on one branch whose PR also
carries the task file, so the PR that delivers the work is the one that marks it done.

`E` below means `python3 <PLUGIN>/scripts/epic.py --repo <repo root>`, written out in full on every call. A
shell variable holding the command doesn't split in zsh; for many calls define a function instead, which works in zsh
and bash: `E() { python3 <PLUGIN>/scripts/epic.py --repo <repo root> "$@"; }`.

## 1. Analyse the request

Before placing it, know:

- **what** the user wants, as one line a task title could hold, and what "done" looks like (observable checks);
- **which area and sub-area** each part lands in (`reference/areas.md`): `E areas --match "<the request>"` ranks
  the sub-areas and repo components its words point to; a named file or folder wins (the component whose `path`
  holds it). Use the repo's component when it has one, else the standard sub-area id;
- **how big** it is: one area and one PR (a task), several areas or PRs that belong together (a phase with one task
  per area, in the order of areas.md's *How a feature splits*), or a check of a task that already exists.

Skip placement only for: questions, reviews, explanations, investigations that change no file, a one-line typo fix,
and changes to the `epic/` files themselves. Say in one line that you skipped it and why.

## 2. Find its place

`E status` lists every phase and task. Then, in this order:

1. **An existing task** whose What covers the request (open or `done` and now being extended): work under it. A
   `done` task that gets new work goes back to `in-progress`, with a comment saying what is added.
2. **An existing phase** whose Description covers it: a new task in that folder.
3. **A new phase** when the request is several PRs of work that no phase covers: `E new-phase` with the next free
   number after the last phase, then its tasks.
4. **The backlog** (`epic/backlog/`) only for an idea the user wants recorded but not built now.

Write the placement in one line and carry on without waiting: *Placing this as task 034 "Backend - integrations: Retry a
failed sync" in phase 30 (Jira sync), area Backend - integrations (`backend-integrations`).* For a feature that splits, one line per
task. Stop and ask only when no phase fits and the request looks like the start
of a new phase, or when two phases fit equally.

## 3. Write the task file

On the branch for the work (create it first; never on the default branch):

- a sub-area the repo doesn't list yet: add it to `docs/project.yaml` (`{id: ui-sidebar, name: "UI - sidebar",
  parent: ui, path: …}`, and the area when missing) in the same commit;
- new task: `E new-task --phase NN --title "<title>" --component <id>` (it puts the area label in front:
  `Backend - integrations: Retry a failed sync`; titles and text as in `reference/writing.md`), with `--summary "<one
  sentence>" --reporter <the user's login>`, then fill `## What`, `## Why`, `## Done when` (one observable check per line, `- [ ]`) and
  `## Notes` (the files you'll start from) from the analysis;
- set `status: in-progress` and `assignee: <the user's login>` (`E set <file> status=in-progress assignee=<login>`);
- an existing task: `E set` the status, and add any new Done when checks the request brings;
- append a comment: `E comment <file> --login <login> --source terminal --ref "<short request>" --body "Request:
  <the request in one or two lines>. Plan: <how you'll do it>."`;
- `E render`, `E check`, and commit these files first: `epic: place <NNN> <title>`.

The user's GitHub login: `gh api user --jq .login`, or EPIC.md's `owner` when they are the owner.

A request that makes or changes a decision (a new dependency, a data model, an interface other repos use, a rule the
repo will follow) also gets an ADR in the same PR: `E adr new --title "<the decision>" --node <its PHASE.md>`
(`reference/adr.md`); a changed decision supersedes the old ADR.

## 4. While and after the work

- Tick each Done when check as it becomes true, in the same branch.
- At the end, in the last commit of the branch:
  - all checks done → `status: done`; some left → keep `in-progress` and say what is left in a comment;
  - append a `terminal` comment: what changed, the files, the tests run, what is left;
  - the phase's `left` (and `status: done` when this was its last open task), `updated` on every changed file;
  - `E render` and `E check`.
- The PR that delivers the work carries all of this. Its body names the task (`Task 034, phase 30`).
- The software factory's own jobs (a task with `ready: true` built by `/factory`) write their comment themselves:
  don't add one for them.

## Format of the task file

```markdown
---
title: "Backend - integrations: Retry a failed sync"
summary: A sync that failed on a Jira error is retried once with backoff before it is reported.
status: in-progress
priority: medium
component: backend-integrations
assignee: <login>
reporter: <login>
created: 2026-11-29
updated: 2026-11-29
---

## What
When a sync run gets a 429 or a 5xx from Jira, it waits and retries the same call once …

## Why
Two runs a week fail on transient Jira errors and stay red until the next poll.

## Done when
- [ ] A 429 from the fake Jira is retried once after Retry-After, tested in test_jira_sync.py
- [ ] A second failure is reported as today

## Notes
backend/portfolio_map/jira_sync.py, backend/tests/fake_jira.py

## Comments

### 2026-11-29 14:02 UTC · @<login> · terminal · retry failed syncs
Request: retry Jira syncs that fail on transient errors. Plan: wrap the client calls, test with the fake Jira.
```

The full format: `<PLUGIN>/reference/epic-format.md`.
