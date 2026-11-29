# writing: titles, descriptions, status and history that tell the truth

A file in `epic/` is read by people who never saw the old plan: on the portfolio map's board, in Jira, in a PR. Each
one says, in plain words, what it delivers, where in the repo it lands, and where it stands today, checked against
the repo, not copied from an older file. `setup` writes every item this way; `update` brings every **open** item to
it; `place` writes new tasks this way.

## Titles

| Item | Title | Good | Not |
|---|---|---|---|
| Epic | The product's name and what it is, in a few words | `Portfolio Map: one board for every repo's plan` | `portfolio-map` |
| Phase | The feature or big task, as a user would name it | `Jira sync and Jira accounts`, `Board view of the plan` | `Phase 3`, `plan/11`, `UI work`, `Misc` |
| Task | `<area label>: <what it delivers>`, the area label from the task's component | `UI - sidebar: Failed syncs with a Retry button`, `Backend - APIs: GET /api/jira/failures`, `CI/CD - secrets: Jira token from OpenBao` | `jira-retry`, `Fix stuff`, `Step 3b` |

- The **area label** is the component's name in `docs/project.yaml`, prefixed with its area when it is a domain
  component (`Backend - Job sources`), or the sub-area's `name` in `templates/areas.yaml` (`Database - schema`, `UI
  - tabs`). `epic.py new-task` and `migrate-feature` add it; `--plain-title` / `--keep-title` leave a title alone.
- After the label, start with what exists when it is done (a noun phrase or a verb): *Retry a failed sync once*, *The
  Ideas tab*. Sentence case, no ids, no file names, no trailing full stop, at most about 80 characters (120 is the
  hard limit).
- An old title that already says it well keeps its words; only the area label goes in front. Rewrite it when it is an
  id, a slug, a file name, a step number, or only makes sense next to the old plan.
- `epic.py check` warns on a title that reads like an id and on a task title without its area label.
- A phase title never carries a number: the Progress table shows the phase's ordinal (1, 2, 3 …) in its own `#`
  column and links the title alone, and the folder number (`30-jira-sync`) is only a sort key with gaps. In prose,
  name a phase by its title, or by its folder when a command needs it (`--phase 30`).

## Summary

One sentence for the card, under 200 characters, about the outcome for whoever uses it: *A sync that fails on a Jira
error is retried once with backoff before it is reported.* Not a restatement of the title, not a plan step.

## Description

Tasks (`## What`, `## Why`, `## Done when`, `## Notes`):

- **What** says what exists, in the tense that matches the status: *The board's sidebar lists failed syncs …* for
  `done`, *… will list …* or the plain present for open work. For a done task, describe what was built (read the
  merged PR's diff), not only what the old file planned; where the build differs from the plan, say so in one line
  (*Built as a panel, not a tab*).
- **Why** is the problem it solves or the phase step it delivers, one or two lines.
- **Done when** is a `- [ ]` checklist of observable checks (a command, a page, a test). Tick (`- [x]`) each check
  the code or a merged PR shows true; leave the rest unticked and name them in the history comment.
- **Notes** lists the files to start from, as `` `path` `` (so `epic.py evidence` can check them), and the PRs that
  built it (`portfolio-map#57` or `#57`): `evidence` and `history` count a PR the task cites.

Phases (`## Description`, `## Done when`, `prs`, `left`): the Description says what the feature is for and lists its
parts; `prs` every merged PR that delivered one of its tasks; `left` one line of what is really left, or `Nothing`.

The Epic: `summary` what the repo is, `status_note` one line on where the whole plan stands today.

## Status from evidence

The status is what the repo shows, not what the old file said. `epic.py evidence [--open]` lists, per task: where and
when it was planned and with which status, the merged PRs and commits that name it (by number, branch or a focused
change to its file), open PRs, and whether the files it names exist, with a suggested status. Then:

| The repo shows | Status |
|---|---|
| A merged PR with code changes delivers it, and every check is true | `done`, checks ticked |
| Some of it merged, or an open PR / factory job works on it | `in-progress` |
| It waits on a decision, a secret, a sudo step or another repo | `blocked`, the reason in the comment (`evidence` keeps a blocked task blocked until it is fully built) |
| Built, but a live check (a real site, the cluster, a phone) hasn't run | `in-progress`, the live check unticked; `migrate-feature` leaves live checks unticked |
| Nothing names it, and the files it names don't exist | `todo` |
| `evidence` says `check`: the files it names exist but no PR names it | read the files: built → `done` (with the commits that did it); not → `todo` |

Read the code before writing `done`: the suggestion only finds the PRs. A file that said `done` with no PR and no code
behind it goes back to `in-progress` or `todo`, and the comment says why. Never write `rejected` or `ready: true`:
propose them to the owner.

## The history comment

Every task that `setup` moves, and every open item `update` changes, gets one comment that tells its story:
planned → built → now. `epic.py history <file>` drafts it from the evidence; read it, then write it with your verdict
after checking the code:

```sh
python3 <PLUGIN>/scripts/epic.py --repo <root> history epic/30-jira-sync/034-retry-failed-sync.md \
  --now "done: the retry is in jira_sync.py and test_jira_sync.py covers it" --write --login <login>
```

It appends a `migration · history` comment (setup) like:

```text
Planned: 2026-11-02 in docs/features/034-retry-failed-sync.md as "Retry syncs" (status draft, phase plan/7).
Built: portfolio-map#57 merged 2026-11-12 (backend/portfolio_map/jira_sync.py, backend/tests/test_jira_sync.py).
Checks: 2 of 3 done.
Now: in progress: the retry is merged; the live check on a real Jira site is left.
```

In `update`, write the same story as an `agent` comment with `--ref update` (`epic.py comment`), saying only what
changed since the last one. Comments go to Jira: no secrets, tokens or private hostnames.
