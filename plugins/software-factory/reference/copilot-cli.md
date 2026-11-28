# GitHub Copilot CLI: what the factory relies on

What the factory's copilot path (`factory.py drive` and `run-step`, README "Coding tool") assumes about GitHub
Copilot CLI (`copilot`, npm package `@github/copilot`, repository `github/copilot-cli`), with the source of each
fact. Read on 2026-11-29 against Copilot CLI 1.0.117 (the newest release then); the runners pin 1.0.112. Check this
page again before moving the pin: the CLI changes weekly.

Sources (fetched 2026-11-29):

- [AUTH] <https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/authenticate-copilot-cli>
- [PROG] <https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference>
- [CMD] <https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference>
- [CFG] <https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-config-dir-reference>
- [AGT] <https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/create-custom-agents-for-cli>
- [AGREF] <https://docs.github.com/en/copilot/reference/custom-agents-configuration>
- [INS] <https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-custom-instructions>
- [MCP] <https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers>
- [INST] <https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/install-copilot-cli>
- [ABOUT] <https://docs.github.com/en/copilot/concepts/agents/about-copilot-cli>
- [CL] <https://github.com/github/copilot-cli/blob/main/changelog.md>
- [REL] <https://github.com/github/copilot-cli/releases> (each release has `SHA256SUMS.txt`)

## Running without a person

| Need | What Copilot CLI has | Source |
|---|---|---|
| One prompt, then exit | `-p PROMPT` / `--prompt`: runs non-interactively and exits; non-zero when interrupted or the final response is empty | PROG |
| No questions | `--no-ask-user`: disables the `ask_user` tool | CMD |
| Tool approval | `--allow-all-tools`, `--allow-tool=TOOL`, `--deny-tool=TOOL`; without them, a request that needs approval is denied in a non-interactive run. `--deny-tool` wins over the allow options | PROG, ABOUT |
| Pattern syntax | `Kind(argument)`: `shell(git push)`, `shell(git:*)` (the stem followed by a space: matches `git push`, not `gitea`), `write`, `url(github.com)`, `MyMCP(create_issue)` or `MyMCP` for a whole server | CMD, PROG |
| Paths | Files outside the working directory need `--add-dir=DIR` (repeatable); `--allow-all-paths` turns the check off; `--allow-all` / `--yolo` = all tools, paths and URLs | CMD, PROG |
| Secrets in the shell | `--secret-env-vars=VAR`: redacts a variable from the shell's and MCP servers' environment | CMD |
| MCP | `--disable-builtin-mcps` (the built-in GitHub MCP server among them), `--disable-mcp-server=NAME`, `--additional-mcp-config=JSON` for one session; user config `~/.copilot/mcp-config.json`; project `.mcp.json` / `.github/mcp.json` only in trusted folders | CMD, MCP |
| Output | `--output-format=json`: JSONL, one object per line; `--share=PATH`: the transcript as Markdown after a programmatic run | CMD |
| Updates | `--no-auto-update`, `COPILOT_AUTO_UPDATE=false` | CMD, PROG |
| Model | `--model=MODEL` (`auto` lets Copilot pick), `COPILOT_MODEL`; a custom agent's `model` applies below `--model` | CMD, PROG |
| Config folder | `COPILOT_HOME` replaces `~/.copilot` (settings, agents, MCP config, logs) | CMD, CFG |

## Logging in headless

- Token variables, first one set wins: `COPILOT_GITHUB_TOKEN`, `GH_TOKEN`, `GITHUB_TOKEN`; then the OAuth token of
  `copilot login` in the keychain; then `gh auth token`. [AUTH]
- Token types: an OAuth token (`gho_`), a GitHub App user token (`ghu_`), or a **fine-grained personal access token**
  (`github_pat_`) with the account permission **Copilot Requests**. A classic token (`ghp_`) is not supported. [AUTH]
- "Under Resource owner, select your personal account. Do not select an organization. The Copilot Requests permission
  is only available on user-owned fine-grained personal access tokens." [AUTH]

So the owner's phase-13 token (resource owner `cloudutsukpilot`, repository permissions) **can't** carry Copilot
Requests. Copilot needs a second fine-grained token, owned by the owner's personal account, with only that account
permission and no repository access. The runners keep it next to the first, as `copilot_token` in OpenBao
`kv/ci/github-owner` (homelab-gitops portfolio-tasks README; infra-local `host/github/store-owner-token.sh --copilot`).
Commits and pull requests still go through the phase-13 token and the owner's git identity, so they show the owner
whichever CLI wrote the code.

## Custom agents and instructions

- A custom agent is a Markdown file with front matter, `<name>.agent.md`, in `~/.copilot/agents/` (user, under
  `COPILOT_HOME`) or `.github/agents/` (repository); `copilot --agent <name> -p …` runs it. [AGT]
- Front matter: `name`, `description`, `tools`, `model`, `mcp-servers` (CLI and github.com, not IDEs). [AGT, AGREF]
- Tool aliases (case-insensitive): `execute` (`shell`, `Bash`), `read` (`Read`), `edit` (`Edit`, `Write`),
  `search` (`Grep`, `Glob`), `agent` (`Task`), `web` (`WebSearch`, `WebFetch`), `todo`. "All unrecognized tool names
  are ignored." [AGREF]
- Instructions the CLI reads by itself: `AGENTS.md`, `CLAUDE.md`, `.github/copilot-instructions.md`,
  `.github/instructions/**/*.instructions.md`, `~/.copilot/copilot-instructions.md`; `COPILOT_CUSTOM_INSTRUCTIONS_DIRS`
  adds folders; `--no-custom-instructions` turns them off. [INS, CMD]

The factory renders `agents/<role>.md` into `$COPILOT_HOME/agents/software-factory-<role>.agent.md` before every
step (`factory.py copilot-agents`), with its tools mapped to the aliases above. Nothing is written into the repo: the
agent files and the step prompt carry the instructions, and the repo's own `AGENTS.md` is read as Copilot always
reads it.

## Commit trailers

The setting `includeCoAuthoredBy` (default `true`) adds a `Co-authored-by` trailer to commits the agent makes; set
`"includeCoAuthoredBy": false` in `$COPILOT_HOME/settings.json` [CFG; CL 1.0.110: `copilot -p` honours it]. The
factory refuses to start a copilot step until it is off, and stops a job whose step commits carry the trailer anyway.

## Installing a pinned version

- npm: `npm install -g @github/copilot@<version>` (Node.js 22 or later). The npm package is a loader whose platform
  binary comes from an optional dependency (`@github/copilot-linux-x64`, …). [INST; `npm view @github/copilot`]
- Release assets: `copilot-linux-x64.tar.gz` and `copilot-linux-arm64.tar.gz` (one static `copilot` binary each),
  with `SHA256SUMS.txt` in the same release. [REL]
- The homelab runners download the release asset for the pinned version and check its sum
  (homelab-gitops `profiles.yaml` `copilot_cli`), as they do for the default coding CLI.

## A command allowlist instead of --allow-all-tools

`copilot help permissions` (1.0.112): `--allow-tool='shell(npm:*)'` allows every `npm` command (the `:*` stem form:
`shell(git:*)` matches `git push`, not `gitea`), `write` allows file edits, `read` file reads, and a deny rule wins
over every allow. For git, gh, npm, pnpm, yarn, cargo, go, pip, mvn, gradle, dotnet "and similar tools" only the
first subcommand is part of the name, so an allow rule can't be narrower than `shell(<tool> <subcommand>)`. When
`FACTORY_COPILOT_ALLOW_TOOLS` names a file of such patterns, `copilot_argv` passes one `--allow-tool` per line in
place of `--allow-all-tools`; a non-interactive run denies whatever no rule allows. The homelab runners render that
file from the repo's type (homelab-gitops `portfolio-tasks` `profiles.yaml` `command_allowlist`).

## Not documented, so not relied on

- The JSONL event names of `--output-format json`. The factory's merge check reads every `command` string and every
  tool name in the log, whatever the event's shape.
- Deny patterns deeper than the first subcommand (so none is passed). `copilot help permissions` (1.0.112, checked against the real CLI 2026-11-29) says a `git` or
  `gh` shell rule matches on the **first subcommand only**: `shell(git push)` matches, `shell(gh pr merge)` and
  `shell(git -c)` never do. So the factory names whole first subcommands: `shell(gh pr)`, `shell(gh api)`,
  `shell(gh repo)`, `shell(gh secret)`, `shell(gh variable)`, `shell(gh workflow)`, `shell(gh release)`,
  `shell(git push)`, `shell(git config)`, and `github-mcp-server(merge_pull_request)` with `--disable-builtin-mcps`.
  No step needs `gh` (the factory pushes and opens the PR), so denying all of `gh pr` and `gh api` costs nothing. A
  form the rules may not catch (`git -c … push`, `env gh …`, a script) is held by the gh shim, the push block and
  the merge scan of the step's log, which are the real enforcement.
- An exit code for a missing login: a run without a token is caught before Copilot starts (`factory.py copilot-check`).
- Whether a custom agent can start its own subagents. The factory never asks it to: one step is one `copilot -p`.
