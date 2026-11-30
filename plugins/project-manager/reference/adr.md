# adr: where a repo's decisions live, and how `epic/` links them

`epic/` is the work, which Jira mirrors. Decisions are not work: they outlive the task that made them, and later work
refers to them by number. So decisions are architecture decision records (ADRs) in `docs/adr/`, and the Epic, a Phase
or a Task only **links** them from a `## Decisions` section. Nothing in `epic/` holds a decision table of its own.

`E` below means `python3 <PLUGIN>/scripts/epic.py --repo <repo root>`.

## Where

| Decision | Lives in |
|---|---|
| This repo's own choice (its design, its data model, its UI, its CI) | this repo's `docs/adr/NNNN-slug.md` |
| A choice that binds several repos or the platform (a cluster, a shared service, a convention every repo follows) | homelab-gitops `docs/adr/` (the platform log); this repo's phase links it by URL |

One folder name in every repo: `docs/adr/`. A repo that kept them elsewhere (`docs/decisions/`) moves them with
`E adr migrate` (below), keeping the numbers.

## Format

homelab-gitops's MADR form, so one checker fits every repo (`E adr check` applies the same rules as homelab-gitops
`scripts/check_adrs.py`). Template: `<PLUGIN>/templates/adr.md`.

```markdown
---
id: "0007"
title: Autonomy levels per action, L0 to L3
status: accepted        # proposed | accepted | deprecated | superseded by NNNN
date: 2026-10-12
deciders: [SakharamS]
related_repos: [platform-wardens]
---

# 0007. Autonomy levels per action, L0 to L3

## Context
## Decision
## Considered options
## Consequences
## Related            (optional: the phase, other ADRs, plans)
```

- `NNNN` is four digits, unique in the repo, never reused or renumbered. `E adr new` takes the next one.
- A changed decision is a **new** ADR; the old one's status becomes `superseded by NNNN`. Never rewrite an accepted
  ADR's Decision.
- `docs/adr/README.md` is the index, one table row per ADR: `E adr index` writes it (and `template.md` when
  missing). `E adr check` fails when it is stale.
- Titles state the decision (*Agents identify CI jobs by id, not name*), not the topic (*CI jobs*).

## Linking from `epic/`

The node the decision belongs to (usually the phase that made it) gets a `## Decisions` section of links, one per
line, and nothing else:

```markdown
## Decisions
- [ADR 0007: Autonomy levels per action, L0 to L3](../../docs/adr/0007-autonomy-levels.md)
- [Platform ADR 0128: Agents write as the owner](https://github.com/cloudutsukpilot/homelab-gitops/blob/main/docs/adr/0128-agents-write-as-the-owner.md)
```

`E adr new --title T --status accepted --node epic/30-jira/PHASE.md` writes the ADR (with a Related link back to the
phase), adds the line to the node's `## Decisions` and rewrites the index. `E gaps` flags a phase or the Epic that
keeps decisions in a section of its own (`## Decided`, `## Design decisions` …), a `### Decisions` subsection or a
bold `**Decisions (date):**` line inside another section with no ADR link under it, or a `## Decisions` line that is
not an ADR link. The ADR's slug is at most seven words of its title, cut at the title's first `:`, `;`, `,`, dash or
bracket when the title is longer.

## Commands

| Command | Does |
|---|---|
| `E adr list` | id, status, date, title of each ADR |
| `E adr check` | the format rules, the index, links between ADRs, and a leftover `docs/decisions/` |
| `E adr index` | rewrite `docs/adr/README.md`'s table (keeps the intro, and a note written after a title or status by hand, such as `(amends 0005)`, while that title or status is unchanged) and add `template.md` when missing |
| `E adr new --title T [--status S] [--decider L] [--related a,b] [--date D] [--node FILE]` | the next ADR, linked from FILE |
| `E adr migrate [--login L]` | `docs/decisions/` → `docs/adr/` with `git mv`: numbers kept, status lines in the text turned into front matter, `# NNNN. Title`, section names normalised and put in order, missing *Considered options* / *Consequences* added as a stub that says so, the index written, and every link in the repo to the old folder fixed. It prints what needs a hand (a record with no Context or Decision) |
| `E adr fix [--login L]` | the same conversion, in place, for files already in `docs/adr/` that fail the check (a bare `superseded` becomes `superseded by NNNN` from the body's "Superseded by ADR NNNN", else `deprecated` with a note) |

## In setup (an onboarded repo)

After `epic/` is written (setup.md, step 8), in its own commit or PR:

1. `E adr migrate` when the repo has `docs/decisions/`; `E adr fix` when its `docs/adr/` fails the check; `E adr
   index` when it has ADRs but no index. Read the notes it prints and fix those by hand.
2. Each *Decided* / *Design decisions* section of the old plan (now in EPIC.md or a PHASE.md): every decision in it
   that a later reader would cite becomes an ADR (`E adr new --status accepted --date <the day it was decided>
   --node <that PHASE.md>`), with Context from the plan's prose, Decision from the row, Considered options from what
   the plan weighed (or the stub line when it weighed nothing). Small choices that only matter inside the phase stay as
   a sentence in its Description. Then remove the old section; the phase's `## Decisions` links replace it.
3. Decisions the plan points to in homelab-gitops: a link line in `## Decisions`, not a copy.
4. `E adr check` (0 errors) and `E gaps` (no decided-section gaps). Links from other repos to `docs/decisions/…` go in
   the PR body's *links left to fix*.
5. Merge with rebase or a merge commit, never squash, when the PR moves files (setup.md, *Commit and PR*).

A new repo gets `docs/adr/README.md` and `template.md` (`E adr index`) with its first decision, not before.

## In place and update

- **place**: a request that makes or changes a decision (a new dependency, a data model, an interface other repos use,
  a rule the repo will follow) gets an ADR in the same PR as the work: a `docs-decisions` task in the phase, or the ADR
  written with the work's task and linked from its phase. A changed decision supersedes the old ADR.
- **update**: never edits an accepted ADR. A phase whose work showed a decision was wrong gets a note in its comment
  and an owner step: *write an ADR that supersedes NNNN*.
