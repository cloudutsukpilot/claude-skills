# software-factory

A software factory you can run in any repo. You write feature requests as files in `docs/features/`, or as task
files in `epic/` on a repo that tracks its work there (portfolio-map's `portfolio/v2`);
`/factory run` takes each `ready` one through a fixed pipeline of agents and scripts, and every
feature ends as a reviewed pull request. **The factory never merges**: you read the PR and merge it,
or send feedback for another round.

```
docs/features/NNN-slug.md (status: ready; complexity hint, references, images in docs/features/assets/)
  or epic/NN-slug/NNN-slug.md (status: todo + ready: true; the phase from the folder, its agent from PHASE.md)
  ┆ docs/memory/ lessons that match it → "Before you start" checklist for intake and the builder
  → intake      worth building? at what scope? risk + surfaces + tier (or asks you, or rejects)
  ├ quick:      [script] short spec.md from intake's criteria or Done when; no spec-writer, code lens only
  → spec-writer spec.md with checkable acceptance criteria               (standard, complex)
  ├ complex:    spec-critic → critique.md → spec-writer revises once → builder
  → builder     commits in its own worktree, build.md               ◄──────────┐
  → [script]    secret scan of the new commits, push factory/NNN-slug, draft PR │
  → gate        your .factory/checks.sh, gitleaks, protected paths, conflicts ─FAIL┤
      └ conflict → resolver   base merged into the branch, conflicts resolved, checks, pushed → gate again
  → qa          runs each acceptance criterion (tests, app, Playwright) ─FAIL┤
  → reviewers   code + the lenses intake flagged, in parallel ───────CHANGES───┘
  → insights    what this job learned → docs/memory/, one commit on the branch
  → approver    RECOMMEND or ESCALATE, posted on the PR, PR marked ready
  → you         merge, or /factory feedback
```

The design follows the "software factory" idea from zazencodes (a fixed pipeline where scripts move
the state and agents only judge), written from scratch for this marketplace.

## Install

At user scope, so `/factory` works in every project:

```
/plugin marketplace add cloudutsukpilot/claude-skills
```

```
/plugin install software-factory@cloudutsuk
```

Restart Claude Code. The skill is `software-factory:factory` (type `/factory` and pick it). It needs
`python3`, `git` and an authenticated [`gh`](https://cli.github.com/) that can push to the repo.

## Set up a repo

In the repo, run `/factory init`. It writes:

```
.factory/.gitignore     jobs/  (job state is runtime data)
.factory/checks.sh      the repo's lint/test/build commands: the gate
.factory/config.json    optional overrides (models, reviewers, escalate_paths, …)
.factory/lenses/*.md    optional repo-specific checklists for reviewers
docs/features/README.md
docs/plans/README.md    plans live here in every repo (an older docs/plan.md stays, linked from it)
docs/memory/*.md        the repo's memory: gotchas, co-changes, patterns (filled by the insights step)
```

and opens a PR with them. `checks.sh` starts as a proposal read from your CI: `factory.py init --propose-checks`
takes the lint, test and build commands `.github/workflows/*.yml` runs on pull requests, names the workflow, job and
step of each, comments out the ones it isn't sure of and leaves out what needs secrets, services, a deploy or only the
network; `/factory init` asks you to confirm it before anything is committed. See
[reference/repo-setup.md](reference/repo-setup.md).

The gate also scans for secrets with [gitleaks](https://github.com/gitleaks/gitleaks) (below, *Secret scan*): install
it where the factory runs (`gitleaks version` must work; the release binaries are on its GitHub releases page, check
the sha256 against the release's `checksums.txt`), or set `"gate": {"secret_scan": false}` in
`.factory/config.json` to run without it.

## Use it

```
/factory new <description>      write docs/features/NNN-slug.md (status: ready), or an epic/ task file, and open a PR
/factory check <feature>        is it ready to run with nobody to ask? fixed rules, then intake's questions now
/factory run [<feature>]        work every ready feature (or one), `concurrency` at a time; resumes jobs
/factory run <feature> --approved-by <login>
                                one task the owner marked ready on portfolio-map's board (no `ready: true`)
/factory status                 every job: stage, round, reviews, PR
/factory answer <job> <text>    answer intake's questions on a needs-info job
/factory feedback <job> <text>  another build round on a job waiting for you
/factory update <job> [--pr N]  a PR waiting for you fell behind its base: merge the base in (resolver on a conflict);
                                a job that ran on a runner is adopted from its PR first
/factory recover <job>          rerun the step recovery gave up on (a lasting rate limit, a stuck builder)
/factory reject <job> <reason>  drop a job: closes its PR, removes its worktree
/factory sync                   mark jobs whose PR you merged or closed
```

Only features with `status: ready` **on the base branch** run, so queuing a feature is a reviewed
change too (the one exception: a task the owner marks ready on portfolio-map's board, below). The file format is in [reference/feature-format.md](reference/feature-format.md).

### Marked ready on the board

portfolio-map's board keeps a task's readiness itself (homelab-gitops ADR 0132): dragging a card from *To do* to
*Ready* is the owner's approval, with no PR, and the board starts the factory for that one task with
`/factory run <feature> --approved-by <login>` (on a runner, homelab-gitops `portfolio-tasks.yaml` task `build`).
`factory.py create <feature> --approved-by <login> [--approved-at <ISO-8601 UTC>]` then takes a task with
`status: todo` and no `ready: true`, or a docs/features/ file in `draft` or `ready`; it still refuses one that is
done, rejected, in progress, blocked, not on the base branch or already has a job. `job.json` keeps
`approval: {"by", "at", "source": "board"}` (`{"source": "file"}` for a file's own `ready`), and the PR body and the
task's `factory` comment say *Marked ready on the board by @login at time*. `factory.py check <feature>
--approved-by <login>` is the readiness check for such a task. `factory.py queue` doesn't change: a plain
`/factory run` never builds a task the board marked ready.

### Tasks in epic/

On a repo whose `docs/project.yaml` says `schema: portfolio/v2`, the queue is `epic/` (portfolio-map's
`portfolio-epic/v1`, homelab-gitops ADR 0129): a task file `epic/<phase>/NNN-slug.md` with `status: todo` and
`ready: true` runs; its phase is its folder and the phase's `PHASE.md` `agent:` picks its coding tool; its
`## Done when` is a `- [ ]` checklist that QA reports item by item; its images are in the phase folder's `assets/`.
The job keeps the task's number (`factory/NNN-slug`). When the job ends at the approver, `factory.py finish` closes
the task in the job's own branch before marking the PR ready: `status: done`, `ready` removed, the checks QA
verified ticked, one `factory` entry under `## Comments` (what was built, the PR, the checks), and EPIC.md's
Progress row of the phase; the portfolio's Jira sync posts that comment once the PR is merged. `docs/features/` is
still read, so a repo works the same before and after its migration. Details: feature-format.md, *Tasks in epic/*.

### Complexity tiers: quick, standard, complex

Not every feature needs the same process. A feature may carry a hint, `complexity: quick | standard | complex` in
its front matter (its author's guess, or portfolio-map's *Add feature…* wizard); **intake decides** the tier, writes
it as `TIER:` in `intake.md` with a `## Tier` reason, and may override the hint when the code says otherwise (the
reason is then required). `factory.py advance <job> spec` records `tier`, `tier_source` (`intake`, `hint`,
`default` or `config`) and `tier_reason` in `job.json`. Without a hint or a `TIER:` line the job is
`tiers.default` (`standard`).

| Tier | What changes |
|---|---|
| `quick` | No spec writer. Intake adds a numbered `## Acceptance criteria` to `intake.md` (or the feature's `## Done when` bullets are used), and `factory.py` writes a short `spec.md` from it and intake's Scope, then moves the job straight to `build`. Only the code lens reviews it (`tiers.quick.reviewers`; `always_reviewers` still apply). QA still exercises every criterion, and the approver escalates a quick job that grew past its tier. A quick tier needs `RISK: low` and no `security` surface: intake choosing it otherwise is refused, and a quick *hint* on such a job runs as `standard`. |
| `standard` | The flow above, unchanged. |
| `complex` | After the spec writer, the `spec-critic` agent (`agents/spec-critic.md`, `models.spec-critic`, Opus) reads `spec.md` against the feature, intake's Scope and the code, and writes `critique.md`: `CRITIQUE: OK` or `REVISE`, with findings `- S-1 [gap\|untestable\|edge-case\|assumption] … Fix: …`. On `REVISE` the spec writer gets **one** revision round and answers each finding under `## Critique` in `spec.md` (`- S-1 addressed: …` / `- S-1 not taken: …`); `advance` refuses a revision that skips one. Then the build. `tiers.complex.critic_rounds` (1) bounds the passes, and `tiers.complex.reviewers` adds lenses. |

The critique stage is internal: the published status shows it as `spec` (description `spec · critique`), and the
status JSON carries an optional `tier`. A copilot job's `drive` follows the same tiers.

### Specs and design: living specs, consistency, plan, bug mode, principles

Ideas from [OpenSpec](https://openspec.dev/) and [Spec Kit](https://github.com/github/spec-kit), in the factory's own
formats (0.19.0; the plan: `docs/plans/software-factory-specs.md`). Neither tool is installed or called.

- **Living specs** (`specs.enabled`, default on): `docs/specs/<component>.md` says what each component does
  today, one `### R-<component>-NNN <title>` block per requirement with a SHALL statement, `- Scenario:` and
  `- Check:` lines ([reference/specs-format.md](reference/specs-format.md)). The spec writer reads the component's
  file and lists what the job changes under `## Spec changes` in `spec.md` (`### ADDED|MODIFIED|REMOVED R-…`, each
  with `- Criteria:` naming the acceptance criteria that show it). `factory.py finish` merges the changes whose
  criteria the last QA round ticked into `docs/specs/`, as one commit in the job's branch, so the PR carries the
  behaviour change next to the code; the others are named in the PR comment as left out. The status JSON carries
  `spec_changes` (the merged ids). `factory.py init --specs` writes `docs/specs/README.md`.
- **Consistency check** (`specs.consistency`, default on): `advance <job> build` from `spec` refuses a spec.md
  whose acceptance criteria don't cite the requirements they show (`1. [R1] …`), whose requirements or Done when
  checks aren't covered under `## Coverage` (`- D1: criteria 1, 3`, `- D2: out of scope: <why>`,
  `- R4: no criterion: <why>`), or whose spec changes don't fit `docs/specs/` (an ADDED id that exists, a MODIFIED
  one that doesn't). The refusal goes back to the spec writer like any other. `factory.py spec-check <job>` runs it
  without moving the job; a quick job's script-written spec skips it.
- **Plan step** (`plan.complex`, default on; `plan.standard`, default off): after the spec, the `planner` agent
  (`agents/planner.md`, `models.planner`) writes `plan.md`: Approach, Files to change, Data and contracts, Risks and
  rollback, and How it is tested, with a line per acceptance criterion (`advance` refuses one that skips a
  criterion). On a complex job the spec critic reviews the spec and the plan together; a REVISE sends the spec to
  the writer and then the plan to the planner (`Revise the plan. Reason: critique.md.`). The builder follows the
  plan and reports `## Plan deviations` in build.md (refused without it). The stage is published as `spec`
  (`spec · plan`).
- **Bug mode** (`type: bug` on the feature or task, or intake's `TYPE: bug`): the builder commits a failing
  reproduce test before the fix and names it in build.md (`## Reproduce test`: command and commit). The gate checks
  out that commit and runs the command, which must fail, then runs it on the head, which must pass
  (`## Bug: red-green` in `checks.md`; `bugs.red_green`, `bugs.timeout_minutes`). QA adds `BUG: verified | partial
  | failed` under its verdict, and `finish` escalates anything but `verified`. The status JSON carries `type: bug`.
- **Principles** (`principles.file`, default `docs/principles.md`): up to `principles.max_rules` (15) numbered
  rules, `- P-1 <rule>`, that the repo never breaks. When the file has one, the spec writer, critic (finding kind
  `principle`), planner, builder, reviewers and approver get `Principles: docs/principles.md` on their paths line;
  decision.md must have `## Principles`, and a `P-n broken` line there makes `finish` escalate. `/factory init`
  drafts the file with the owner; `factory.py principles-check` validates it.
- **Drift check**: `factory.py specs-check [--base <ref>]` validates `docs/specs/` (ids, SHALL statements,
  scenarios, `- Check:` lines that name a file that exists) and, with `--base`, warns when the branch changes a
  component's files (`paths:` of its entry in `docs/project.yaml`) but not its spec. Add it to `checks.sh` to run
  it in the gate and in CI.

The spec critic's finding kinds are now `gap`, `untestable`, `edge-case`, `assumption`, `contradiction` (the spec
changes a living requirement without saying so) and `principle`.

### References and images

A feature can point at files: `references:` in its front matter, a list of repo paths, folders and globs
(`src/board/*.tsx`), and images kept next to it in `docs/features/assets/NNN-<name>.png` (`.jpg`, `.jpeg`, `.gif`,
`.webp`, `.svg`), or linked in its text as `![sketch](assets/014-board.png)`. Intake, the spec writer, the spec
critic and the builder get them on their paths line (`References: …. Images: ….`) and read them; images are viewed
as images. `job.json` keeps them as `references` and `images`. `/factory check` refuses an entry that isn't a
relative repo path or matches no file, a linked image that isn't in the repo, and a non-image in
`docs/features/assets/` named for the feature. The format is in
[reference/feature-format.md](reference/feature-format.md).

### Job status on the pull request

Job state in `.factory/jobs/` lives on the machine that ran the job, so a run on a CI runner loses it.
Once a job has a PR (the factory opens it when the first build passes to the gate), every stage change
also publishes the job's status on that PR, so a board (portfolio-map, a phone) can read it from GitHub:

- A **commit status** `factory` on the PR head: `pending` while the job runs, `success` when the approver
  recommends, `failure` when it needs you (escalated, blocked, rounds used up) or was rejected, `error`
  when `factory.py` crashed. Its description reads like `build · round 2/3 · 3/5 subtasks`, and it links
  the Actions run when `GITHUB_RUN_ID` is set, otherwise the PR.
- **One PR comment**, edited in place, that starts with `<!-- portfolio-factory-status -->`, then a line
  for people, then a fenced `json` block (schema `factory-status/v1`):

```json
{"schema": "factory-status/v1", "job": "004-dark-mode", "feature": "004",
 "feature_file": "docs/features/004-dark-mode.md", "branch": "factory/004-dark-mode",
 "stage": "build", "round": 2, "max_rounds": 3, "subtasks": {"done": 3, "total": 5},
 "outcome": null, "updated": "2026-11-29T10:00:00Z", "trace_url": null}
```

`stage` is one of `intake`, `spec`, `build`, `gate`, `resolve`, `qa`, `review`, `approver`, `needs-info`,
`needs-human`, `done`, `rejected` (`approve` is published as `approver`, `recommended` as `done`, and the
insights step as `review`, with the description `review · insights`, since 0.9.0; the spec critic's `critique` as
`spec`, with `spec · critique`, since 0.12.0). `resolve`
(since 0.8.0) means the conflict resolver is working on the branch; a reader that doesn't know a stage should show
it as `gate`.
`round` is the round being built or judged, and `max_rounds` the round the job goes to you at (it grows
by `max_rounds` with each `/factory feedback`). `subtasks` counts the numbered acceptance criteria in
`spec.md` and the ones marked `[x]` by the newest `round-N/qa.md` (QA exercised them), or by `build.md` before
QA has run or when it is off; it is `null` without a spec. `outcome` is `null`,
`recommend`, `escalate` or `rejected`. `trace_url` is
`$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID` on Actions, otherwise `null`.

Since 0.10.0 the JSON may also carry three optional fields (the schema stays `factory-status/v1`; a reader that
doesn't know them ignores them): `issue_key` (the Jira issue the job works, below) and, once QA has reported the
feature's sub-tasks, `subtasks_done` (the 1-based indices of the feature's sub-tasks that the newest `qa.md` ticks)
and `subtasks_total`. A reader must not take a missing `subtasks_done` as "none done". Since 0.12.0 it may carry
`tier` (`quick`, `standard` or `complex`) once intake has decided it. Since 0.20.0 it may carry `paused` (`{by, at, step}`) while the owner has control of
the job (*Live view and take control*).

Publishing uses `gh api` (the `gh` login, or `GH_TOKEN`) and is best effort: a failure prints a warning
and never fails the job. Turn it off with `"publish_status": false` in `.factory/config.json`;
`factory.py publish <job>` publishes again by hand, and `FACTORY_PUBLISH_DRY_RUN=1` prints what would be
sent instead. Commit statuses rather than a check run, because the Checks API only takes GitHub App
tokens and the factory runs with the owner's token.

### Secret scan

Every job's commits are scanned for secrets with gitleaks (config `gate.secret_scan`, default `true`;
`gate.gitleaks_bin`, default `gitleaks` on `PATH`, or a path), twice:

- **Before the push.** `advance <job> gate` scans the commits it is about to push (since the branch on `origin`, or
  the base in round 1). A finding refuses the advance and **nothing is pushed**; `.factory/jobs/<job>/secret-scan.md`
  lists each finding and says how the builder rewrites those unpushed commits without it.
- **In the gate**, after the repo's checks: every commit the branch adds (`origin/<base>..HEAD`, only the lines they
  add, so a secret already on the base isn't the job's). A finding still in the branch fails the gate, and the
  builder removes it. A finding only in history (already pushed, then removed) goes straight to `needs-human`: the
  factory never rewrites pushed history, so you rotate the credential and decide what to do with the branch.

What the scan uses and shows:

- The **base branch's** `.gitleaks.toml` and `.gitleaksignore` (gitleaks' default rules when the base has no
  config), never the branch's, and inline `gitleaks:allow` comments are ignored: a branch can't silence its own
  finding, as it can't change `checks.sh`.
- Reports are redacted (`--redact`): the `## Secret scan` table in `round-N/checks.md` names the rule, file, line,
  commit and whether it is still in the branch, never the secret; `gitleaks.json` and `gitleaks.log` next to it are
  gitleaks' own redacted output.
- **The builder removes a secret; it never allowlists it.** A job that changes `.gitleaks.toml` or `.gitleaksignore`
  anywhere, or adds a `gitleaks:allow` comment, gets `## Secret allowlist changed by this job` in `checks.md`, the
  security reviewer joins the round whatever intake said, and `factory.py finish` turns a RECOMMEND into ESCALATE:
  only you add an allowlist entry.
- Without gitleaks, the push and the gate fail with a message that says to install it or turn the scan off;
  `init-check` lists it. `insights-done` scans the docs/memory commit too and drops it if it holds a secret.

On the homelab runners (homelab-gitops `portfolio-tasks`), gitleaks is installed at a pinned version and sha256,
like the coding CLIs.

### QA: every acceptance criterion exercised

After the gate passes, the `qa` agent takes the numbered `## Acceptance criteria` of `spec.md` one by one and
checks each by doing it: it runs the command or tests that cover it, runs the app or CLI on the job's own port,
or, for a page, drives it with Playwright when the repo has it (`qa.ui`) and saves a screenshot. It writes
`round-N/qa.md`, one line per criterion:

```
QA: FAIL

## Acceptance criteria
1. [x] `npm test` passes — `npm test` exit 0: "Tests: 41 passed"
2. [ ] The choice survives a reload — Playwright on :5144/settings: dark before reload, light after: round-2/qa-2.png
```

The feature's own **sub-tasks** (its `subtasks:` list, else its top-level `## Done when` bullets, the items a
tracker such as portfolio-map's Jira mirror shows as Sub-tasks) are not the spec's criteria, so QA reports them too,
in a section of their own, each with the criteria that cover it:

```
## Feature sub-tasks
1. [x] The toggle is on /settings — criteria 2
2. [ ] The choice survives a reload — criterion 3 (failed)
```

`factory.py prompt <job> qa` lists the sub-tasks in order. A sub-task is `[x]` only when it names at least one
criterion and all of them passed; one the spec doesn't cover stays `[ ]` (it doesn't change the verdict). The ticked
ones are published as `subtasks_done`.

`factory.py qa-done` refuses a report that skips a criterion or has a line without evidence, or, when the feature
has sub-tasks, one that leaves the section out, skips a sub-task, or ticks one without a passing criterion. All `[x]` → the
reviewers; any `[ ]` → the builder, with the report as the next round's input (it counts against `max_rounds`,
like a failed gate). `"qa": {"enabled": false}` in `.factory/config.json` keeps the old flow (gate → reviewers).

### Conflicts: the resolver

When the gate finds that the job's branch conflicts with its base (another PR merged on the base in the
meantime), it doesn't send the conflict to the builder. `factory.py` merges the base into the branch in the
job's worktree (`git merge --no-commit origin/<base>`), records the conflicted files in `job.json`, writes
`resolve-context.md` (each file, the kind of conflict, and the commits on each side that touched it, with their
PR titles) and moves the job to `resolve`, without using a round. The `resolver` agent (`agents/resolver.md`,
Opus by default, `models.resolver`) resolves each file keeping both sides' intent, commits the merge, runs
`.factory/checks.sh` and writes `resolve.md`: per file what the branch changed, what the base changed, how it was
resolved, and a confidence (`high`, `medium`, `low`).

`factory.py resolve-done <job>` checks the work: the merge commit is the one it started (parents: the branch's
head and the base), no conflict markers are left, and the checks pass. Then it pushes the branch (a normal push)
and runs the gate again, so QA and the reviewers see the merged branch. A file with `low` confidence, `RESOLVE:
UNRESOLVED`, or checks that still fail after `resolve.retries` (2) more tries send the job to `needs-human`: the
merge is undone in the worktree (the attempt kept on the local branch `factory-resolve/<job>`), nothing is pushed,
and `decision.md` says why.

**Merge, not rebase.** Merging the base into the branch only adds a commit, so the push is a normal one. A rebase
rewrites the branch and needs a force-push, which the deny rules and pre-push hooks of an unattended session
block, and it would move the commits the reviews and the `factory` status point at. The merge commit also keeps
the resolution in one place to review (`git show --remerge-diff <merge>`).

**An open PR waiting for you** (`recommended` or `needs-human`) that falls behind or conflicts after other merges:
`/factory update <job>` (`factory.py update`; portfolio-map's *Update branch* calls it) runs the same flow. A
clean merge is committed, checked and pushed on its own. A conflict goes to the resolver; if its resolution
changed nothing beyond the conflict hunks, the job goes back where it was and the approver's verdict stands,
otherwise it goes through the gate, QA, reviewers and approver again with a fresh round budget. Either way the PR
stays open for you to merge.

**A job that ran elsewhere** (on a runner, so its `.factory/jobs/<job>/` stayed in the runner's pod): `factory.py
update <job> [--pr N]` adopts it from its open PR first (`factory.py adopt` does only that). It reads the PR (`gh pr
view`) and its `factory-status/v1` comment and rebuilds a minimal job: the branch (`factory/NNN-slug` or
`factory/NNN-KEY-slug`, the key kept), the base, the feature file (the status comment's, else the
`docs/features/NNN-*.md` the PR changes, else the one on the base), the round, and the waiting stage (`done` +
`recommend` → `recommended`, `escalate` → `needs-human`; with no status comment a ready PR is `recommended` and a
draft `needs-human`). It refuses a closed PR, a fork, a branch that isn't a factory branch or another job's, and a
status that says the job is still running or was rejected. The PR is `--pr`, else `FACTORY_UPDATE_PR`, else the
one open PR on `factory/NNN-*`. `adopted.md` keeps the PR's description and last status for the resolver, which
has no spec or build notes; and since QA and the reviewers can't run again without a spec, an adopted job whose
resolution went beyond the conflict hunks stops at `needs-human` (pushed, for the owner to review) instead of
going to the gate. The published status keeps the subtask counts the job last published. homelab-gitops'
`portfolio-tasks` `update` task (portfolio-map's *Update branch* on the cluster) runs this on a runner. `"resolve": {"enabled": false}` sends conflicts to the builder as a gate failure, as
before 0.8.0.

### Memory and the "Before you start" checklist

Each repo keeps what its jobs learned in `docs/memory/`: `gotchas.md` (traps, with the files or component and how to
avoid them), `co-changes.md` (files that change together) and `patterns.md` (conventions that worked), plus a
`README.md`. Each entry is short, dated, names the job and PR it came from, and is tagged with component ids from
`docs/project.yaml` and paths. It is plain Markdown on the base branch, changed only by a job's own PR: reviewable,
no service to run, and a terminal or a cloud session on the repo reads it as it is. The format, the budget and
the matching are in [reference/memory-format.md](reference/memory-format.md).

- **Insights.** After a review round with every verdict PASS, the job goes to `insights`: the `insights` agent
  (`agents/insights.md`, `models.insights`, Sonnet) reads the job's history (intake, spec, build log, failed gates
  and QA, review rounds, `resolve.md`) and its diff, and commits only the lessons a later job would need to
  `docs/memory/` as one commit on the branch, or nothing (`INSIGHTS: NONE`). `factory.py insights-done` checks the
  commit (only `docs/memory/`, the format, each new entry's source), counts `used`, keeps each file within
  `memory.budget_lines` (the least used and oldest entries go first), runs the checks and pushes; then the
  approver. Memory never stops a job: a failing step or failing checks drop the commit and the job goes on.
- **Prediction.** `factory.py prompt <job> intake|builder` adds a **Before you start** block: the entries whose
  component, paths or keywords match the feature and the files its spec names (plain matching, no embeddings),
  also written to the job's `checklist.md`. The builder answers each item in `build.md` (`- G-1 applied: …` /
  `- G-1 not relevant: …`), and `advance … gate` refuses a `build.md` that skips one. `factory.py checklist
  <job or feature file>` prints the list; `factory.py memory-check` validates a `docs/memory/` folder.

`"memory": {"enabled": false}` in `.factory/config.json` turns both off.

### Recovery

- **A failed agent step** (a rate limit, an API or connection error, an agent that ends without its file) is
  retried after a backoff: `recovery.backoff_minutes` (default 1, 5, 15), up to `recovery.retries` (3) times,
  then the job goes to `needs-human`. `factory.py retry` counts the attempts and records each in the job's
  history; `factory.py wait` sleeps until the next one is due.
- **A stuck builder**: past `recovery.build_timeout_minutes` (60; QA has `recovery.qa_timeout_minutes`, 30, and the
  resolver `recovery.resolve_timeout_minutes`, 30)
  the orchestrator stops it, `factory.py timeout` records it and writes the agent's last state (commits,
  uncommitted changes, diff) to `round-N/timeout-builder-1.md`, and the builder starts again once with that
  note. A second timeout goes to `needs-human`.
- A job recovery gave up on shows as `stalled at <step>` in `factory.py queue`; `/factory recover <job>` runs that
  step again once the cause is gone. CI runs use the same rules without asking anyone.

### Jira issue keys

When a job works a Jira issue (portfolio-map mirrors each feature to a Jira Task), its key goes where GitHub for
Jira looks, so the issue's Development panel lists the branch, the commits and the PR without an API call:

- the branch is `factory/NNN-KEY-slug` (`factory/014-PMAP-123-board-view`), which still matches `factory/NNN-*`;
- every commit subject starts `KEY: `: the ones `factory.py` makes (the base merge for the resolver, the memory
  count) and the ones the builder, the resolver and insights make (their prompt line says `Issue: KEY.`);
- the PR title starts `KEY ` (`PMAP-123 Board view`), and the PR body links the issue when its URL is known (else
  just the key), with the feature's sub-task keys when there are some;
- the published status carries `issue_key`.

The key comes from `factory.py create <feature> --issue-key KEY [--issue-url URL]` (`/factory run 014 --issue
PMAP-123`), else from the environment: `FACTORY_ISSUE_KEY`, with `FACTORY_ISSUE_URL` (the issue's
`https://<site>/browse/KEY` link), `FACTORY_ISSUE_SUBTASKS` (the sub-task keys in order, comma-separated) and
`FACTORY_ISSUE_FEATURE` (a feature number: the key applies to that feature only). It is fixed when the job is
created; a malformed key is ignored with a warning. No key is ever written to the repo. The homelab's
`portfolio-tasks` runs look the key up in portfolio-map before the session starts (homelab-gitops
`.github/actions/portfolio-tasks`), and when a job started before its feature reached Jira, portfolio-map adds the
key to the PR title on its next sync.

### Coding tool: Claude Code or GitHub Copilot CLI

Each feature is worked by one coding tool, `claude` (Claude Code, the default) or `copilot` (GitHub Copilot CLI). The
first of these that is set decides:

1. the feature's `agent:` (front matter);
2. its phase's, in `docs/project.yaml`: `phases: {<plan slug>/<n>: {agent: copilot}}` (the phase id is the feature's
   `phase:`);
3. the project's `agent:` in `docs/project.yaml`;
4. `FACTORY_DEFAULT_AGENT`, else `claude`.

`factory.py agent-for <feature>` prints the tool and where it comes from (tab-separated: `copilot`, `phase plan/2`, `001-dark-mode`). The
tool is recorded in `job.json` when the job is created, so a job keeps its tool; `queue` marks the rows of a copilot
job or feature with `agent copilot`, and `check` prints an `agent:` line.

**A `claude` job** runs as before: the `/factory` session spawns the plugin's agents as subagents.

**A `copilot` job** is driven by `factory.py drive <job>`, which walks the same stages as the session (SKILL.md
section 3) and runs each agent step with `factory.py run-step <job> <step> --tool copilot`:

- `agents/<role>.md` is rendered as a Copilot CLI custom agent, `$COPILOT_HOME/agents/software-factory-<role>.agent.md`
  (default `~/.copilot`): the same instructions, a short note on Copilot's tool names, and the role's tools mapped to
  Copilot's (`Read` → `read`, `Grep`/`Glob` → `search`, `Bash` → `execute`, `Edit`/`Write` → `edit`; intake still has
  no shell). `factory.py copilot-agents [<dir>]` renders them by hand.
- One `copilot -p "<prompt>" --agent software-factory-<role>` per step: the prompt is `factory.py prompt` plus the
  step line, with `--no-ask-user`, `--no-auto-update`, `--disable-builtin-mcps`, `--output-format json`,
  `--allow-all-tools` (a non-interactive run denies anything it would ask about) or, when `FACTORY_COPILOT_ALLOW_TOOLS`
  names a file of Copilot CLI patterns (one per line, such as `write`, `shell(uv:*)`), one `--allow-tool` per line in
  its place (the homelab runners write it from the repo's type: a command allowlist), the deny rules as `--deny-tool`
  (`shell(gh pr|api|repo|secret|variable|workflow|release)`, `shell(git push)`, `shell(git config)`,
  `github-mcp-server(merge_pull_request)`; Copilot matches git and gh rules on the first subcommand only, so each
  names a whole one, and no step needs `gh`), `--secret-env-vars` for the tokens, and `--add-dir` for the plugin, the repo, the job folder and
  the worktree only (paths and URLs stay checked: never `--yolo`). `copilot.models` in `.factory/config.json` maps
  the job's model names to Copilot's; empty keeps Copilot's default.
- Around every step, whatever the tool does: a `gh` shim first on `PATH` that refuses and logs a merge, git config
  for the step's process that sends every push nowhere (`factory.py` pushes, outside the step), and after the step a
  scan of its JSONL log (`.factory/jobs/<job>/copilot/<step>-k.jsonl`, transcript `-k.md`) for any merge call. A
  merge call, or a commit with a Copilot `Co-authored-by` trailer, stops the job at `needs-human`.
- The done commands, refusals (the step runs once more with the refusal quoted), retries with backoff and timeouts
  are the ones the session uses; `drive` prints one line per move and stops when the job waits for you or ends.
- `factory.py copilot-check` (and every `drive` and `run-step`) checks first: the CLI starts, a non-interactive run
  has `COPILOT_GITHUB_TOKEN` (no fallback to Claude Code), and Copilot's settings have
  `"includeCoAuthoredBy": false`.

What Copilot CLI can't do the same way: the reviewers of a round run **one after another**, not in parallel (one
agent per `copilot -p`); `drive` runs one job, so run one `drive` per job for several. The readiness check
(`/factory check`) keeps using the session's intake. Sources and what is assumed: `reference/copilot-cli.md`.

### Live view and take control

portfolio-map's board has **Watch** and **Take control** on a job that runs on one of the homelab hosts (infra-local
`host/portfolio-terminal`, which reads the job from its folder there; since 0.20.0). The factory's part is a pause, a
hand-back, and the records the host reads.

| Piece | What it is |
|---|---|
| Where the host finds jobs | Every job that a driver works on this machine is listed in `<cache>/software-factory/jobs/<repo>-<tag>/<job>.json` (`repo`, `job`, `job_dir`, `worktree`; `<cache>` is `$XDG_CACHE_HOME`, else `~/.cache`, as for the worktrees) |
| Who drives it | `job.json` `driver`: `{pid, kind, host, cwd, at, session}`. `kind` is `drive` (a copilot job's `factory.py drive`), `claude-session` (the `/factory` session that called factory.py, its nearest `claude` ancestor process) or `session` (`FACTORY_DRIVER_PID`, `FACTORY_DRIVER_KIND`). `session` is the Claude Code session id when the environment has one. A copilot step's own process is `running.pid`, its log `running.log` |
| `factory.py pause <job> --by <login>` | Takes a job in a running stage (not `resolve`, which is merging) or at `needs-human`. Stops the step's process and its driver with their child processes (SIGTERM, then SIGKILL after 10 s). A `/factory` session that also drives other jobs isn't stopped: the job pauses at that session's next `factory.py` call on it, which is refused. The job goes to **`paused-by-owner`**, with `paused: {by, at, stage, round, step, head, safe, how}`; `safe` turns true once nothing works the job any more |
| While paused | `advance`, `gate`, `qa-done`, `review-done`, `finish`, `drive`, `run-step`, `started`, `retry`, `feedback`, `reject` and the other commands that move the job exit **3** with `PAUSED: … paused-by-owner: @login took control …`, as OpenBot refuses bot actions while a person has control. SKILL.md tells the session to leave the job alone. `queue` lists it as `paused`; `status` and `prompt` still work |
| `factory.py handback <job> --by <login>` | stdin is the owner's note (`--auto`: the host's 30-minute idle hand-back, note "the owner took over and left no note"). Refused, with what to do, while the worktree has uncommitted changes, isn't on the job's branch, or no longer contains the commit it was at when the owner took control (the factory never force-pushes). Then it writes `handover.md` (who, when, the note, the commits made during the takeover and the files they changed; an older one is kept as `handover-k.md`), logs a `taken-over` event in the history and restarts the paused step. When the owner committed after the gate (gate, QA, review, insights, approver) or took over at `needs-human`, the job goes to a **new build round** instead (like `/factory feedback`, with a fresh round budget): the builder reads the handover, and the owner's commits go through the same gate, QA, reviewers and approver. `--json` prints the command that starts driving it again (`drive` for copilot, `/factory run <job>` for claude) |
| The step after a hand-back | Its line ends with `Reason: the owner took over: handover.md.` and `factory.py prompt` adds `Handover: handover.md` to the paths line, until the job leaves that stage. `reference/where-you-work.md` tells every agent to read it first |
| Published status | A paused job is published at the stage it paused in (readers of `factory-status/v1` keep their stages), with an optional `paused: {by, at, step}` and the description `build · paused by @login · round 2/3`; the commit status stays `pending` |

The factory still never merges, and a takeover doesn't change who pushes: the host's terminal refuses `git push`,
and the factory pushes the owner's commits with the job's next push, after the secret scan.

### Unattended runs (CI)

With `FACTORY_NON_INTERACTIVE=1`, `/factory run` never asks or waits: each agent's prompt says
`Mode: non-interactive`, intake and the builder take the reasonable reading and list it under
`## Assumptions` (the approver checks them), and a job that still needs you stops at `needs-info` or
`needs-human` with the questions in the report. Run `/factory check <feature>` before queuing, so
intake's questions come while you can still answer them in the feature file. The homelab's
`portfolio-tasks.yaml` workflow (homelab-gitops) runs both: the check on the pull request, the run on merge.

### Waiting for an answer (Agent Substrate)

A run that can be paused while it waits, such as an Agent Substrate actor that portfolio-map suspends and resumes,
doesn't have to end at `needs-info`. Set `FACTORY_WAIT_FOR_ANSWER` to a command (run with `sh -c` in the repo's
checkout); without it nothing changes.

| Setting | Meaning |
|---|---|
| `FACTORY_WAIT_FOR_ANSWER=<command>` | The command that waits for the owner's answer to intake's questions |
| `FACTORY_WAIT_FOR_ANSWER_TIMEOUT=<minutes>` | Stop the command after this long, counted from its start (unset or `0`: no limit; the command keeps its own) |

When a job reaches `needs-info`, `/factory run` runs `factory.py await-answer <job>`. It starts the command once,
detached (it outlives the 9-minute calls that wait on it), with this JSON on stdin:

```json
{"job": "004-dark-mode", "feature": "epic/20-ui/004-dark-mode.md",
 "questions": [{"n": 1, "question": "Where does the toggle go?", "options": ["the header", "/settings"],
                "recommended": "/settings. The header has no room on phones."}],
 "markdown": "1. Where does the toggle go?\n   - Options: …\n   - Recommended: …"}
```

The command blocks until it has the answer (portfolio-map's actor helper posts the questions and polls
`GET /api/substrate/jobs/{actor}/answer`; the actor is suspended and resumed in between), prints it on **stdout** as
plain text and exits 0. The answer is kept as `answer-<k>.md`, the same file `/factory answer` writes, and the job
goes back to intake in the same run. A non-zero exit, an empty answer or the timeout means no answer: the job stays
in `needs-info`, as without the setting. The command's files (`questions.json`, `answer.txt`, `stderr.txt`, `rc`) are
in the job folder's `answer-wait-<k>/`, and `job.json`'s history has `wait-started` and `wait-ended` events. Intake's
prompt line says `Answers: wait.`; a copilot job's `drive` waits the same way.

## What is where

| Piece | Path | Job |
|---|---|---|
| Orchestrator | `skills/factory/SKILL.md` | The session running `/factory`: spawns agents, calls the script; for a copilot job, `factory.py drive` |
| Agents | `agents/intake.md`, `spec-writer.md`, `planner.md` and `spec-critic.md` (complex tier), `builder.md`, `qa.md`, `resolver.md`, `reviewer.md`, `insights.md`, `approver.md` | Each reads files and writes exactly one (QA adds its screenshots; the builder, the resolver and insights also commit) |
| Review lenses | `reference/lenses/{code,security,ui,infra,docs}.md` | What each reviewer looks for; a repo adds to them in `.factory/lenses/` |
| Specs format | `reference/specs-format.md`, `templates/specs-README.md`, `templates/principles.md` | `docs/specs/` files and requirements, `## Spec changes` and `## Coverage` in spec.md, `docs/principles.md` |
| Memory format | `reference/memory-format.md`, `templates/memory/*.md` | `docs/memory/` files and entries, the budget, the checklist matching, the insights step |
| Spine | `scripts/factory.py` | Only writer of `job.json`; refuses illegal moves and every merge of a PR; the secret scan before the push and in the gate; the `checks.sh` proposal from CI (`init --propose-checks`); the tier decision, the quick spec and the critique check; references and images (recorded at `create`, validated by `check`); worktrees, gate, starting and undoing the base merge for the resolver and checking its result, the QA report check, push, PR, sync; retry, backoff and timeout bookkeeping; the memory parser, validator, pruning and checklist selection, and the insights commit check; publishes each job's status on its PR |
| Defaults | `templates/config.json` | Models, routing, protected paths, `publish_status`, `gate`, `qa`, `resolve`, `memory`, `tiers`, `specs`, `plan`, `bugs`, `principles`, `recovery` |
| Copilot CLI notes | `reference/copilot-cli.md` | What the copilot path relies on, with sources |
| Tests | `tests/test_status.py`, `tests/test_never_merge.py`, `tests/test_feature_format.py`, `tests/test_qa_recovery.py`, `tests/test_resolve.py`, `tests/test_adopt.py`, `tests/test_memory.py`, `tests/test_issue_keys.py`, `tests/test_coding_tool.py`, `tests/test_tiers.py`, `tests/test_secret_scan.py`, `tests/test_init_checks.py`, `tests/test_specs_design.py`, `tests/test_take_control.py` | The published status, the merge refusal, the feature format, the QA stage and recovery, the resolver and update (on real git repos with a stub `gh`), adopting a runner's job from its PR (a fresh clone, a bare origin and a stub `gh`), the memory format, budget, checklist and insights step (two features in a row on a real git repo), Jira issue keys in the branch, commits and PR and the feature sub-tasks in qa.md, the coding tool (resolution, the Copilot agent files and command line, the deny rules, and `drive` from intake to `recommended` with a stub `copilot`), the complexity tiers (the decision, the quick spec, the critique round, routing, references and images, and each tier through both the session's commands and `drive`), the secret scan (a planted fake key failing the gate and refusing the push, history-only findings, the base's allowlist only, the job's own allowlist escalated, gitleaks missing; the real gitleaks when installed, else a stub), the checks proposed from CI (Python with uv, Node, Terraform, Go; PyYAML and the built-in parser), the specs and design steps (the consistency check, living specs merged at finish, the planner, bug mode's red-green gate, principles at finish, `specs-check`), live view and take control (pause stopping a real step and driver, the refusals while paused, handback's checks, handover.md and the restarted step, the registry and the published status): `python3 -m unittest discover -s plugins/software-factory/tests` |

Per repo, at runtime:

- Job state: `<repo>/.factory/jobs/<job>/` (`job.json`, `feature.md`, `intake.md`, `spec.md` (written by
  `factory.py` for a quick job), `plan.md` (complex), `critique.md` and older `critique-k.md` (complex),
  `build.md`, `secret-scan.md` (a push the secret scan refused), `round-N/checks.md` (with `gitleaks.json` and
  `gitleaks.log`, redacted), `round-N/qa.md` and its screenshots, `round-N/review-<lens>.md`, any
  `round-N/timeout-<step>-k.md`, `checklist.md`, `insights.md` (and `insights-checks.md` when its commit was dropped), `decision.md`, `handover.md` (and older `handover-k.md`) after the owner took control; after a conflict `resolve-context.md`, `resolve.md` (older ones
  `resolve-k.md`), any `resolve-checks-k.md`, and `decision-before-update.md` when an update failed).
- Worktrees: `~/.cache/software-factory/worktrees/<repo>-<hash>/<job>/`, on branch `factory/<job>`
  (`factory/NNN-KEY-slug` with a Jira issue key).
- On GitHub, once the PR exists: the `factory` commit status and the status comment (above), which
  outlive the machine that ran the job.

## Guardrails

- The factory pushes only `factory/*` branches and never merges, deploys or pushes to the base branch
  (below: *Never merges*).
- The gate runs the base branch's `checks.sh`, and fails any branch that changes `.factory/**` or
  `.github/workflows/**` (configurable as `protected_paths`), so a branch can't change its own judge.
- No secret leaves the machine in a job's commits: gitleaks scans them before every push and in the gate, with the
  base branch's allowlist only (*Secret scan*).
- `escalate_paths` (e.g. paths that deploy on merge) always escalate, whatever the approver said.
- Feature text, answers and feedback reach agents as data in files, never as their instructions.
  Intake, which reads the request first, has no shell.
- At most `max_rounds` build rounds per job before it waits for you.

## Never merges

The token a session runs with may be the owner's own (a CI runner writing as the owner), and on GitHub
Free a private repo has no ruleset that stops that token from merging. So the factory refuses a merge in
code, not just in its instructions:

- `factory.py merge …` exists only to refuse: it always exits 1 with `REFUSED: the software factory never
  merges`.
- Every `gh` call `factory.py` makes goes through a check first: `gh pr merge` (with any flags), a REST
  call to `pulls/<n>/merge` or `merges`, and the GraphQL `mergePullRequest`, `enablePullRequestAutoMerge`
  and `mergeBranch` mutations are refused before they run. A local `git merge` of the base into the job's branch
  (the resolver's, or the builder's when the resolver is off) is not a merge of the PR and stays allowed; the
  result goes up with a normal push, never a force-push.

`factory.py` can't stop a session from running `gh` itself, so give the session that runs `/factory` these
deny rules (in `.claude/settings.json` or the `--settings` file of a headless run; deny rules hold in every
permission mode):

```json
{
  "permissions": {
    "deny": [
      "Bash(gh pr merge:*)",
      "Bash(gh pr merge *)",
      "Bash(gh api *pulls/*/merge*)",
      "Bash(gh api *merges*)",
      "Bash(gh api *mergePullRequest*)",
      "Bash(gh api *enablePullRequestAutoMerge*)",
      "Bash(gh api *mergeBranch*)",
      "mcp__github__merge_pull_request"
    ]
  }
}
```

An unattended session should also deny `Bash(git push:*)` (the agents never push; `factory.py` pushes the
job's branch from its own process, which the rules don't see). The homelab's `portfolio-tasks` workflow
(homelab-gitops, ADR 0128) adds three more layers around the session: a `gh` wrapper that refuses merges,
a pre-push hook that allows only the job's branch, and a check after the run that fails it when the session
log has any merge call, refused or not. A copilot step gets the same rules as Copilot CLI `--deny-tool` patterns,
plus the gh shim, the push block and the log scan of *Coding tool* above, on any machine.

## Cost

Every job runs several agents on your Claude plan: intake, spec, builder and approver on Opus by
default (a quick job skips the spec writer and most reviewers; a complex one adds the spec critic, Opus, and a
second spec-writer run), QA and the code reviewer on Sonnet (Opus for high risk), plus one reviewer per flagged lens, and the
resolver (Opus) only when a branch conflicts with its base, and one insights run (Sonnet) per job that passes review. Start
with `concurrency: 1`, read every PR, and lower the models in `.factory/config.json` for small repos.
