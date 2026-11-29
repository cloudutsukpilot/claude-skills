<!-- Copied from cloudutsukpilot/portfolio-map docs/reference/epic-format.md (2026-11-29, after #79). When a portfolio-map clone is on the machine, its copy wins if they differ. Links below are relative to portfolio-map. -->

# The epic format (`portfolio-epic/v1`)

How a repo tracks its work: one **Epic** for the repo, one **Phase** per step of its plan, one **Task** per piece of
work that fits one pull request. Each is a Markdown file under `epic/` at the repo root, written like a Jira issue
(title, summary, description, status, priority, assignee, reporter, labels, comments), and each is mirrored to one Jira
issue: Epic → Epic, Phase → Story, Task → Sub-task of its phase's Story.

This replaces `docs/plan.md`, `docs/plans/*.md`, `docs/features/*.md` and `docs/worklog/*.md` (plan
[epic-layout](../plans/epic-layout.md), homelab-gitops ADR 0129). `docs/project.yaml` stays, for machine config only.

## What onboarding a repo means

**Today** (`portfolio/v1`): onboarding is the *Onboard…* action. An agent reads the repo and opens one pull request
that writes `docs/project.yaml` (type, components, relations), `docs/plan.md` (a Progress table) and
`docs/features/NNN-slug.md` (one file per delivered or planned piece of work). Once that PR is merged, the portfolio
reads the repo: its mind map, board, Plan view and Jira sync all come from those files. A repo without
`docs/project.yaml` is a grey node with an *Onboard* button.

**With this format** (`portfolio/v2`): onboarding writes `docs/project.yaml` (machine config) and the `epic/` folder:
`epic/EPIC.md` (what the repo is for, its goals and the Progress table), one folder per phase with its `PHASE.md`, and
the task files of each phase. After the merge, when the repo has a `jira:` block, the sync creates the Epic, one Story
per phase and one Sub-task per task. From then on every change to the work (a new task, a status, a comment) is a pull
request to these files, and Jira follows.

## Names

The UI uses the owner's words. Jira keeps its own.

| In the portfolio UI | In Jira | File | Id (`portfolio.id` in Jira) | Was (`portfolio/v1`) |
|---|---|---|---|---|
| **Epic** | Epic | `epic/EPIC.md` | `<repo>` | the repo / project, `docs/plan.md`'s intro |
| **Phase** | Story (parent: the Epic) | `epic/NN-slug/PHASE.md` | `<repo>/phase/<NN>` | a Progress row of `docs/plan.md` or a sub-plan (`plan/11`, `auto-claude-features/14`) |
| **Task** | Sub-task (parent: its phase's Story) | `epic/NN-slug/NNN-slug.md` | `<repo>/task/<NNN>` | a feature, `docs/features/NNN-slug.md` |
| **Check** | an item of the Sub-task's description checklist | a `- [ ]` line under the task's `## Done when` | none | a Sub-task (`subtasks:` or a Done when bullet) |
| **Comment** | a comment on the issue | an entry under `## Comments` | `<portfolio id>#<hash>` | a `## Work log` entry, `docs/worklog/*.md` |

The software factory still says *feature* in its commands and branch names (`/factory run 018`,
`factory/018-PMAP-12-jira-sync`); a task file is what it builds.

## Layout

```
docs/
  project.yaml                  machine config: schema portfolio/v2, type, components, relations, jira, agent
  memory/                       the factory's lessons (unchanged)
  roadmap.md                    Now / Next / Later (unchanged)
epic/
  EPIC.md                       the Epic
  README.md                     optional: two lines saying what the folder is
  assets/                       optional: images EPIC.md links, epic-<name>.<ext>
  00-repo-schema-config-ci/
    PHASE.md                    the Phase
    001-read-side.md            a Task
  30-jira-sync/
    PHASE.md
    018-jira-sync.md
    assets/                     optional: images, <NNN>-<name>.<ext> for a task, phase-<name>.<ext> for PHASE.md
      018-sync-run.png
  backlog/
    PHASE.md                    the Backlog phase: tasks that have no phase yet
    040-retry-a-failed-sync.md
```

- **Phase folders** are `NN-slug`: a two-digit number (`00` to `99`) and a kebab-case slug. The number is the phase's
  sort key and its id; the slug is only for people and may change (a rename is a `git mv`, the id stays). No two folders
  share a number.
- **Folder numbers are a sort key with gaps; people see ordinals.** Number phases in steps (`00`, `10`, `20` …) so a
  phase can go between two others without renaming any folder: a phase between `10` and `20` is `15`. Nobody reads the
  folder number as a count: the Progress table, `epic.py status` and the board show each phase's **ordinal**, 1, 2,
  3 … over the non-backlog phases in folder order, so after inserting `15-…` the phases read 1, 2, 3, 4 while the
  folders stay `00`, `10`, `15`, `20`. Commands and links still take the folder (`--phase 15`, `epic/15-slug/`), and
  an ordinal is never written into a file name or front matter: it moves when a phase is inserted.
- **Task numbers are repo-wide**, so a phase holds any number of tasks: `NNN` is not "phase NN, task N", and phase
  `10` can hold `004`, `031` and `118`.
- **`backlog/`** is the one folder without a number. It holds the tasks that ideation, the roadmap, an issue or a chat
  turned into drafts before anyone placed them. It always sorts last, is never `done`, and is a Story named *Backlog*
  in Jira, because a Sub-task needs a parent. Moving a task out of it is a `git mv`.
- **Task files** are `NNN-slug.md`: the three-digit (or longer) number is unique across the whole repo, not per phase,
  and never changes, so `/factory run 018`, `factory/018-*` branches and links keep working when a task moves to
  another phase. New numbers continue after the highest one in the repo (open PRs included, as today).
- Nothing else lives in a phase folder: only `PHASE.md`, task files and `assets/`. Nothing else lives in `epic/`: only
  `EPIC.md`, `README.md`, `assets/` and the phase folders.
- **Images**: `assets/` next to the file that links them, named after it (`018-sync-run.png`, `phase-board.png`,
  `epic-overview.png`), PNG, JPEG, GIF or WebP, at most 2 MB, checked by their first bytes (SVG refused, as the wizard
  does today). A task's images move with it.

## Front matter

All keys are YAML in a `---` block. **No `id` key**: the path is the id (a copy could drift); the parser derives it.
Logins are GitHub logins without `@`. Dates are `YYYY-MM-DD`.

### Keys shared by all three kinds

| Key | Required | Meaning | Jira |
|---|---|---|---|
| `schema` | EPIC.md only | `portfolio-epic/v1` | — |
| `title` | yes | One line, at most 120 characters | **Summary** (a Phase gets `NN. ` in front, a Task `NNN `) |
| `summary` | yes on EPIC.md and PHASE.md, optional on a task | One sentence, at most 200 characters: what it is, for a list or a card | the first paragraph of the description |
| `status` | yes | `todo`, `in-progress`, `done`, `blocked` or `rejected` (below) | **Status**, through the account's status mapping |
| `priority` | no | `highest`, `high`, `medium` (the default), `low` or `lowest` | **Priority**, by the same names |
| `assignee` | no | Who does it, a GitHub login. No inheritance: unset is unassigned | **Assignee** (account id, below) |
| `reporter` | yes on new files | Who asked for it, a GitHub login | **Reporter** when the site allows it, else a *Requested by* line |
| `labels` | no | A list of kebab-case words | **Labels**, with the sync's own (below) |
| `created` | yes | The day it was written | — (Jira keeps its own) |
| `updated` | yes | The day its front matter or description last changed; every writer sets it | — |
| `status_note` | no | One line, the current state in words (what the plan's *Status:* line was) | the description's last line |
| `jira` | no | Reserved. Never written by the sync (below); a person may add the key by hand, and the sync reports a mismatch | — |

### EPIC.md only

| Key | Required | Meaning |
|---|---|---|
| `schema` | yes | `portfolio-epic/v1` |
| `owner` | yes | The repo's owner login: the default `reporter` for writers that have no signed-in person (agents, the factory) |

The repo's `type`, components, relations, Jira block and default coding tool stay in `docs/project.yaml` (below).

### PHASE.md only

| Key | Required | Meaning |
|---|---|---|
| `repos` | no | Other repos the phase changes (`[homelab-gitops, claude-skills]`); the old Phases table's *Repos* column. Becomes labels `repo-<name>` in Jira |
| `prs` | no | Merged pull requests that deliver it, `<repo>#<n>` (`homelab-gitops#533`). Rendered into EPIC.md's Progress table |
| `left` | no | One line: what is left. Rendered into the Progress table |
| `agent` | no | The phase's coding tool, `claude` or `copilot`, over the project's (was `phases:` in `docs/project.yaml`) |
| `legacy_ids` | no | The `portfolio/v1` ids this phase replaces (`[auto-claude-features/15]`), written by the migration so old links and `phase:` values still resolve during the transition. Removed in the plan's phase 6 |

The phase's order is its folder number (people see its ordinal, above); there is no `order` key.

### Task files only

| Key | Required | Meaning |
|---|---|---|
| `ready` | no | `true` is the owner's approval for the software factory to spend a job on it (what `status: ready` was). Only with `status: todo`. Only the owner sets it |
| `component` | yes | A component id from `docs/project.yaml` (the mind map hangs the task on it). Jira label `component-<id>` |
| `agent` | no | `claude` or `copilot`, over the phase's and the project's (unchanged) |
| `complexity` | no | `quick`, `standard` or `complex`, a hint for the factory's tier (unchanged) |
| `references` | no | Repo paths, folders and globs the factory reads with it (unchanged) |
| `plugins` | no | Extra plugins a CI run loads (unchanged) |
| `category`, `evidence` | no | Ideation's category and evidence (unchanged) |
| `roadmap` | no | The `docs/roadmap.md` item it was made from (unchanged) |
| `issue` | no | The GitHub issue it was made from, `#<n>` (*Make feature* on an issue) |

Retired keys (`portfolio/v1`), converted by the migration and refused under `portfolio/v2`: `phase:` (the folder is
the phase), `plan:` (there is one plan), `subtasks:` (the checklist under `## Done when`), an integer `priority:`
(1 → `highest`, 2 → `high`, 3 → `medium`, 4 → `low`, 5 and more → `lowest`; the factory orders by priority, then by
number, as before).

### Status

| `status` | Meaning | Who sets it | Was |
|---|---|---|---|
| `todo` | Not started. With `ready: true`, queued for the factory | anyone (`ready` only the owner) | `draft`; `ready` is `todo` + `ready: true` |
| `in-progress` | Someone is working on it by hand (a person, a terminal session) | the person, in a PR | — (it came only from a factory job) |
| `done` | Delivered | the factory's PR (as today), or a person | `done` |
| `blocked` | Can't go on; say why in a comment | anyone | a Progress row's *Blocked* |
| `rejected` | Won't do; say why in a comment | the owner | `rejected` |

What the board and Jira show is the **effective status**, computed as today from the file and the factory's job:

- a task: `rejected` (file, or the factory's `rejected` stage) → `done` (file, or its merged factory PR) → `blocked`
  (file) → `in-review` (a job at review, approver, done or needs-human, or an open factory PR) → `in-progress` (file,
  or any other job stage) → `todo`;
- a phase: `blocked`, `rejected` or `done` in its file win; otherwise all tasks done → `done`, any task started or
  done → `in-progress`, else the file's status (a phase with no tasks yet shows what its file says). `epic check` warns
  when a phase says `done` and a task in it isn't;
- the Epic: the same rule over its phases (the backlog left out).

`in-review` is never written in a file: it only comes from a pull request.

## Body sections

`##` headings, in this order. Sections not listed here are allowed (a plan's *Design in short*, *Decided* tables)
and kept as they are; they don't reach Jira.

| Section | EPIC.md | PHASE.md | Task | Contents | In the Jira description |
|---|---|---|---|---|---|
| `## Description` | required | required | — | What it is and why, in prose. On a phase, its sub-topics as bullets | yes |
| `## What` | — | — | required | What exists when it's done, for whoever uses it (the factory's section) | yes |
| `## Why` | — | — | required for `ready` | The problem it solves (the factory's section) | yes |
| `## Goals` | optional | — | — | Bullets: what the whole repo is working towards | yes |
| `## Done when` | optional | required | required for `ready` | A checklist, `- [ ]` / `- [x]`, one observable check per line. On a phase: its exit criteria. On a task: the factory's acceptance checks; QA ticks them | yes, as a checklist |
| `## Progress` | required | — | — | The generated table of phases (below) | no |
| `## Waiting on the owner` | optional | optional | — | What needs the owner, with the exact command or decision | no |
| `## Notes` | optional | optional | optional | Pointers: files, links, constraints, other repos | yes, after a rule |
| `## Comments` | optional | optional | optional | The append-only log (below) | each entry is a comment, posted once |

The factory's `## Factory` section (written on `done` by `portfolio/v1` jobs) stays where it is in migrated files and
is ignored; new jobs append a comment instead. `## Work log` is gone: its entries become comments.

### The Progress table

EPIC.md's `## Progress` holds one row per phase, **generated** from the PHASE.md files between two markers, so it
can't drift from them:

```markdown
## Progress

<!-- epic:progress begin -->
| # | Phase | Status | PRs | What is left |
|---|---|---|---|---|
| 1 | [Read side and portfolio view](00-read-side/PHASE.md) | Done | portfolio-map#1 | — |
| 2 | [Jira sync](30-jira-sync/PHASE.md) | Done | portfolio-map#57, infra-local#226, homelab-gitops#533 | Live check on a real site |
<!-- epic:progress end -->
```

Each row is, byte for byte, `| {ordinal} | [{title}]({dir}/PHASE.md) | {status} | {prs} | {left} |`: the ordinal
counts the non-backlog phases from 1 in folder order (the backlog has no row), the link text is the title alone (no
folder number), and every cell is escaped (`|` → `\|`, newlines → spaces); an empty `prs` or `left` is `—`.
portfolio-map's `epic render` and `epic.py render` write the same bytes.

**Legacy accept.** Before project-manager 0.3.3 the table was `| Phase | Status | PRs | What is left |` with the link
text `{NN}. {title}` (`[30. Jira sync](30-jira-sync/PHASE.md)`). `epic check` and `render --check` still accept that
table while repos move over, and report it stale only when its rows no longer match the phases; `render` always writes
the new one, so the next commit that re-renders converts a repo.

Every writer that changes a PHASE.md or a task's status re-renders it in the same commit (`portfolio-map epic render`
locally), and `epic check` fails when it is stale. The status column is the phase's effective status as the repo
alone gives it (files only, no job state), in words (`To do`, `In progress`, `Done`, `Blocked`, `Rejected`). `## Waiting on the owner` stays hand-written, under the table.

### Comments

`## Comments` is the node's append-only log: what happened as the work was done. Anyone or anything that works on the
node appends to it in its own pull request, and the sync posts each entry to the node's Jira issue once, after the
merge.

```markdown
## Comments

### 2026-11-29 14:02 UTC · @SakharamS · owner
Moved to after phase 31: the keys need the lookup first.

### 2026-11-29 16:40 UTC · @SakharamS · factory · job 018-jira-sync
Built: the sync, the accounts page and Connect to Jira (PR #57). Left out: the live check on a real site.
QA ticked 4 of 5 checks.

### 2026-11-29 18:15 UTC · @SakharamS · terminal · session 7f3a2b9c
Request: check the Story link direction. Changed: 018's Notes. New tasks: 033. Steps: …
```

- **Heading**: `### <YYYY-MM-DD HH:MM> UTC · @<login> · <source>[ · <ref>]`. The login is whose account wrote it
  (agents write as the owner, ADR 0128). `<source>` is one of:
  - `owner`: a person, by hand or from the portfolio UI;
  - `factory`: a job, with `job <id>`;
  - `terminal`: a session's close summary, with `session <id>`;
  - `agent`: a runner agent task (investigate, triage, ideate, roadmap), with the task name;
  - `migration`: written by the migration.
  `<ref>` is free text up to 80 characters.
- **Body**: Markdown, up to 8000 characters, up to the next `###` or `##`. No HTML. A writer runs its usual secret scan
  (the factory's gitleaks, the agent tasks' check) on it, because it leaves the repo for Jira.
- **Append only**: new entries go at the end, oldest first. An entry is never edited or removed once merged; a
  correction is a new entry. `epic check` compares the section with the default branch's and refuses a PR that edits
  or deletes a merged entry.
- **Unique headings**: no two entries in one file share a heading. A writer that would repeat one adds ` · 2` to its
  ref.
- **Posting key**: `<portfolio id>#<first 12 hex of sha256(heading)>` (`portfolio-map/task/018#9c1e0a7b44d2`). The
  sync keeps the keys it posted in the issue property `portfolio.comments` (`{"posted": [...]}`, the last 500) and in
  its state, and posts each key once. A key is posted only from the default branch. An edit after posting changes
  nothing in Jira.
- **In Jira** the comment is posted by the account's user (the API token's), so it starts with a line naming the
  real author: *@SakharamS · factory · job 018-jira-sync · 2026-11-29 16:40 UTC*, then the body as ADF, then a link
  to the file. GitHub logins are not turned into Jira mentions.
- **One way**: comments made in Jira are not pulled back into the repo (the repo leads, ADR 0128 decision 6).

Who appends:

| Writer | When | Where |
|---|---|---|
| The software factory | when a job ends (done, rejected, needs-human), in the job's own PR | the task file |
| A terminal's Close | the session summary (what `## Work log` held) | the node's file: task, PHASE.md or EPIC.md |
| Runner agent tasks | ideation and roadmap drafts: one line each on the drafts they write; investigate and review keep commenting on GitHub only | the task file |
| The portfolio UI | *Comment…* on a node, as a PR (with *Save as PR*, like the coding-tool selector) | that node's file |
| A person | in any PR | any file |

## docs/project.yaml under `portfolio/v2`

`docs/project.yaml` stays the machine config, read by the portfolio, the factory and the runners:

```yaml
schema: portfolio/v2          # the epic/ layout; portfolio/v1 is the old one
name: portfolio-map
type: app
summary: Mind-map dashboard for the cloudutsukpilot repos   # the mind map's one line; EPIC.md's summary is the Jira one
components: [...]             # unchanged; a task's component: names one
relations: [...]              # unchanged
jira: {site: …, project_key: PMAP, account: cloudutsuk}   # unchanged
agent: claude                 # the project's coding tool, unchanged
```

`plan:`, `plans:` and `phases:` are refused under `portfolio/v2`. Why keep the file instead of moving it into
EPIC.md: components, relations and the Jira block are read by code on every poll, and validated by one schema; EPIC.md
is what a person reads and what Jira shows. Mixing them would put machine keys into every Jira description and every
human edit at risk of breaking the config.

## Jira field mapping

The repo leads and Jira mirrors it, one way (ADR 0128 decision 6, kept). Issue types by name per project from
`createmeta`, as today: `Epic`, `Story`, and the type with the sub-task flag (`Sub-task` in company-managed,
`Subtask` in team-managed projects). All three are native in Jira Free and Standard; no issue links are needed.

| Jira field | Epic (EPIC.md) | Story (PHASE.md) | Sub-task (task file) | Rule |
|---|---|---|---|---|
| Parent | — | the Epic | its phase's Story | from the folder. A task moved to another phase gets the new Story as parent; if the site refuses to change a Sub-task's parent through the API, the run reports it and the owner uses *Change parent* in Jira (the `portfolio.id` property keeps it found) |
| Summary | `title` | `NN. title` | `NNN title` | at most 255 characters |
| Description (ADF from Markdown) | `summary`, Description, Goals, Done when, Notes, a *Requested by* line, `status_note`, a link to the file | `summary`, Description, Done when, Notes, *Requested by*, links to the file and its `prs` | `summary`, What, Why, Done when, Notes, *Requested by*, links to the file and its factory PR | headings become ADF headings; `- [ ]` lists become an ADF `taskList` (state `TODO` / `DONE`), else a bullet list with ☐ / ☑; images become links to the file on GitHub; at most 30000 characters, cut with a link |
| Assignee | `assignee` | `assignee` | `assignee` | the login's account id from the account's user map (below); unset or unmapped → unassigned, a note in the run, and an *Assigned to @login* line in the description |
| Reporter | `reporter` | `reporter` | `reporter` | set only when `createmeta` lists `reporter` as settable for that issue type and the login maps; else the API user stays the reporter. The *Requested by @login* line is always in the description, so who asked is never lost |
| Priority | `priority` | `priority` | `priority` | by name; a site whose priority scheme lacks the name gets its default and a note |
| Labels | `portfolio`, `labels` | `portfolio`, `labels`, `repo-<name>` per `repos` | `portfolio`, `labels`, `component-<id>`, `agent-claude` / `agent-copilot`, `ready` while `ready: true` | the sync owns `portfolio`, `component-*`, `repo-*`, `agent-*`, `ready` and the mapping's status labels; it leaves other labels added in Jira alone |
| Components | — | — | `component` | only when the account sets `use_components: true` and the project has a component of that name (company-managed); otherwise the label is enough |
| Status | effective status | effective status | effective status | through the transition whose target is the account's mapping for `todo`, `in-progress`, `in-review`, `done`, `blocked`, `rejected` (each with an optional extra label; `blocked` defaults to To Do plus the label `blocked`) |
| Comments | `## Comments` | `## Comments` | `## Comments` | each entry once, by its posting key, after the merge |
| Entity property `portfolio.id` | `{"id": "<repo>", "sha"}` | `{"id": "<repo>/phase/<NN>", "sha"}` | `{"id": "<repo>/task/<NNN>", "sha"}` | how the sync finds the issue; `sha` is the digest of what it last wrote, so a second run writes nothing |
| Remote links | the file | the file, each PR in `prs` | the file, its factory PR | as today |
| Development panel | — | — | the Sub-task's key in the factory's branch, commits and PR title | GitHub for Jira, as today (feature 020) |

Never deleted: an issue whose file left the repo is reported as *no longer in the repo*, as today.

### Where the Jira key lives

**Only in Jira and the pod's sync state, not in the files.** The issue is found by its `portfolio.id` property, which
the path alone gives, so a file maps to exactly one issue without holding its key, and the portfolio shows the key as
a badge on every Epic, Phase and Task. The factory gets a task's key from the pod's lookup (feature 020; the query
takes `task=<NNN>`).

Why not write the key into the front matter: the repo leads, so a key written back would need a pull request after
every sync that creates issues, which the owner would have to merge (agents never merge), doubling the PRs for every
new task; that PR would conflict with the open PRs that touch the same files; and a key in the file still couldn't be
trusted over the property (a copied file would carry the wrong key). The `jira:` front matter key is reserved for a
person who wants the key visible in the file; the sync only checks it.

### Users

Each Jira account (Settings → Jira accounts, OpenBao `kv/ci/jira/<name>`) gains a **user map**: GitHub login →
Atlassian account. The owner enters a login and the person's Atlassian email or account id; the backend resolves an
email once with `GET /rest/api/3/user/search?query=…`, keeps only the account id and the display name in the entry,
and checks the person can be assigned in the project (`/rest/api/3/user/assignable/search`). Emails are never written
to a repo. A login with no entry is reported once per run.

## Validation

Four JSON Schemas, one per file kind, under `schemas/`:

| Schema | Validates |
|---|---|
| `epic.schema.json` | EPIC.md front matter |
| `phase.schema.json` | PHASE.md front matter |
| `task.schema.json` | a task file's front matter (from `feature.schema.json`, with the changes above) |
| `project.schema.json` | `docs/project.yaml`, with `schema: portfolio/v2` refusing `plan`, `plans` and `phases` |

And these rules, checked by `epic check` (the portfolio's parser, `/factory check`, and the onboarding and migration
checks, all from the same code):

- Paths: `epic/EPIC.md` exists; phase folders match `^(\d{2}-[a-z0-9][a-z0-9-]*|backlog)$`; task files match
  `^\d{3,}-[a-z0-9][a-z0-9-]*\.md$`; no other files except `README.md` (epic root) and `assets/`.
- Numbers: no two phase folders share `NN`; no two task files in the whole repo share `NNN`.
- Front matter: valid YAML that matches its schema; `ready: true` only with `status: todo`; logins match
  `^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$`; `updated` is not before `created`; the task's `component` is in
  `docs/project.yaml`; `backlog/PHASE.md` is never `done`.
- Body: the required sections for the kind (above, `ready` tasks need Why and Done when as the factory does today);
  `## Done when` items are checkboxes; `## Comments` headings match the format, are unique, and merged ones are
  unchanged; EPIC.md's Progress table matches what `epic render` produces.
- Links: relative links and images resolve inside the repo; images are real images of the allowed types and sizes.

A repo with errors still shows; each error is on its node, as today.

## Example: portfolio-map

A cut-down version of what the migration writes for this repo: EPIC.md, two phases (one done, one to do) and three
tasks. Phases 30 and 35 are what `auto-claude-features/15` and `epic-layout/1` become in the single list.

`epic/EPIC.md`:

```markdown
---
schema: portfolio-epic/v1
title: portfolio-map
summary: A dashboard that shows every cloudutsukpilot repo as a mind map of its components and tasks, with actions that open pull requests.
status: in-progress
priority: high
owner: SakharamS
assignee: SakharamS
reporter: SakharamS
labels: [platform, dashboard]
created: 2026-11-19
updated: 2026-11-29
status_note: Agent features built; the epic layout is next.
---

## Description
Every repo in the org shows as a mind map of components and tasks, coloured by status, kept current from what is
merged on GitHub. From the map you can onboard a repo, add a task, start the software factory, open a terminal and
mirror the work to Jira.

The source of truth is each repo: `docs/project.yaml` and this `epic/` folder. Every write is a pull request.

## Goals
- One place to see every repo's plan and progress, on the desktop and the phone
- Turn a request into a reviewed pull request without copying text by hand
- Jira shows the same work, with the repo leading

## Progress

<!-- epic:progress begin -->
| # | Phase | Status | PRs | What is left |
|---|---|---|---|---|
| 1 | [Jira sync](30-jira-sync/PHASE.md) | Done | portfolio-map#57, infra-local#226, homelab-gitops#533 | Live check on a real site |
| 2 | [Read the epic layout](35-epic-reader/PHASE.md) | To do | — | Everything |
<!-- epic:progress end -->

## Waiting on the owner
- Jira sync: add the Atlassian API token in Settings → Jira accounts, then *Connect to Jira* and merge its PR.

## Notes
Design notes and decisions: homelab-gitops ADRs 0114, 0128 and 0129.

## Comments

### 2026-11-29 09:10 UTC · @SakharamS · migration
Moved from docs/plan.md and docs/plans/auto-claude-features.md; phases renumbered into one list (the old ids are in
each PHASE.md's legacy_ids).
```

`epic/30-jira-sync/PHASE.md`:

```markdown
---
title: Jira sync and Jira accounts in the UI
summary: Mirror each repo to Jira Cloud (the repo leads), with accounts and their status mapping managed in the portfolio.
status: done
priority: high
assignee: SakharamS
reporter: SakharamS
repos: [infra-local, homelab-gitops]
prs: [portfolio-map#57, infra-local#226, homelab-gitops#533]
left: Live check on a real site
legacy_ids: [auto-claude-features/15]
created: 2026-11-29
updated: 2026-11-29
---

## Description
- The `jira:` block in `docs/project.yaml` and *Connect to Jira* on a repo
- Settings → Jira accounts: site, email, API token and status mapping, stored in OpenBao
- Create and update issues by `portfolio.id`, move their status, link the PRs; never delete
- *Sync to Jira* and Jira badges in the UI

## Done when
- [x] A first sync of the pilot creates every issue, and a second changes nothing
- [ ] A status change in the repo shows in Jira within one run, on a real site

## Comments

### 2026-11-29 09:10 UTC · @SakharamS · migration
Was phase 15 of docs/plans/auto-claude-features.md.
```

`epic/30-jira-sync/018-jira-sync.md`:

```markdown
---
title: "Jira sync: the jira: block, Jira accounts in the UI, Connect to Jira"
summary: The backend mirrors a repo to Jira Cloud by portfolio.id, and admins manage the Jira accounts in Settings.
status: done
priority: high
component: backend
assignee: SakharamS
reporter: SakharamS
labels: [jira]
created: 2026-11-29
updated: 2026-11-29
---

## What
The cluster instance's backend mirrors each repo with a `jira:` block to Jira Cloud: it creates what is missing,
updates summaries, descriptions, labels, parents and statuses, and never deletes …

## Why
The owner wants each repo as a Jira Epic with its phases and tasks under it, kept current as the agent works.

## Done when
- [x] A first sync creates the Epic, Stories and Sub-tasks with their parents, and a second sync changes nothing
- [x] The Jira accounts page adds, tests, maps, rotates and removes accounts, and never returns the token
- [ ] Checked on a real Jira Cloud site with the pilot

## Notes
Tested against `backend/tests/fake_jira.py`.

## Comments

### 2026-11-29 16:40 UTC · @SakharamS · factory · job 018-jira-sync
Built in PR #57. Left out: the live check on a real site.
```

`epic/35-epic-reader/PHASE.md`:

```markdown
---
title: Read the epic layout
summary: The parser, the schemas and every view read epic/, with Epic, Phase and Task as the names in the UI.
status: todo
priority: high
assignee: SakharamS
reporter: SakharamS
legacy_ids: [epic-layout/1]
created: 2026-11-29
updated: 2026-11-29
---

## Description
- Parse `epic/` into the repo view; read both layouts while repos migrate
- The four schemas under `schemas/`
- Board, Plan view, phase sidebar, metrics and side panel say Epic, Phase and Task

## Done when
- [ ] This repo's own `epic/` parses with no errors in `test_schema.py`
- [ ] A `portfolio/v1` repo and a `portfolio/v2` repo show side by side on the board
```

`epic/35-epic-reader/033-parse-the-epic-folder.md`:

```markdown
---
title: Parse the epic folder into the repo view
summary: parse.py and a new epic.py read EPIC.md, PHASE.md and task files with their schemas.
status: todo
ready: false
priority: high
component: backend
reporter: SakharamS
created: 2026-11-29
updated: 2026-11-29
references:
  - backend/portfolio_map/parse.py
  - backend/portfolio_map/plans.py
---

## What
A repo whose `docs/project.yaml` says `schema: portfolio/v2` is read from `epic/`: …

## Why
Phase 35's first step: nothing else can move to the new layout until the view can read it.

## Done when
- [ ] `uv run pytest backend/tests/test_epic.py` passes, with fixtures for every rule in the format's Validation section
- [ ] `/api/repos/portfolio-map/plan` returns the phases of a `portfolio/v2` fixture in folder order

## Comments

### 2026-11-29 18:15 UTC · @SakharamS · terminal · session 7f3a2b9c
Request: split the reader from the views. New task: 034.
```

`epic/35-epic-reader/034-epic-phase-task-in-the-ui.md`:

```markdown
---
title: "Epic, Phase and Task in the UI"
summary: The board, Plan view, sidebar, tiles and side panel use the new names.
status: todo
priority: medium
component: ui
reporter: SakharamS
created: 2026-11-29
updated: 2026-11-29
---

## What
Every label that says *project*, *plan phase*, *feature* or *sub-task* says Epic, Phase, Task or Check: …

## Why
The owner asked for Jira-like names (2026-11-29).

## Done when
- [ ] No UI string says *feature* except where it names the software factory
- [ ] The board's tiles read *Phases done* and *Tasks done* on desktop and phone
```
