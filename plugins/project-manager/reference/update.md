# update: bring `epic/` up to date with what happened

`update` makes every **open** Phase and Task (status `todo`, `in-progress` or `blocked`) say what is true today, in
the format: what merged, what is in flight, what is blocked, what is left, and a title, summary and description that
read as `reference/writing.md` asks. Closed items (`done`, `rejected`) are left alone: their files, statuses and
comments don't change (except a `done` phase's `prs`, when a late PR of it merged). It changes only `epic/` (and
nothing when everything is already current). A repo without `epic/` gets `setup` instead: say so and stop.

`E` below means `python3 <PLUGIN>/scripts/epic.py --repo <repo root>`, written out in full on every call. A
shell variable holding the command doesn't split in zsh; for many calls define a function instead, which works in zsh
and bash: `E() { python3 <PLUGIN>/scripts/epic.py --repo <repo root> "$@"; }`.

## 1. Gather the evidence

1. `git fetch` and work from the default branch's latest commit (or the current work branch, see 4).
2. `E status --open --json`: the open phases and tasks with their file status, ready flag and Done when count.
   Only these are updated. `E evidence --open` gives, per open task, the merged and open PRs and commits that name
   it, the files it names and a suggested status; `E gaps --open` what each open item lacks against the format.
3. The last update: the newest `updated` date in `epic/` (or EPIC.md's). Merged PRs since then:
   `E prs --since <date>` lists each with the task numbers its branch, title or changed `epic/` files name.
4. Open PRs: `gh pr list --state open --json number,title,headRefName,url`, each with the task numbers it names.
5. The software factory, when the repo has `.factory/`: `python3 <factory plugin>/scripts/factory.py status` when the
   plugin is installed, else the `factory/NNN-*` branches and PRs.
6. Commits on the default branch since the last update that name no task (`git log --since <date> --oneline`):
   they may deliver a check of a task or a phase without saying so.

## 2. Decide each change

For each open task (closed ones are skipped):

| Evidence | Change |
|---|---|
| A merged PR delivers the task (its branch `factory/NNN-*` or `portfolio/*-NNN-*`, its title names the task, or its diff does what `## What` says) | `status: done`, tick the Done when checks the PR shows done, a comment (below) |
| A merged PR delivers part of it | tick those checks; `status: in-progress` |
| An open PR or a factory job works on it | `status: in-progress` when the file says `todo` (`in-review` is never written: it comes from the PR) |
| The work stopped on something outside the repo (a decision, a secret, a sudo step, another repo's PR) | `status: blocked`, the reason as a comment, and the owner's step in EPIC.md's or the PHASE.md's `## Waiting on the owner` |
| Nothing happened | no change |

Then bring the open task to the format, only where it needs it (`E gaps --open` lists what; writing.md says how):

- the title: the area label in front (`UI - tabs: …`), plain words instead of an id or slug;
- `summary` missing or a copy of the title: one sentence on the outcome;
- `## What` rewritten when the work changed it (what is built so far, what is left), `## Why` added when missing,
  `## Done when` as a `- [ ]` checklist of observable checks, template TODOs replaced;
- `component` with no area: the sub-area it really lands in (add it to `docs/project.yaml` in the same commit);
- in progress without an `assignee`: the login of the PR's author.

Don't rewrite an open item that already reads well: a title or description changes only when it is wrong, unclear
or out of the format. Say what you changed in the item's comment.

For each open phase:

- Add each merged PR that delivers one of its tasks to `prs` (`<repo>#<n>`), once.
- Rewrite `left` as one line of what is really left (the open tasks and unticked checks, in words), or `Nothing`.
- `status`: leave the file as `todo` while its tasks carry the status (the Progress table derives it), but write
  `done` when every task and check is done, and `blocked` when the phase as a whole waits on something. A phase whose
  tasks are all done shows Done on the board whatever its file says: a phase-level check that is still left gets a
  task of its own (setup.md, step 8.4).
- A `blocked` task stays `blocked` (`evidence` keeps it) while the reason in its comments holds; when the owner's
  step is done, move it on from the evidence and say what unblocked it.
- Tick its own Done when checks that are now true, with the evidence in the comment.

For the Epic: `status` from the phases (`in-progress` once any is started, `done` only when all are), `status_note`
one line on where the work stands, `## Waiting on the owner` current (remove what was done, add what is new).

Never edit an accepted ADR in `docs/adr/`: a decision the work proved wrong gets an owner step (*write an ADR
that supersedes NNNN*) in the phase's comment.

Never: set `ready: true` (only the owner queues factory work), move a task to another phase, renumber, delete a
file or a comment, or change a `rejected` status. Propose those to the user instead.

Every file you change gets `updated: <today>` (`E set` does it).

## 3. Comments

One comment per changed task or phase, appended with `E comment <file> --login <login> --source agent --ref update
--body "<text>"`, where `<login>` is the user's GitHub login (`gh api user --jq .login`). The body says what changed
and why, with the PR numbers, and what was rewritten (writing.md, *The history comment*): *Done: delivered by #57 (the sync) and #60 (accounts page). Ticked 2 of 3 checks; the
live check on a real site is left.* No HTML, no `###` headings, at most 8000 characters, no secrets, hostnames of
private services or tokens: comments are posted to Jira.

## 4. Render, check, report

1. `E render`, then `E check` (0 errors), and portfolio-map's check when its clone is there (setup.md, 5).
2. `E gaps --open`: 0 items, or each one left for the owner with the reason.
3. Report as a table: node, old status → new status, what was rewritten (title, summary, What …), evidence. Then
   how many closed items were skipped, and what is waiting on the owner.
4. Commit: when the update runs as part of other work, in that work's branch (the same PR). On its own: a branch
   `portfolio/epic-update-<YYYYMMDD>` and one PR titled `epic: status update <YYYY-MM-DD>`, with the table as its
   body. Nothing changed: say so and commit nothing.
