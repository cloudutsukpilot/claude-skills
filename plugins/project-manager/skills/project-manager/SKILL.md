---
name: project-manager
description: Keep a repo's plan in its epic/ folder (portfolio-map's portfolio-epic/v1 format) - one epic/EPIC.md for the repo (a Jira Epic), one epic/NN-slug/ folder per phase with its PHASE.md (a Story), one epic/NN-slug/NNN-slug.md file per task (a Sub-task), each written like a Jira issue with status, assignee, reporter, a Done when checklist and comments. Every task lands in a standard area and sub-area (UI - sidebar, UI - tabs, Backend - APIs, Backend - request processing, Database - schema, Database - indexing, CI/CD - workflows, CI/CD - secrets …) that is a component in docs/project.yaml, and a feature (a phase) splits into one task per area. Three modes. setup puts a repo on the layout - a new repo from its README and code, or an onboarded repo whose docs/plan.md, docs/plans/*, docs/features/* and docs/worklog/* are moved into epic/ with git mv and removed, and every phase and task is checked against the repo's merged and open PRs and code and rewritten with a plain title led by its area, its real status and a planned-built-now history comment. update takes only the open phases and tasks (todo, in-progress, blocked), brings their status, PR list, checklist and what-is-left up to date from merged and open PRs and the factory, and rewrites their title, summary and description where they are out of the format. Decisions are ADRs in docs/adr/ (homelab-gitops's MADR format, with an index), linked from a phase's ## Decisions; setup moves docs/decisions/ there and turns old plans' Decided sections into ADRs. place analyses a feature request in a repo that has epic/, finds its phase and task (or makes them) and writes the task file in the work's branch before any work starts. Use when the user runs /project-manager setup | update | place | check | status, asks to "set this repo up with epic folders", "move the plan into epic/", "migrate docs/features", "update the epic statuses", "refresh the plan", "where does this request go", "write an ADR", "record this decision", "move the decisions to docs/adr", or asks for any feature or change in a repo that has an epic/ folder.
---

# project-manager

Every repo keeps one plan, in `epic/` at its root: the Epic (`EPIC.md`), its phases (one folder each, with a
`PHASE.md`) and their tasks (one file each). The format is portfolio-map's `portfolio-epic/v1`; portfolio-map shows
it on its board and mirrors it to Jira (Epic → Story → Sub-task). The repo leads: every change is a commit in a pull
request, and Jira follows.

## 0. Paths

`PLUGIN` = two folders above this skill's base directory. `E` = `python3 <PLUGIN>/scripts/epic.py --repo <repo
root>`: write the full command every time, or define a function, which works in zsh and bash: `E() { python3 <PLUGIN>/scripts/epic.py --repo <root> "$@"; }` (a shell variable holding a command doesn't split in zsh). It needs Python
3.10+ and PyYAML; `gh` for `next` and `prs`.

| Read | When |
|---|---|
| `$PLUGIN/reference/epic-format.md` | always, before writing a file: layout, front matter, statuses, sections, comments, validation |
| `$PLUGIN/reference/setup.md` | setup |
| `$PLUGIN/reference/update.md` | update |
| `$PLUGIN/reference/place.md` | place, and every feature request in a repo with `epic/` |
| `$PLUGIN/reference/writing.md` | setup, update and place: how titles (`<area label>: <what it delivers>`), summaries and descriptions read, status from the repo's evidence, the history comment |
| `$PLUGIN/reference/adr.md` | setup, place: decisions as ADRs in `docs/adr/` (homelab-gitops's format), linked from a node's `## Decisions`; `adr migrate` for `docs/decisions/` |
| `$PLUGIN/reference/areas.md` | setup and place: the standard areas and sub-areas (`templates/areas.yaml`) a task's component comes from, and how a feature splits into one task per area |
| `$PLUGIN/templates/` | EPIC.md, PHASE.md, task.md, epic-README.md, project.yaml, `types/<type>.yaml` |

`E` commands: `status [--json] [--open]`, `check`, `evidence [FILE …] [--open]`, `history FILE [--now] [--write]`,
`gaps [--open]`, `adr list|check|index|new|migrate|fix`, `render [--check]`, `next`, `new-phase`, `new-task`, `set FILE k=v …`,
`comment FILE --login --source [--ref] --body`, `inventory`, `migrate-feature SRC --to epic/NN-slug [--move-only]
[--keep-ready]`, `evidence --fix-created`,
`prs [--since]`, `areas [--match TEXT]`. `E --help` explains each.

## 1. Pick the mode

| The user says | Mode |
|---|---|
| `setup`, "put this repo on epic/", "onboard", "migrate the plan / features" | setup |
| `update`, "refresh the statuses", "what's done in the epic" | update (open items only) |
| `place`, or asks for a feature, fix or change in a repo with `epic/` | place, then the work |
| `check` | `E check`, and portfolio-map's check when its clone is there; report the errors |
| `status` | `E status`; show the phases and tasks as a table |

No mode and no request: run `status` when `epic/` exists, else offer `setup`.

The repo is the current directory's git root unless the user names one (`setup ../flashy`). Find it with
`git rev-parse --show-toplevel`. Several repos: run the mode once per repo, one PR each.

## 2. Rules for every mode

- **Read before writing.** Read the repo's AGENTS.md / CLAUDE.md first: its rules win over this skill.
- **One branch, one PR.** Never commit to the default branch. Placement and update ride in the work's own branch
  when there is one; a standalone setup or update gets its own branch and PR. Use the git-operations skill to
  commit, push and open the PR when it is available. Never merge unless the user's instructions allow it.
- **Areas on tasks, features as phases.** A task's `component:` is the most specific area, sub-area or repo
  component that fits (`reference/areas.md`); a phase is a feature or big task, never "all the UI work".
- **The repo is the truth.** A status comes from merged PRs, open PRs and the code (`E evidence`), never only from
  an older file; a moved or updated item says what it delivers in plain words, its title led by its area label, with
  a history comment (`reference/writing.md`).
- **Decisions are ADRs.** In `docs/adr/` (one format, homelab-gitops's), linked from the node's `## Decisions`; never
  a decision table inside `epic/` (`reference/adr.md`).
- **Paths are ids.** Phase folders `NN-slug`, task files `NNN-slug.md` with a number unique in the repo (`E next`,
  which also counts open PRs). Never renumber a task; move one between phases with `git mv` only when the user asks.
- **Logins, not emails.** `assignee`, `reporter`, `owner` and comment logins are GitHub logins.
- **Owner-only keys.** Never set `ready: true` (it queues paid factory work) or `status: rejected`.
- **Comments are append-only** and posted to Jira: never edit or delete one, keep secrets, tokens and private hostnames
  out of them. Always write them with `E comment`, which writes the heading in the format.
- **`updated: <today>`** on every file you change (`E set` does it).
- **Generated table.** After any change to a PHASE.md or a task's status: `E render`. Before every commit: `E check`
  with 0 errors.
- **No AI traces** in the repo: no `CLAUDE.md`, `.claude/`, no "generated by" lines in files, commits or PRs.

## 3. Modes

Follow the reference file for the mode, step by step: `setup.md`, `update.md`, `place.md`.

## 4. Report

End with:

- the repo, the mode, the branch and the PR link (or "nothing changed");
- a table of what changed: node (`phase 30`, `task 034`), old → new status, why;
- `E check`'s result (and portfolio-map's);
- what is waiting on the user, with the exact command or decision.
