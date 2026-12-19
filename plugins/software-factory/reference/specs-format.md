# Specs format

The living specs (`docs/specs/`), the spec.md sections the factory checks (`## Requirements`, `## Acceptance
criteria`, `## Coverage`, `## Spec changes`), plan.md, a bug job's files, and `docs/principles.md`. `factory.py`
enforces every rule below; the ideas come from OpenSpec (living specs and spec deltas) and Spec Kit (a plan step,
cross-artifact analysis, a constitution and a bug-fix path), in the factory's own formats.

## docs/specs/<component>.md

One file per component, named by its id in `docs/project.yaml` (`ui.md` for `- id: ui`).

```markdown
# ui: specs

## Summary
- 3 to 5 bullets

## Requirements

### R-ui-001 Dark theme
The app SHALL show the dark theme when the user picks it.
- Scenario: given a signed-in user, when they pick Dark, then every page renders dark
- Check: `npm test -- theme`
- Source: job 014-dark-mode, PR #31, 2026-12-20
- Modified: job 022-theme-default, PR #40, 2026-12-28

### R-ui-002 Font size
- Source: job 015-font, PR #33, 2026-12-21
- Removed: job 030-type-scale, PR #52, 2027-01-05: replaced by R-ui-007
```

- **Id**: `R-<component>-NNN`, three digits or more, unique across `docs/specs/`, never reused. Its component is the
  file's.
- **A live requirement** has a statement with `SHALL`, at least one `- Scenario:` line (given, when, then) and at
  least one `- Check:` line: the test or command that shows it. A check that names a file (`tests/test_theme.py`,
  `src/theme.test.ts::dark`) must name one that exists; a command (`npm test -- theme`) is taken as it is.
- **A removed requirement** keeps its heading and its Source and Modified lines, and gets
  `- Removed: <job>, PR #<n>, <date>: <reason>` instead of its body.
- `Source`, `Modified` and `Removed` lines are written by `factory.py finish`; people editing by hand add their own.

`factory.py specs-check` validates every file; `--base <ref>` also warns when the branch changes a component's files
(its `paths:` or `path:` in `docs/project.yaml`) but not its spec file.

## spec.md

### Requirements and acceptance criteria

`## Requirements` is a numbered list. Each numbered item of `## Acceptance criteria` starts with the requirements it
shows, in brackets:

```markdown
## Acceptance criteria
1. [R1] `npm test -- theme` passes, with the new dark-theme test
2. [R1, R2] The settings page shows a Theme picker: Playwright on /settings
```

### Coverage

```markdown
## Coverage
- D1: criteria 1, 2
- D2: out of scope: intake left the README to a later job
- R3: no criterion: factory.py closes the task file
```

- One `D<n>` line per Done when check of the feature or task (per item of its `subtasks:` when it has them), in
  order: the criteria that cover it, or `out of scope: <why>`.
- One `R<n>` line per requirement that no criterion cites: `no criterion: <why>`.

### Spec changes

What the job changes in `docs/specs/`, or `None.`:

```markdown
## Spec changes

### ADDED R-ui-003 Theme picker
The settings page SHALL offer Light and Dark.
- Scenario: given the settings page, when it loads, then a Theme picker shows Light and Dark
- Check: `npx playwright test settings`
- Criteria: 2

### MODIFIED R-ui-001
The app SHALL show the dark theme when the user picks it, and remember it across sign-ins.
- Scenario: given a user who picked Dark, when they sign in again, then pages render dark
- Check: `npm test -- theme`
- Criteria: 1

### REMOVED R-ui-002
- Reason: the type scale replaces it
```

- `ADDED` takes the next free number in the component's file (001 for a new file) and needs a title; `MODIFIED` and
  `REMOVED` name a live requirement. A MODIFIED block without a title keeps the old one.
- `ADDED` and `MODIFIED` have the statement, Scenario and Check lines of a live requirement, plus `- Criteria:`: the
  acceptance criteria that show it. `finish` merges a change only when the last QA round ticked all of them; the
  rest are named in the PR comment as left out. `REMOVED` needs `- Reason:`.

### The consistency check (`spec-done`)

`factory.py advance <job> build` (from `spec`) and `factory.py spec-check <job>` refuse a spec.md when:

- it has no numbered `## Requirements` or `## Acceptance criteria`;
- a criterion cites no requirement, or one the list doesn't have;
- a requirement is cited by no criterion and has no `R<n>: no criterion:` line;
- a Done when check has no `D<n>` line, or a `D<n>` line names a criterion that doesn't exist;
- with `specs.enabled`, `## Spec changes` is missing, a block is malformed, or its ids don't fit `docs/specs/`.

`specs.consistency: false` turns the check off. A quick job's spec, written by `factory.py`, isn't checked.

## plan.md (planner)

Five sections, each non-empty: `## Approach`, `## Files to change`, `## Data and contracts`, `## Risks and
rollback`, `## How it is tested`. The last names every acceptance criterion by number (`- Criterion 2: …`). After a
critique the planner adds `## Critique` with a line per finding it acted on. When a job has a plan.md, build.md has
`## Plan deviations`: `None.`, or a line per departure from the plan.

## Bug jobs

- The feature or task says `type: bug` (or intake writes `TYPE: bug`). An optional `## Reproduce` section gives the
  steps, what happens and what should happen.
- build.md has:

  ```markdown
  ## Reproduce test
  - Command: `pytest tests/test_login.py::test_empty_password`
  - Commit: 3f2a9c1
  ```

  The commit is on the job's branch and adds the test before the fix. The gate checks it out and runs the command
  (it must fail), then runs it on the head (it must pass).
- qa.md's second line is `BUG: verified`, `BUG: partial` or `BUG: failed`; `finish` escalates anything but
  `verified`.

## docs/principles.md

```markdown
# Principles

- P-1 No secret, token or personal address in the repo: secrets live in OpenBao.
- P-2 A merge to main is a deploy.
```

- Rules are `- P-<n> <rule>` lines, numbered from 1 in order, at most `principles.max_rules` (15).
- A file with no such line counts as none: nothing is checked.
- With rules, decision.md has `## Principles`: `None broken.`, or `- P-2 broken: <how>` lines, and any broken line
  makes `finish` escalate. `factory.py principles-check` validates the file.
