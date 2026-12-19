# Specs

What each component of this repo does today: one file per component, `docs/specs/<component>.md`, named by the
component ids in `docs/project.yaml`. The software factory keeps them (its `finish` step merges the requirements a job
added, changed or removed, once QA verified them), and people can edit them by hand.

## Format

```markdown
# <component>: specs

## Summary
- 3 to 5 bullets

## Requirements

### R-<component>-001 <short title>
The <thing> SHALL <behaviour>.
- Scenario: given <state>, when <action>, then <observable result>
- Check: `<a test file or a command that shows it>`
- Source: <job id>, PR #<n>, <date>
```

- Ids are `R-<component>-NNN`, numbered from 001, and never reused.
- A removed requirement keeps its heading, with `- Removed: <job>, PR #<n>, <date>: <reason>` instead of its body.
- A `- Check:` that names a file must name one that exists: `factory.py specs-check` checks it.

The full rules: the software-factory plugin's `reference/specs-format.md`.
