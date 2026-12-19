# Principles

The rules this repo never breaks, whatever a feature asks for. The software factory's spec writer, spec critic,
planner, builder, reviewers and approver read them; a change the approver finds breaks one is escalated to the owner.

Keep at most 15, one line each, numbered in order as `- P-1 <rule>`. Lessons and conventions go to docs/memory/ and
AGENTS.md, not here. Until a line below starts with `- P-1`, the factory checks no principles.

Examples to replace (from AGENTS.md, CLAUDE.md and the ADRs, with the owner):

    - P-1 No secret, token or personal address in the repo: secrets live in the secret store.
    - P-2 A merge to main is a deploy: main always builds and deploys.
    - P-3 Packages come only through the approved registry proxy.
