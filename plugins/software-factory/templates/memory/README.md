# Memory

What earlier work in this repo learned, kept short so the next change starts with it. The software factory's
`insights` step adds to these files at the end of each job, in that job's own pull request, so every lesson is
reviewed before it lands. People edit them too: they are plain Markdown.

| File | Holds |
|---|---|
| [gotchas.md](gotchas.md) | Traps: what went wrong, where (files or component) and how to avoid it |
| [co-changes.md](co-changes.md) | Files that have to change together |
| [patterns.md](patterns.md) | Conventions that worked here and should be followed |

Each entry is a `### <ID> <title>` heading (`G-`, `C-` or `P-` and a number), key lines, then at most six lines
of text:

```markdown
### G-1 The dev server ignores --port
- date: 2026-11-29
- source: 004-dark-mode (PR #12)
- components: web
- paths: vite.config.ts, src/settings/**
- keywords: port, playwright
- used: 0
`npm run dev -- --port N` still binds 5173 because vite.config.ts pins it.
Avoid: pass the port with `PORT=N`, which the config reads.
```

`components` are ids from `docs/project.yaml`; `paths` are files or globs. Before a job is built, the factory
lists the entries whose component, paths or keywords match the feature as a "Before you start" checklist for
intake and the builder; `used` counts the jobs an entry helped. Each file has a line budget: when it is over,
the least used and oldest entries go first (git history keeps them).

Format: [memory-format](https://github.com/cloudutsukpilot/claude-skills/blob/main/plugins/software-factory/reference/memory-format.md).
