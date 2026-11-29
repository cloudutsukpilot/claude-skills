# setup: put a repo on the `epic/` layout

`setup` writes the repo's `docs/project.yaml` (`schema: portfolio/v2`) and its `epic/` folder. On a repo that already
has plan files (an onboarded `portfolio/v1` repo, or one with its own `docs/plan.md`, `docs/plans/*.md`, `PLAN.md`,
`docs/features/*.md`, `docs/worklog/*`), it moves all of them into `epic/` and removes the old files, keeping their
history with `git mv`. Moving is not enough: every phase and task is then checked against the repo (merged PRs,
open PRs, commits, the code) and rewritten to say what it delivers and where it stands today, with a history
comment that tells its story (planned → built → now). How each item reads: `reference/writing.md`.

These rules are the onboarding rules portfolio-map's *Onboard…* action uses for `portfolio/v2` (its
`templates/prompts/onboard.md` follows this file). Change both together.

`E` below means `python3 <PLUGIN>/scripts/epic.py --repo <repo root>`, written out in full on every call.

## 1. Read the repo first

Read, before writing anything:

- README, AGENTS.md / CONTRIBUTING / CLAUDE.md, the top-level layout, build files, CI workflows;
- every plan file: `E inventory` lists them, with each feature's status, `phase:` and component;
- `docs/project.yaml` when it exists (its components and relations stay);
- the last 30 merged PRs (`gh pr list --state merged --limit 30`) and open PRs, to see what is done and in flight;
- `docs/roadmap.md` and open issues, only to know what is planned (they are not moved).

Stop and tell the user when:

- an open PR touches `docs/features/`, `docs/plan.md` or `docs/plans/` (a `factory/*` or `portfolio/*` branch): it
  would conflict with the move. Ask whether to wait for it to merge;
- the repo has no remote on GitHub, or the working tree has uncommitted changes in `docs/`.

## 2. `docs/project.yaml`

- Keep `name`, `type`, `summary`, `components`, `relations`, `jira`, `agent` as they are.
- Set `schema: portfolio/v2`. Remove `plan:`, `plans:` and `phases:` (`phases:` entries become `agent:` in the
  matching PHASE.md).
- **Components follow the standard areas** (`reference/areas.md`, `<PLUGIN>/templates/areas.yaml`; `E areas` lists
  them for the repo's type and marks what the repo already has). Level 1 is the area (`ui`, `backend`, `data`,
  `cicd`, `infra`, `ai`, `security`, `observability`, `quality`, `docs`), level 2 the standard sub-area
  (`ui-sidebar`, `backend-api`, `data-schema`, `cicd-secrets` …) or one of the repo's own domain components, level
  3 a domain component under a sub-area. Only areas and sub-areas the repo has code or a task for; `path` the main
  folder or file of each.
- New repo: pick the type (`app`, `iac-shared-module`, `iac-consumer`, `gitops`, `blog`) from the layout, take its
  areas from `areas.yaml` `types:`, and add the sub-areas and domain components the code shows
  (`<PLUGIN>/templates/types/<type>.yaml` has portfolio-map's older flat defaults as hints). `id` kebab-case and stable.
- Onboarded repo: **keep every existing component id** (tasks name them). Add the areas as new top-level components
  and give each existing component the area it belongs to as `parent` (areas.md's *Checked against* table shows how
  the onboarded repos' components map). Where a task really lands in a sub-area (portfolio-map's UI tasks: sidebar,
  tabs, main view), add the sub-area and move the task's `component:` to it in the same PR. Relations
  only when the repo shows them (a Terraform `source` to a module repo, an Argo CD app for another repo, a workflow
  `uses:` of a reusable-workflows repo, docs that describe another repo); else `relations: []`.
- Never add a `jira:` block: that is portfolio-map's *Connect to Jira*.

## 3. The single list of phases

A repo has **one** list of phases. Build it from everything the repo has:

| Source | Becomes |
|---|---|
| A Progress or Phases table row in `docs/plan.md` | one phase |
| A Progress row in a `docs/plans/<name>.md` sub-plan | one phase, or several rows into one phase when they are one step |
| A whole small sub-plan (one or two rows) | one phase |
| A feature with `phase: <plan>/<n>` | a task in that phase's folder, its `component:` the most specific area or sub-area that fits |
| A feature with no `phase:` | a task in the phase whose topic it delivers; `backlog/` when none fits and it isn't done |
| A done feature with no phase that fits | a task in a phase named after what it built (for example `00-foundations`) |
| `**Status:**` lines, `- [x]` / `- [ ]` checklists, TODO lists in plans | Done when checks of the phase or task they describe |
| A plan's *Decided*, *Design in short*, *Open questions* sections | kept as extra sections in EPIC.md (repo-wide) or the PHASE.md they belong to |
| `## Work log` sections and `docs/worklog/*.md` | `migration` comments on the node they describe (`epic.py migrate-feature` folds a task's own work log) |

Numbering:

- Phases are numbered in order of the work, with gaps of 10 for a short list (`00`, `10`, `20` …) or 1 for a long
  one (`00` to `99`), so a phase can later go between two. Keep an existing plan's numbers when the repo has one plan
  and they fit in two digits; a sub-plan's phases take the next free numbers after the main plan's.
- Write each phase's old id in `legacy_ids` (`[plan/11]`, `[auto-claude-features/14]`): portfolio-map resolves old
  links and `phase:` values with it during the transition.
- Task numbers never change: `016-plan-as-data.md` stays `016`. New tasks continue after the highest number (`E next`).
- Fine-grained items group into tasks a person would recognise; aim for 5 to 30 tasks in a new repo.
- A phase is a feature or big task a person would name ("Jira sync", "Board view"); its tasks are one per area it
  touches (areas.md, *How a feature splits*). Don't make phases per area ("all UI work"): the areas are on the
  tasks.

**Show the map before moving anything**, as a table (phase folder, title, old ids, tasks), and say which features
go to `backlog/`. Move on without waiting unless a grouping is a real choice (two sub-plans that might be one phase,
a plan with one row per feature in a repo with more than 20 features): then ask once, with the map.

## 4. Write `epic/`

In this order, so each writer has what it needs:

1. `epic/EPIC.md` from `<PLUGIN>/templates/EPIC.md`: `title` the product's name and what it is (writing.md), `owner` the repo owner's GitHub login
   (`gh api user --jq .login` when the user is the owner; ask when unsure), `summary` one sentence, `status_note`
   what the plan's *Status:* line said. `## Description` from the plan's intro and the README, `## Goals` from its
   goals, `## Waiting on the owner` from its waiting list. `created` the first commit day of the oldest plan file
   (`git log --follow --format=%as -- <file> | tail -1`), `updated` today.
2. `epic/README.md` from `<PLUGIN>/templates/epic-README.md`.
3. One `epic/NN-slug/PHASE.md` per phase (`E new-phase --num NN --slug S --title T --summary S` writes the skeleton,
   then edit it), its title the feature as a user names it (writing.md), never the old id or a step number: `## Description` the phase's prose and sub-topics, `## Done when` its exit checks as `- [ ]`/`- [x]`,
   `status` from the row (Done → `done`, In progress / Built / In review → `in-progress`, Blocked → `blocked`,
   Planned / Next / Not started → `todo`, dropped → `rejected`), `prs` the merged PRs the row names
   (`<repo>#<n>`), `left` the row's *What is left*, `repos` the other repos it changes, `legacy_ids`.
4. Each feature: `E migrate-feature docs/features/NNN-slug.md --to epic/NN-slug`. It runs `git mv`, converts the
   front matter (`draft` → `todo`, `ready` → `todo` + `ready: true`, an integer priority to a name, `phase:`,
   `plan:`, `subtasks:` removed and sub-tasks added as checks), adds `reporter`, `created` from git, `updated`,
   turns Done when bullets into checkboxes, folds `## Work log` into comments and puts the area label in front of
   the title (`Backend - APIs: …`; components get their area first, step 2). Then read the file and fix what the
   script can't: relative links (`../plans/x.md` → the PHASE.md that replaced it), a `## Done when` or `## Why` that
   a `ready: true` task lacks (add it from the What, or drop `ready` and say so).
5. New tasks for planned work no feature covers: `E new-task --phase NN --title T --component C --summary S`, then
   fill What, Why and Done when. Never set `ready: true`: only the owner queues paid factory work.
6. Remaining worklog files: append each entry as a `migration` comment (`E comment <file> --login <owner> --source
   migration --ref "worklog <file name>" --body-file <entry>`) on the node it describes, then `git rm` the file.
7. Old plan files: after their content is in EPIC.md and the PHASE.md files, `git rm docs/plan.md docs/plans/*.md`
   (and `PLAN.md`). Replace `docs/features/` with a single `docs/features/README.md` that is a table of old path →
   new path, so links from other repos still lead somewhere. Remove `docs/plans/` when empty. Keep `docs/roadmap.md`,
   `docs/memory/`, `docs/adr/` and other docs.
8. **Check every item against the repo and rewrite it** (`reference/writing.md`):
   1. `E evidence` (all tasks): per task, where it was planned and with which status, the merged and open PRs and
      the commits that name it, whether the files it names exist, and the status that points to. Lines marked `!`
      are where the old file and the repo disagree.
   2. For each task, read the merged PRs' diffs (`gh pr diff <n> --name-only`, then the files) and the code it
      names, then set the status from what is really there (`E set <file> status=…`), tick the Done when checks
      that are true, and rewrite the title, `summary` and `## What` to describe what was built (done) or what is
      left to build (open). Add the PRs and main files to `## Notes`.
   3. Append its history comment: `E history <file> --now "<status>: <what you found>" --write --login <owner>`.
   4. Each phase: `status` from its tasks (and `done` only when every task and check is), `prs` every merged PR of
      its tasks, `left` what is really left, its Done when checks ticked from the evidence, and one `migration`
      comment: where it was planned (its `legacy_ids`, the old plan's row) and where it stands.
   5. EPIC.md: `status` from the phases, `status_note` one line on where the plan stands today.
   6. `E gaps`: 0 items left, or each one explained in the PR body.
9. One `migration` comment on EPIC.md: what was moved from where, and that phase numbers changed (old ids in
   `legacy_ids`).
10. `E render`, then `E check` until it reports 0 errors.

Fix links into the moved files from the rest of this repo (`grep -rn "docs/features/\|docs/plan" --include=*.md`).
List links from other repos (ADRs, READMEs, the blog) in the PR body; fix them only when the user asks.

## 5. Check

- `E check` (0 errors).
- When a portfolio-map clone is on the machine (look next to the repo, `../portfolio-map`), its check is the
  authoritative one: `uv run --quiet --project <portfolio-map clone> portfolio-map epic check <repo>`.
- `git status`: only `docs/` and `epic/` changed, plus the link fixes. No `CLAUDE.md`, `.claude/` or text that
  mentions an AI assistant; write as the repo owner would.
- `git diff --stat -M` shows the features as renames (history kept).

## 6. Commit and PR

One branch `portfolio/epic-setup-<YYYYMMDD>`, one PR titled `Track the work in epic/ (Epic, Phase, Task)`. Use the
git-operations skill when it is available. The PR body: the phase map table, counts (phases, tasks, comments), the
old → new paths, a table of every task whose status changed from its old file (old → new, the evidence), links from
other repos left to fix, and these effects of the move:

- the portfolio map reads the repo from `epic/` once the PR merges (portfolio-map 2026-11-29 and later);
- until the epic-layout plan's phase 4 ships, the software factory (`/factory`), portfolio-map's *Add task* and
  *Generate tasks*, and the homelab runners' task scripts still look in `docs/features/`: they won't find this repo's
  tasks until then;
- don't use *Connect to Jira* on the repo before the plan's phase 3 (Jira sync remap) is merged.

Never merge the PR unless the user's instructions for this repo allow it.

## New repo (nothing to move)

Same steps without the moves: write `docs/project.yaml`, EPIC.md, the phases the README or the user's brief gives
(at least one, `00-…`), and tasks for what exists (`status: done`, found from the merged PRs and the code, with a
history comment naming the PRs that built it) and what is planned (`status: todo`), titled and written as in
`reference/writing.md`. With
nothing planned yet, one phase `00-foundations` with the delivered work and an empty `backlog/` is enough.
