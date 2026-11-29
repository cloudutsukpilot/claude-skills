# Memory: `docs/memory/`

Each repo keeps what its earlier jobs learned in `docs/memory/`, as Markdown on the base branch. Nothing else
holds it: no database, no service. A job's `insights` step adds to it in a commit on the job's own branch, so a
lesson reaches the base only when the owner merges that job's pull request, and anyone (a reviewer, a terminal
on the repo, a cloud session) reads it as plain files.

```
docs/memory/
  README.md        what the folder is (from the plugin's templates/memory/README.md)
  gotchas.md       traps: what went wrong, where, and how to avoid it      ids G-1, G-2, …
  co-changes.md    files that have to change together                     ids C-1, C-2, …
  patterns.md      conventions that worked here                           ids P-1, P-2, …
```

No other files. `factory.py memory-check` validates the folder; `factory.py insights-done` runs the same check
before it pushes a job's memory commit.

## A file

```markdown
# Gotchas

Traps a change in this repo ran into: where (paths or component), what happens, and how to avoid it.

### G-1 The dev server ignores --port
- date: 2026-11-29
- source: 004-dark-mode (PR #12)
- components: web
- paths: vite.config.ts, src/settings/**
- keywords: port, playwright
- used: 2
`npm run dev -- --port N` still binds 5173 because vite.config.ts pins it.
Avoid: pass the port with `PORT=N`, which the config reads.

### G-2 …
```

- One `# Title` line at the top, then any text (the preamble). No other `#` or `##` headings.
- Each entry is a `### <ID> <title>` heading. The id is the file's letter (`G`, `C`, `P`), a dash and a number,
  unique in the file and never reused for a different lesson. The title is at most 100 characters.
- Right after the heading, `- key: value` lines:

| Key | Required | Value |
|---|---|---|
| `date` | yes | `YYYY-MM-DD`, when the entry was written |
| `source` | yes | The job and pull request it came from: `004-dark-mode (PR #12)`; more than one when later jobs confirmed it. A person's entry can say `manual` |
| `components` | gotchas: this or `paths` | Component ids from `docs/project.yaml`, comma-separated. An id that isn't there is refused |
| `paths` | gotchas: this or `components`; co-changes: at least two | Files or globs (`src/settings/**`), comma-separated |
| `keywords` | no | Words a feature about this area would use, comma-separated |
| `used` | no | How many jobs' builders said the entry applied. The factory counts it; don't edit it by hand |

- Then the text: one to six lines. A gotcha's text says how to avoid it (`Avoid: …`).

## What goes in, and what doesn't

A lesson is something a **future job on a different feature** would do better for knowing: a check that trips
on a pattern, a file that must be regenerated, two files that must change together, a convention a reviewer
insisted on. Not the feature itself (its pull request and feature file say that), not what AGENTS.md already
says, not a one-off (a flaky run, a rate limit), and never a secret, a private hostname or personal data.

## Budget

Each file has a budget of `memory.budget_lines` lines (default 120, `.factory/config.json`). The insights agent
keeps a file within it by merging entries that say the same thing. When a file is still over, `insights-done`
drops entries until it fits: the least `used` first, then the oldest, and the job's own new entries last. The
dropped ids are recorded in the job's history (`memory.pruned` in `job.json`) and git history keeps their text.

## The checklist: "Before you start"

`factory.py prompt <job> intake` and `factory.py prompt <job> builder` add a **Before you start** block after the
paths line, and write it to `<job folder>/checklist.md`. It lists, at most `memory.checklist_max` (8), the entries
that match the feature (or the task file in `epic/`), by plain matching, no embeddings:

- **component**: the feature's `component:` is in the entry's `components`;
- **paths**: a path the feature or its spec names (a backticked path, `dir/file`, or `name.ext`) matches one of the
  entry's `paths` or globs, or one is a folder holding the other;
- **keywords**: one of the entry's `keywords` appears as a word in the feature or its spec.

Gotchas come first, then co-changes, then patterns; within a file, the entries that matched in more ways, then
the most used, then the newest. Memory is read from the job's worktree when it has `docs/memory/` (the base plus
the job's branch), otherwise from the base branch. `factory.py checklist <job or feature file>` prints it without
writing anything, and `/factory check` writes one for intake's preflight.

The builder answers every item in `build.md`:

```markdown
## Before you start
- G-1 applied: QA starts the dev server with PORT=5144
- C-2 not relevant: no schema change
```

`factory.py advance <job> gate` refuses a `build.md` that skips an item of `checklist.md`. At the insights step
the factory adds one to `used` on each item marked `applied` (in the job's memory commit, or in a commit of its
own, `Count the docs/memory lessons <job> used`, when insights recorded nothing new).

## The insights step

After a review round with every verdict PASS (and before the approver), the job is in stage `insights`:

1. `factory.py review-done` records the reviewed head and moves the job to `insights`.
2. The insights agent (`agents/insights.md`, `models.insights`) reads the job's history and diff, edits
   `docs/memory/` in the worktree, makes **one** commit with only `docs/memory/` in it (or none), and writes
   `insights.md` starting `INSIGHTS: UPDATED` or `INSIGHTS: NONE`.
3. `factory.py insights-done <job>` checks it: the header, one commit on top of the reviewed head (none for
   `NONE`), nothing outside `docs/memory/`, the format above, and that each new entry's `source` names this job and
   its PR. Then it counts `used`, prunes to the budget (amending the job's unpushed memory commit), runs
   `.factory/checks.sh`, pushes with a normal push, and moves the job to `approve`.

Memory never holds a job back. If the checks fail with the memory commit, `insights-done` drops it and goes on
to the approver; if the agent step keeps failing, recovery skips it after `recovery.retries`;
`factory.py insights-skip <job>` skips it by hand. `"memory": {"enabled": false}` turns the step and the
checklist off. The published status shows the step as stage `review` (description `review · insights`), so
boards reading `factory-status/v1` need no change.
