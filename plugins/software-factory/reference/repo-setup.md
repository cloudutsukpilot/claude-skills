# Setting up a repo for the factory

A repo needs three things, all committed on its base branch:

```
.factory/
  .gitignore        jobs/            (job state is runtime data, never committed)
  checks.sh         the repo's checks: exit 0 only when a branch is fit to review
  config.json       optional: overrides of the plugin's defaults (below)
  lenses/           optional: extra checklist per reviewer, e.g. lenses/infra.md
docs/features/      the queue (format in feature-format.md), or on portfolio/v2:
epic/               the plan and the tasks (EPIC.md, NN-slug/PHASE.md, task files; feature-format.md, Tasks in epic/)
docs/plans/         the repo's plans, one file each; README.md from templates/plans-README.md (not on epic/ repos)
docs/memory/        the repo's memory (gotchas, co-changes, patterns), from templates/memory/; filled by each
                    job's insights step (format in memory-format.md)
AGENTS.md           (or CLAUDE.md) how to set up a fresh checkout, run the app, run the tests
```

`/factory init` writes `.factory/`, `docs/features/README.md` and `docs/plans/README.md` from the templates (a repo
with `epic/EPIC.md` gets neither: its plan and tasks are in `epic/`), fills
`checks.sh` from what the CI workflows run on pull requests (`factory.py init --propose-checks`, below), with
AGENTS.md, the Makefile, `package.json` and `pyproject.toml` for the rest, asks you to confirm it, runs it on the
base branch, and opens a PR.

### checks.sh proposed from CI

`factory.py init --propose-checks` reads `.github/workflows/*.yml` / `*.yaml` (PyYAML when the machine has it, else a
built-in parser for the YAML workflows use) and writes `.factory/checks.sh`, or `.factory/checks.proposed.sh` when
the repo already has its own `checks.sh`. `--print` prints it instead.

- **Taken**: the `run:` steps of jobs in workflows that run on `pull_request` (or `pull_request_target`,
  `merge_group`): installs (`npm ci`, `uv sync`, `go mod download`, `terraform init -backend=false` …) and lint, test,
  build, type-check and validate commands, with the step's or job's `working-directory` as a `( cd dir … )` block.
  Each block starts with `# From <workflow> › job <id> › step <n> (<name>)`. Identical blocks appear once.
- **Commented out, with the reason** (`# Unsure: …`): a step that uses a workflow expression (`${{ matrix.* }}`),
  a job with `services:`, `terraform init` without `-backend=false`, a command it doesn't recognise, the command a
  known lint action runs (`golangci-lint run`), and every step of a workflow that runs on push but not on pull
  requests. Hints from the repo's own tooling that CI doesn't run (`package.json` scripts, `pyproject.toml`'s ruff,
  mypy and pytest, Makefile and Taskfile targets lint/check/test/build, `go.mod`, `*.tf`) are listed commented out
  too; when CI runs nothing the gate can, they become the active lines.
- **Left out** (listed at the end of the file): steps that need secrets (`secrets.` in the script, its `env` or
  `with`), install system packages (`sudo`, `apt-get`), deploy, publish or write elsewhere (`docker push`,
  `terraform apply`, `kubectl apply`, `wrangler`, `gh release`, `git push`, cloud CLIs …), or only reach the network
  (`curl`, `wget`, writes to `$GITHUB_OUTPUT`); jobs with an `environment:`, a deploy/release/publish name, a reusable
  workflow, or an `if:` that runs them only on push; `uses:` steps (the gate's machine has its own tools).

With no active line the file still ends in `exit 1`, so the gate can't pass until you add the checks. `/factory init`
goes through the commented-out blocks with you before committing.

`docs/plans/` is the same in every repo: one Markdown file per plan, each with a Progress table. A repo that
already keeps its plan elsewhere (often a single `docs/plan.md`) keeps it there; the folder's README links it,
and new plans go in the folder.

## checks.sh

The gate runs it with the job's worktree as the working directory, after every build round and before
any reviewer starts. The gate always runs the **base branch's** copy (from the main checkout), so a
branch can't change the checks it is judged by.

- Fast, deterministic, non-interactive: no watch modes, no prompts, nothing that rewrites files.
- Check what CI checks, for the parts of the repo that can be checked locally.
- It may use `FACTORY_CHANGED` (a file listing the paths the branch changed, one per line) to check only
  what changed, for example only the Terragrunt stacks a branch touches.
- Exit 0 only when every check passes.
- It also runs after the resolver merged the base into a branch, so it should catch what a bad merge breaks
  (the tests, a build), not only lint.

## config.json

Every key is optional; the plugin's `templates/config.json` holds the defaults.

| Key | Default | Meaning |
|---|---|---|
| `base_branch` | `main` | Branch jobs start from and PRs target. |
| `concurrency` | `2` | Jobs `/factory run` works on at once. |
| `max_rounds` | `3` | Build rounds (gate + QA + review) before the job goes to you. A failed gate, failed QA or review changes each use one. |
| `models` | intake, spec-writer, spec-critic, builder, resolver, approver: `opus`; qa, insights: `sonnet` | Model per fixed role (`models.spec-critic` is the spec critic of complex jobs). |
| `routing` | low: code `sonnet`; medium: code `sonnet`; high: code `opus` | Code reviewer's model by intake's risk rating. |
| `surface_reviewers` | ui: `sonnet`, security: `opus`, infra: `opus`, docs: `sonnet` | Reviewer that joins when intake flags that surface. |
| `always_reviewers` | `[]` | Surfaces reviewed on every job, e.g. `["docs"]` in a repo whose rules ask for doc updates with every change. |
| `protected_paths` | `.factory/**`, `.github/workflows/**` | A branch that changes these fails the gate. |
| `escalate_paths` | `[]` | Globs where any change makes the approver escalate, e.g. `apps/**` where a merge deploys. |
| `gate.secret_scan` | `true` | Scan the job's commits with gitleaks before each push and in the gate (plugin README, "Secret scan"). `false` turns it off; without it, a missing gitleaks fails the push and the gate. |
| `gate.gitleaks_bin` | `gitleaks` | The gitleaks binary: a name on `PATH` or a path. |
| `publish_status` | `true` | Publish each job's status on its PR: the `factory` commit status and one status comment with `factory-status/v1` JSON (plugin README, "Job status on the pull request"). Best effort; `false` turns it off. |
| `qa.enabled` | `true` | Run the QA step after a passing gate: each acceptance criterion exercised, `round-N/qa.md`. `false` goes from the gate straight to the reviewers. |
| `qa.ui` | `auto` | How QA checks criteria on a page: `playwright` (drive it, save screenshots), `none` (read the rendered HTML), or `auto` (Playwright when the repo has it in `package.json` or its Python dependencies). |
| `qa.commands` | `[]` | Commands QA uses to run the app or CLI, e.g. `["npm run dev -- --port $PORT"]`, when AGENTS.md doesn't say. QA starts them on its own port and stops them. |
| `resolve.enabled` | `true` | When the gate finds the branch conflicts with its base, merge the base in and hand the conflicts to the resolver agent (plugin README, "Conflicts: the resolver"); `/factory update` uses it too. `false` sends a conflict to the builder as a gate failure. |
| `resolve.retries` | `2` | More tries the resolver gets when the checks fail on its resolution, before the merge is undone and the job goes to `needs-human`. |
| `memory.enabled` | `true` | After the reviews pass, the insights step records the job's lessons in `docs/memory/` (one commit on its branch), and intake and the builder get a "Before you start" checklist from it (memory-format.md). `false` turns both off. |
| `memory.budget_lines` | `120` | Lines each memory file may have; over it, the least used and oldest entries are dropped. |
| `memory.checklist_max` | `8` | Most entries a "Before you start" checklist lists. |
| `tiers.enabled` | `true` | Complexity tiers (plugin README, "Complexity tiers"). `false` runs every job as `standard`, whatever the hint and intake say. |
| `tiers.default` | `standard` | The tier of a job whose feature has no `complexity:` hint and whose intake.md has no `TIER:` line. |
| `tiers.quick.reviewers` | `["code"]` | The lenses a quick job may get: code always, and of the surfaces intake flagged only these. `always_reviewers` still apply. |
| `tiers.complex.critic_rounds` | `1` | Passes of the spec critic on a complex job; each `REVISE` gets one revision of the spec, and the spec after the last revision goes to the build. `0` skips the critic. |
| `tiers.complex.reviewers` | `[]` | Lenses every complex job gets on top of the routed ones, e.g. `["security"]`. |
| `specs.enabled` | `true` | Living specs in `specs.dir`: the spec writer lists `## Spec changes`, and `finish` merges the verified ones ([specs-format.md](specs-format.md)). |
| `specs.dir` | `docs/specs` | Where the living specs are, one `<component>.md` each. |
| `specs.consistency` | `true` | The consistency check when the spec is accepted (`spec-done`). |
| `plan.complex` | `true` | A planner step (`plan.md`) on complex jobs, before the spec critic. |
| `plan.standard` | `false` | A planner step on standard jobs too. |
| `bugs.red_green` | `true` | For a `type: bug` job, the gate runs the reproduce test at its commit (must fail) and at the head (must pass). Turn it off in a repo with no tests. |
| `bugs.timeout_minutes` | `15` | Each run of the reproduce test. |
| `principles.file` | `docs/principles.md` | The repo's numbered rules (`- P-1 …`); none checked until the file has one. |
| `principles.max_rules` | `15` | `principles-check` refuses more. |
| `models.planner` | `opus` | The planner's model. |
| `copilot.models` | `{}` | For jobs whose coding tool is GitHub Copilot CLI: the job's model names (`opus`, `sonnet`) mapped to Copilot model ids, passed as `--model`. Empty keeps Copilot's default model. |
| `copilot.step_timeout_minutes` | `60` | A copilot step without a recovery timeout (intake, spec, reviewers, insights, approver) is stopped after this and retried. |
| `recovery.retries` | `3` | Retries of a failed agent step (rate limit, API or connection error, no output file) before the job goes to `needs-human`. |
| `recovery.backoff_minutes` | `[1, 5, 15]` | Wait before retry 1, 2, 3, …; the last value repeats. |
| `recovery.build_timeout_minutes` | `60` | A builder still running after this is stopped and started once more with its last state; a second timeout goes to `needs-human`. |
| `recovery.qa_timeout_minutes` | `30` | The same for the QA step. |
| `recovery.resolve_timeout_minutes` | `30` | The same for the resolver. |

## lenses/<reviewer>.md

Plain Markdown checklists the matching reviewer reads after its own. Use them for what is specific to
the repo: an admission policy every manifest must pass, the docs a change must update, the paths that
deploy on merge. The reviewer names are `code`, `security`, `ui`, `infra` and `docs`.

## .gitleaks.toml and .gitleaksignore

The secret scan uses the **base branch's** copies of these files (gitleaks' default rules when there is no
`.gitleaks.toml`), never a job branch's, and ignores inline `gitleaks:allow` comments. Keep the allowlist on the base,
changed by you: a job that changes either file, or adds a `gitleaks:allow` comment, is always escalated to you. A
known false positive goes in `.gitleaksignore` as its fingerprint (`<commit>:<file>:<rule>:<line>`, printed in the
redacted `gitleaks.json` of the round), or as an `[allowlist]` in `.gitleaks.toml`.
