# project-manager

Keep a repo's plan in `epic/` at its root, in portfolio-map's `portfolio-epic/v1` format:

```
epic/
  EPIC.md                 the repo: a Jira Epic
  README.md
  00-foundations/
    PHASE.md              a phase: a Story under the Epic
    001-api-skeleton.md   a task: a Sub-task of the phase's Story
  backlog/
    PHASE.md              tasks with no phase yet
```

Each file is written like a Jira issue (title, summary, status, priority, assignee, reporter, labels, a `## Done when`
checklist and an append-only `## Comments` log). portfolio-map shows it on its board and mirrors it to Jira; the repo
leads.

## Install

```
/plugin marketplace add cloudutsukpilot/claude-skills
```

```
/plugin install project-manager@cloudutsuk
```

## Use

| Command | What it does |
|---|---|
| `/project-manager setup` | Puts the repo on `epic/`: a new repo from its README and code; an onboarded repo's `docs/plan.md`, `docs/plans/*`, `docs/features/*` and `docs/worklog/*` moved into `epic/` with `git mv` (history kept) and the old files removed. One PR |
| `/project-manager update` | Every Epic, Phase and Task status, PR list, checklist and *what is left* brought up to date from merged and open PRs and the software factory. One PR, or part of the current work's branch |
| `/project-manager place` | Analyses a feature request, finds its phase and task (or makes them) and writes the task file in the work's branch before the work starts. Also runs on its own for any feature request in a repo with `epic/` |
| `/project-manager check` | The format's rules; portfolio-map's own check too when its clone is next to the repo |
| `/project-manager status` | The phases and tasks with their statuses |

## The helper

`scripts/epic.py` (Python 3.10+, PyYAML; `gh` for `next` and `prs`) does the mechanical parts: `status`, `check`,
`render` (EPIC.md's generated Progress table), `next` (the next free task number, open PRs included), `new-phase`,
`new-task`, `set`, `comment`, `inventory`, `migrate-feature`, `prs` and `areas` (the catalogue for the repo's type,
or the sub-areas a request's words point to). `python3 scripts/epic.py --help` lists them.

## Files

| Path | What |
|---|---|
| `skills/project-manager/SKILL.md` | The modes and the rules for all of them |
| `reference/epic-format.md` | The format, copied from portfolio-map's `docs/reference/epic-format.md` |
| `reference/setup.md` | Onboarding and migration: the same rules portfolio-map's *Onboard…* uses for `portfolio/v2` |
| `reference/update.md` | How evidence (PRs, factory jobs, commits) becomes status changes and comments |
| `reference/place.md` | Placing a request before the work, and closing the task when it's done |
| `reference/areas.md`, `templates/areas.yaml` | The standard areas and sub-areas (UI - sidebar, Backend - APIs, Database - schema, CI/CD - secrets …) a task's component comes from, per repo type, and how a feature splits into one task per area |
| `templates/` | EPIC.md, PHASE.md, task.md, the epic README, `docs/project.yaml` and the repo type defaults |
| `tests/test_epic.py` | `python3 -m unittest discover -s plugins/project-manager/tests` |
