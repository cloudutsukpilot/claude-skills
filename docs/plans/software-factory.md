# Plan: software-factory plugin

**Status (2026-11-30):** Phases 1, 2, 5 to 10 done; phase 11 (coding tool, 0.11.0) merged and tagged; phase 12 (complexity tiers and references, 0.12.0) merged and tagged; phase 13 (adopting a runner's job for *Update branch*, 0.13.0) merged; phase 14 (secret scan and checks from CI, 0.14.0) merged and tagged; phase 15 (tasks in `epic/`, 0.15.0) merged and tagged; phase 16 (the owner's approval from the board, 0.16.0) merged and tagged. Phase 3 (more repos) is next, when you queue features there.

## Goal

A `/factory` command I can run in any repo, from my user-level Claude Code install, that takes the
feature requests written in that repo's `docs/features/` folder and turns each into a reviewed pull
request: intake → spec → build → gate (the repo's own checks) → reviewers → approver. It never merges:
every pull request waits for me, because on most Cloudutsuk Platform repos a merge to `main` is a
deploy (Argo CD, Terragrunt apply on merge, Pages).

It is standalone. It doesn't use platform-wardens, Temporal, the wardens console or LiteLLM; it runs
in the Claude Code session that starts it, on my plan.

## Origin

The design follows the "software factory" from
[zazencodes-season-3](https://github.com/zazencodes/zazencodes-season-3/tree/main/src/software-factory-claude-code-v2)
(reviewed 2026-11-19): file-per-agent hand-offs, a scripted state machine as the only writer of job
state, a scripted gate before any reviewer, reviewers routed by risk, protected paths. That repository
is GPLv3, and this marketplace is MIT, so **no file is copied from it**; everything here is written
from scratch.

What differs from it:

| zazencodes v2 | software-factory |
|---|---|
| GitHub issues labelled `factory` are the queue | Feature files in `docs/features/` with `status: ready` (format in `plugins/software-factory/reference/feature-format.md`) |
| Approver merges what it is sure of | Approver recommends or escalates; I merge every PR |
| Installed by copying files into each repo | One plugin, installed at user scope; a repo only adds `.factory/` (checks, optional config and review lenses) |
| Reviewers: code, security, UX, UI | code, security, ui, infra (Kubernetes, IaC, CI), docs; a repo can add its own checklist per reviewer |
| Intake on Fable | Intake on Opus (configurable) |
| Cost read from transcripts | Not in v1 (transcript format isn't a documented interface) |

## Decisions (2026-11-19, with the owner)

- Lives in `cloudutsukpilot/claude-skills` as the `software-factory` plugin, installed at user scope so
  `/factory` works in any project.
- The queue is a folder of feature files in each repo's `docs/`, one standard format for every repo.
- The factory never merges (the safe default; the owner didn't choose otherwise).
- Job state is runtime data in `.factory/jobs/` (gitignored by `.factory/.gitignore`); worktrees live
  outside the repo in `~/.cache/software-factory/worktrees/`.

## Progress

| Phase | Status | PRs | What is left |
|---|---|---|---|
| 1. Plugin: skill, agents, `factory.py`, feature format, README | Done (2026-11-19) | #6 | Merged, tagged `software-factory-v0.1.0`, installed with `claude plugin install software-factory@cloudutsuk` (scope user). Tested: `claude plugin validate`; a scripted run of every stage of `factory.py` (refusals, routing, protected-path gate failure, feedback round, sync); one real headless `/factory run` on a scratch repo with a stub `gh` (intake → spec → build → gate → review → approver → recommended, correct code and test) |
| 2. Onboard the first repo (`.factory/` + `docs/features/`) and run one real feature | Done (2026-11-19): pilot job-hunter-agent | job-hunter-agent#60 (setup), #61 (feature 001), #62 (the factory's PR) | First job (stepper status change) ran 2026-11-19: intake ACCEPT (rescoped, medium, ui + docs), gate and all three reviews PASS in round 1, approver RECOMMEND; +395/−34 with ADR 0029 and tests (364 passed). Two orchestrator misreads on the way, fixed in 0.1.1 (#8). #62 merged 2026-11-19 and the job synced (worktree and branch removed). Live 2026-11-19 on job-hunter v0.2.134, after job-hunter-agent#63 fixed a soupsieve CVE that blocked the image build (not from the factory) |
| 3. Onboard the other platform repos (GitOps, services, portal, IaC) with their checks and lenses | Planned | — | After the pilot |
| 4. Extras: dashboard page, cost per job, features that span repos | Planned | — | Only if the pilot shows a need |
| 5. Job status on the PR (`factory` commit status + `factory-status/v1` comment), for portfolio-map's board (its plan `auto-claude-features.md`, phase 1) | Done (2026-11-29) | #32 (software-factory 0.4.0, tag `software-factory-v0.4.0`) | — (homelab runners pinned to it in homelab-gitops #530) |
| 6. Plan fields in the feature format: `phase:`, `subtasks:`, reserved `agent:` and `## Work log` (portfolio-map's plan `auto-claude-features.md`, phase 14) | Done (2026-11-29) | #33 (software-factory 0.6.0, pairs with portfolio-map feature 016) | — |
| 7. QA loop and recovery: a `qa` stage after the gate (agent `qa`, `round-N/qa.md`, failures back to the builder), retry with backoff for failed agent steps, a builder timeout (portfolio-map's plan `auto-claude-features.md`, phase 4) | Merged (2026-11-29) | #35 (software-factory 0.7.0, tag `software-factory-v0.7.0`) | Move the plugin ref the homelab runners load (homelab-gitops `profiles.yaml`) to it; then a seeded failing criterion on a pilot feature, caught by QA and fixed before review (the phase's done-when) |
| 8. Conflict resolver: a `resolve` stage when the gate finds a conflict with the base (the base merged into the branch, agent `resolver`, `resolve.md`, `resolve-done` checks markers, the merge commit and the checks, then a normal push and the gate again; `needs-human` with the merge undone when it isn't confident), and `/factory update` for a PR waiting for the owner (portfolio-map's plan `auto-claude-features.md`, phase 5, the factory half; homelab-gitops ADR 0128 decision 3) | Merged (2026-11-29) | #36 (software-factory 0.8.0, tag `software-factory-v0.8.0`) | Move the homelab runners' plugin ref to it; portfolio-map's *Update branch* button calling `factory.py update` and its board showing `resolve` (as `gate` until it knows it); then a real conflicting factory PR made mergeable with no owner edits and left unmerged (the phase's done-when) |
| 9. Memory and prediction: `docs/memory/` (gotchas, co-changes, patterns; dated entries with job and PR, component and path tags, a line budget with pruning), an `insights` stage after a passing review round (agent `insights`, one `docs/memory/` commit on the job's branch, `insights-done` checks format, budget and sources, published as `review`), and a "Before you start" checklist from matching entries in the intake and builder prompts that build.md must answer (portfolio-map's plan `auto-claude-features.md`, phase 6, the factory half; decision Q1) | Merged (2026-11-29) | #37 (software-factory 0.9.0, tag `software-factory-v0.9.0`) | Move the homelab runners' plugin ref to it; `/factory init` (or a first job) writes `docs/memory/` in the onboarded repos; portfolio-map's Context tab showing `docs/memory/` (phase 6's other half); then a second real feature in the same component getting the first one's lesson in its prompt (the phase's done-when) |
| 10. Jira issue keys and feature sub-tasks: the key in the branch (`factory/NNN-KEY-slug`), commit subjects (`KEY: `) and PR title, from `create --issue-key` or `FACTORY_ISSUE_KEY`; the feature's sub-tasks reported in `qa.md` (`## Feature sub-tasks`) and published as `subtasks_done`, with `issue_key`, in `factory-status/v1` (portfolio-map's plan `auto-claude-features.md`, phase 16) | Merged (2026-11-29) | #38 (software-factory 0.10.0) | Tag `software-factory-v0.10.0` (not pushed yet); move the homelab runners' plugin ref to it (homelab-gitops `profiles.yaml`); then one pilot feature from To Do to Done in Jira with its branch, commits and PR in the Development panel (the phase's done-when, with portfolio-map and homelab-gitops) |
| 11. Coding tool per feature: `agent:` live (feature → phase in `docs/project.yaml` `phases:` → project `agent:` → `claude`), `factory.py agent-for`, and for `copilot` jobs `factory.py drive` / `run-step` running each agent as a GitHub Copilot CLI custom agent with the deny rules, a gh shim, blocked pushes and a merge scan of its log (portfolio-map's plan `auto-claude-features.md`, phase 18, the factory half) | Merged (2026-11-29) | #39 (software-factory 0.11.0, tag `software-factory-v0.11.0`) | Move the homelab runners' plugin ref to it (homelab-gitops `profiles.yaml`, which pins Copilot CLI in the same PR series); the owner's Copilot token (`store-owner-token.sh --copilot`); then one pilot feature set to copilot built while its project stays on Claude Code, both PRs showing the owner (the phase's done-when, with portfolio-map's selector and the terminal) |
| 12. Complexity tiers and references: `complexity:` hint, intake's `TIER:` (quick / standard / complex), a quick job without the spec writer (spec.md from intake's criteria or Done when, code lens only, QA still runs), a complex job with the new `spec-critic` agent and one bounded revision round (`critique.md`, `critique-done`, `## Critique` answers), optional `tier` in `factory-status/v1`; `references:` and images in `docs/features/assets/NNN-*` passed to intake, spec writer, critic and builder and validated by `/factory check`; both the session and the copilot `drive` loop (portfolio-map's plan `auto-claude-features.md`, phase 3, the factory half) | Done (2026-11-29) | #40 (software-factory 0.12.0, tag `software-factory-v0.12.0`) | Runners pinned to it (homelab-gitops `profiles.yaml`); portfolio-map's half (the *Add feature…* wizard); then one live quick feature built without the full spec and one complex feature with a critic report |
| 13. Adopt a runner's job from its PR: `factory.py update <job> [--pr N]` (and `adopt`) rebuilds a minimal job from the open factory PR and its `factory-status/v1` comment when `.factory/jobs/<job>/` is missing, then merges the base in and runs the resolver as before; Copilot CLI deny rules on first subcommands only (portfolio-map's plan `auto-claude-features.md`, phase 5, the cluster *Update branch*) | Merged (2026-11-29) | #41 (software-factory 0.13.0) | Tag `software-factory-v0.13.0` (not on the remote yet); the runners' `marketplace.ref` is on it (homelab-gitops #542); then one live conflicting factory PR made mergeable from portfolio-map's *Update branch* |
| 14. Secret scan and checks from CI: gitleaks before every push and in the gate (base branch's allowlist only, redacted reports, a job's own allowlist change escalated, `gate.secret_scan` / `gate.gitleaks_bin`), `init --propose-checks` (checks.sh from the workflows' pull-request steps, unsure ones commented, secrets/services/deploys left out), `FACTORY_COPILOT_ALLOW_TOOLS` for a command allowlist on copilot steps (portfolio-map's plan `auto-claude-features.md`, phase 12) | Merged (2026-11-29) | #42 (software-factory 0.14.0, tag `software-factory-v0.14.0`; the runners pinned to it in homelab-gitops `profiles.yaml`) | Then one runner job with a planted fake secret failing the gate |
| 15. Tasks in `epic/` (portfolio-map's plan `epic-layout`, phase 4; homelab-gitops ADR 0129): task files `epic/<phase>/NNN-slug.md` queued with `status: todo` + `ready: true`, the phase from the folder and its `PHASE.md` `agent:`, priority names, `## Done when` checklists, images in the phase's `assets/`, `check` / `init-check` / `/factory init` / `/factory new` on the layout; `finish` closes the task in the job's branch (status, ticked checks, a `factory` entry under `## Comments`, the phase's Progress row); `docs/features/` still read | Merged (2026-11-29) | #46 (software-factory 0.15.0, tag `software-factory-v0.15.0`) | Move homelab-gitops `marketplace.ref` to it and `claude plugin update software-factory@cloudutsuk` on the PC and the Spark (the terminals' `PT_FACTORY_PY`); then a labelled PR that sets `ready: true` on a task in `epic/` gets its readiness check and, merged, a factory PR that appends the comment (the epic-layout plan's phase 4 Done when) |
| 16. The owner's approval from portfolio-map's board (homelab-gitops ADR 0132): `create` / `check --approved-by <login> [--approved-at <time>]` take a `status: todo` task without `ready: true` (and a draft feature), `approval` in `job.json`, the line *Marked ready on the board by @login at time* in the PR body and the task's `factory` comment, `/factory run <feature> --approved-by <login>`; `queue` unchanged | Merged (2026-11-30) | #50 (software-factory 0.16.0, merge commit `e4e2af6`, tag `software-factory-v0.16.0`; installed on the Spark with `claude plugin update software-factory@cloudutsuk`) | homelab-gitops #566 (`marketplace.ref` to it and the `portfolio-tasks.yaml` task `build`); `claude plugin update software-factory@cloudutsuk` on the homelab PC; portfolio-map's board half (record, drag and drop, auto start); then one task dragged to *Ready* on the board built into a factory PR that names the approval |

### Waiting on the owner

- For copilot jobs (phase 11) on your machines: GitHub Copilot CLI installed (the VS Code `copilot` shim on the Spark is not the CLI), `copilot login` once, and `"includeCoAuthoredBy": false` in `~/.copilot/settings.json`; `factory.py copilot-check` says what is missing. On the runners: the Copilot token, homelab-gitops portfolio-tasks README.
- Otherwise nothing. Queue a feature (`status: ready` in `docs/features/`) and run `/factory run` in any onboarded repo; ask for `/factory init` to onboard another.
