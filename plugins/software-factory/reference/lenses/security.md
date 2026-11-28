# Lens: security

- **Access:** every new or changed endpoint, handler, route or query checks who the caller is and that
  they may touch what they touch. Nothing newly reachable from outside without a reason in the spec.
- **Input:** user input is validated and never reaches SQL, shell commands, file paths, templates or
  HTML unescaped.
- **Secrets:** no keys, tokens, passwords or private hostnames in code, config, logs, docs or commits.
  Secrets come from the repo's secret store, never a literal. The gate's gitleaks scan catches the known
  formats; you catch the rest (a private hostname, an internal URL, a password in a test fixture).
- **Secret-scan allowlist:** when the round's `checks.md` has `## Secret allowlist changed by this job` (the job
  changed `.gitleaks.toml` or `.gitleaksignore`, or added a `gitleaks:allow` comment), say in your review what each
  entry hides and whether it is a real secret. A job never allowlists its own finding: if the entry covers
  something the job added, that is CHANGES (remove the secret instead). Either way the approver escalates the
  allowlist change to the owner, who decides it.
- **Exposure:** responses, logs, error pages and public docs don't leak ids, emails, tokens or internals.
- **Supply chain:** new dependencies or images are needed, maintained and pinned the way the repo pins
  them.
- **Workloads:** containers don't gain privileges, host mounts, host network or broader service
  account rights.

Use CHANGES only for real problems this change introduces or makes worse; pre-existing issues go
under Notes.
