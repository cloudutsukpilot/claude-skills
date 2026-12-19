# Plan: software-factory, specs and design (ideas from OpenSpec and Spec Kit)

**Status (2026-12-20):** Steps 1 to 6 merged together as software-factory 0.19.0 (#68). The open questions were
settled with the proposals below, at the owner's request to implement the plan. Step 7 (tag, runners, installs) and
the live checks are left.

## Goal

The factory turns a ready task into a reviewed pull request. Two open-source spec-driven tools do parts of the
same work, and each has something the factory lacks:

- [OpenSpec](https://openspec.dev/) (Fission AI, MIT): a change folder (proposal, spec deltas, design, tasks),
  then apply, verify and archive. Archive is what we lack: the change's requirements join a
  set of specs that always describe what the system does now.
- [Spec Kit](https://github.com/github/spec-kit) (GitHub, MIT): constitution, specify, plan, tasks,
  implement, converge, with clarify, checklist and analyze as optional gates, and a bug-fix extension
  (assess, fix, test). We lack its plan step, its cross-artifact check, its constitution and its bug path.

This plan adds those to the factory without replacing any stage. Intake, the spec critic, the gate, QA with
evidence, the reviewers, the approver, the runners and `epic/` stay as they are. Neither tool is installed or
called, and no file is copied from either; the factory keeps its own formats.

## What the factory already covers

| OpenSpec / Spec Kit | Factory today |
|---|---|
| explore / clarify, `assess` | intake (ACCEPT / NEEDS-INFO / REJECT, tier, risk, questions before a build) |
| propose / specify | spec-writer, `spec.md` with testable acceptance criteria |
| checklist | spec-critic on complex jobs (`critique.md`, one answer per finding) |
| apply / implement | builder, then the gate (`checks.sh`, protected paths, secret scan, resolver) |
| verify / converge | QA: every criterion exercised, evidence per line, Playwright screenshots |
| — | reviewers by lens, approver, draft PR, runners, recovery, `docs/memory/` |

## What is missing

| # | Gap | From | Why it matters |
|---|---|---|---|
| 1 | `spec.md` is lost after the job: it lives in `.factory/jobs/<job>/`, gitignored, and a runner's job leaves none on the machine | OpenSpec archive | Nothing records what a component does today; the next spec writer reads code and guesses |
| 2 | No design step between spec and build | Spec Kit plan | On complex jobs the builder designs while building; the critic never sees the design |
| 3 | No mechanical check that the task's Done when, the requirements and the criteria agree | Spec Kit analyze | A Done when check can be dropped between intake and QA without anyone noticing |
| 4 | No bug path: a bug is built like a feature | Spec Kit bug extension | A fix should start from a failing test that shows the bug and end with it passing |
| 5 | No repo-wide principles the spec, critic and reviewers check against | Spec Kit constitution | AGENTS.md says how to work; nothing lists the non-negotiables a change must not break |
| 6 | No check that living specs still match the code | OpenSpec verify, Spec Kit CI Guard (community) | Specs drift when code changes outside the factory |

## Design

### 1. Living specs (`docs/specs/`)

- One file per component: `docs/specs/<component>.md`, the component id from `docs/project.yaml`.
- Format:
  ```markdown
  # <component>: specs

  ## Summary
  - 3 to 5 bullets

  ## Requirements
  ### R-<component>-001 <short title>
  The <thing> SHALL <behaviour>.
  - Scenario: <name>: given <state>, when <action>, then <observable result>
  - Source: <job id>, <PR>, <date>
  ```
- Requirement ids are stable and never reused. A removed requirement keeps its heading with
  `Removed: <job>, <reason>`.
- The **spec writer** reads the file for Context and adds `## Spec changes` to `spec.md`. It has one line
  per change: `ADDED R-…`, `MODIFIED R-…` or `REMOVED R-…`, each with the criteria that show it. A
  quick job's script-written spec gets the section from intake's criteria.
- The **spec critic** gets a new finding kind, `[contradiction]`: the spec changes behaviour that a living
  requirement states, without a `MODIFIED` or `REMOVED` line.
- **`factory.py finish`**, as for the task file today, merges the `## Spec changes` whose criteria QA ticked
  into `docs/specs/` in the job's branch. It's one commit, so the PR shows the behaviour change next to
  the code. Unticked changes are left out and named in the PR body.
- `/factory init` creates `docs/specs/README.md`. A repo without `docs/specs/` gets the folder from its first
  job.
- `factory-status/v1` gains optional `spec_changes: [ids]`. That is for portfolio-map's Specs tab, which is
  portfolio-map's half and not in this plan.

### 2. Plan step (`plan.md`)

- New agent `planner`, after the spec (and after the critique on complex jobs). It writes
  `<job folder>/plan.md` with Approach, Files to change, Data and contracts, Risks and rollback, and
  How it is tested (each acceptance criterion mapped to a test or a check).
- Runs on the complex tier, and on standard when `.factory/config.json` `plan.standard: true`. A quick job
  has none.
- On complex jobs the critic reads the spec and the plan together, so the one revision round covers both.
- The builder follows the plan. `build.md` gets `## Plan deviations`, which is "None." or one line per
  change with its reason. The reviewer for the code lens checks the deviations.
- `models.planner` in the config (default: the spec writer's model).

### 3. Consistency check (`spec-done`)

A script check in `factory.py`, run when the spec is accepted (before the critic or the build). It refuses the
spec when:

- a Done when check of the task, or a feature sub-task, isn't covered by at least one acceptance criterion and
  isn't listed under `## Out of scope` with a reason;
- a requirement has no criterion, or a criterion names no requirement;
- with a plan, a criterion isn't mapped under *How it is tested*;
- with living specs, a `MODIFIED` or `REMOVED` id doesn't exist, or an `ADDED` id is taken.

A refusal sends the spec back to the writer as a retry with the list. It doesn't use a round.

### 4. Bug mode

- A task or feature with `type: bug` (intake may also set it) and an optional `## Reproduce` section.
- Intake checks that the report gives enough to reproduce, or asks.
- The builder commits a failing test first (`test: reproduce <slug>`), then the fix.
- New gate rule `bug-red-green`: the reproduce test fails on the base and passes on the branch. The script
  runs it in the worktree with the base's code for the files the fix changes.
- QA's verdict line adds `BUG: verified | partial | failed`. `partial` escalates at the approver.
- The living spec gets the scenario the bug showed was missing (as a `MODIFIED` or `ADDED` line).

### 5. Principles

- `docs/principles.md` lists numbered rules (`P-1` …) the repo never breaks, e.g. "no secret in the repo",
  "a merge to main is a deploy", "packages only through Nexus". `/factory init` proposes one from AGENTS.md /
  CLAUDE.md and the repo's ADRs, for the owner to edit.
- The spec writer cites the principles that apply. The critic gets a finding kind `[principle]`, and every
  reviewer lens reads the file. The approver escalates any `P-…` finding that is still open.
- Kept short (at most 15 rules). The memory lessons stay in `docs/memory/`.

### 6. Spec drift check

- `factory.py specs check [--base <ref>]`: every requirement has at least one scenario. Its scenarios name a
  test or a check that exists (a test id or a command in the scenario). No `R-…` id is duplicated.
- With `--base`, a PR that changes files of a component with living specs and doesn't touch its spec file
  gets a warning (not a failure) in the readiness check of `portfolio-tasks.yaml`.
- Optional in `checks.sh` (`init --propose-checks` adds it, commented).

## Open questions (settled 2026-12-20 with the proposals)

| # | Question | Decision |
|---|---|---|
| Q1 | Spec file per component, or per capability as OpenSpec does? | Per component: the task files already carry `component:` |
| Q2 | Plan step on standard jobs by default? | No; complex only, opt in per repo |
| Q3 | Bug mode's red-green rule: block the gate or only warn? | Block, with `gate.bug_red_green: false` to turn it off for repos without tests |
| Q4 | Principles file in `docs/` or `.factory/`? | `docs/`: people read it too |
| Q5 | Backfill specs for existing components? | No; they grow from jobs. A later `/factory specs init <component>` can draft one from the code for review |

## Progress

| Step | Status | PRs | Left |
|---|---|---|---|
| 1. Living specs: `docs/specs/` format (`reference/specs-format.md`), spec writer `## Spec changes`, critic `[contradiction]`, `finish` merges ticked changes, `/factory init` README, `spec_changes` in `factory-status/v1`, tests (0.19.0) | Merged (2026-12-20) | #68 (all six steps, 0.19.0) | Done when: a job on a pilot repo ends with a PR that adds `docs/specs/<component>.md` with the job's requirements; a second job in the same component cites them in Context and lands a `MODIFIED` line |
| 2. Consistency check `spec-done`: Done when / sub-tasks → criteria, requirement ↔ criterion, spec-change ids; refusal as a retry; tests (planned as 0.20.0, shipped in 0.19.0) | Merged (2026-12-20) | #68 (all six steps, 0.19.0) | Done when: a seeded spec that drops a Done when check is refused and fixed before the build |
| 3. Plan step: agent `planner`, `plan.md`, critic reads both, `## Plan deviations` in `build.md`, `models.planner`, `plan.standard`, both the session and the copilot `drive` loop (planned as 0.21.0, shipped in 0.19.0) | Merged (2026-12-20) | #68 (all six steps, 0.19.0) | Done when: one live complex job with a `plan.md` the critic commented on, and the builder's deviations reviewed |
| 4. Bug mode: `type: bug`, `## Reproduce`, red-green gate rule, QA `BUG:` line, approver on `partial` (planned as 0.22.0, shipped in 0.19.0) | Merged (2026-12-20) | #68 (all six steps, 0.19.0) | Done when: a real bug task on a pilot repo built into a PR whose first commit is a failing test the gate saw fail on the base |
| 5. Principles: `docs/principles.md`, `/factory init` proposal, `[principle]` findings, reviewers and approver read it (planned as 0.23.0, shipped in 0.19.0) | Merged (2026-12-20) | #68 (all six steps, 0.19.0) | Done when: a seeded change that breaks a principle is caught before the approver |
| 6. Spec drift check: `factory.py specs-check`, readiness-check warning, `init --propose-checks` (planned as 0.24.0, shipped in 0.19.0) | Merged (2026-12-20) | #68 (all six steps, 0.19.0) | The readiness-check warning in homelab-gitops `portfolio-tasks.yaml` (`specs-check --base`) is not wired yet; then portfolio-map's half: a Specs tab per repo and project reading `docs/specs/` |
| 7. Docs and release: README, `reference/feature-format.md`, `reference/repo-setup.md`, CHANGELOG; tags; homelab-gitops `profiles.yaml` `marketplace.ref`; `claude plugin update` on the PC and the Spark | Docs merged (2026-12-20) | #68 | Tag `software-factory-v0.19.0`; homelab-gitops `profiles.yaml` `marketplace.ref`; `claude plugin update software-factory@cloudutsuk` on the PC and the Spark; `/factory init` (`init --specs`, principles) in each repo that wants it |

Waiting on you: the tag and the runners' plugin ref (step 7), then the live checks in each step's Left column.
