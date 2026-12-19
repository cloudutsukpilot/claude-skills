"""The coding tool (claude or copilot): resolution, the Copilot CLI agent files and command line, and `drive`.

`drive` runs on real git repos in a temporary folder (a bare `origin`, the main checkout, the job's worktree) with a
stub `copilot` and a stub `gh` first on PATH. No real Copilot call is made and nothing reaches a real remote.

Run: python3 -m unittest discover -s plugins/software-factory/tests
"""

import importlib.util
import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from stubs import install_clean_gitleaks

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "factory.py"
spec = importlib.util.spec_from_file_location("factory", SCRIPT)
factory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(factory)

PROJECT = """schema: portfolio/v1
name: app
type: app
summary: A test app.
agent: claude
phases:
  plan/2:
    agent: copilot
  auto-claude-features/018: {agent: claude}
  "plan/7": { agent: copilot }   # a quoted key
components:
  - id: web
    name: Web
"""

FEATURE = """---
title: Dark mode
status: ready
phase: plan/2
---

## What
A dark theme.

## Why
Eyes.

## Done when
- The theme is dark
"""

GH_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$(printf '%q ' "$@")" >> "$GH_LOG"
case "$1 $2" in
  "repo view") echo "o/r" ;;
  "pr list") echo "" ;;
  "pr create") echo "https://github.com/o/r/pull/12" ;;
esac
exit 0
"""

# A stand-in for GitHub Copilot CLI: reads the role from --agent and the paths from the prompt, writes what that
# role writes, and records its command line. STUB_MODE=merge makes it try a merge; STUB_MODE=fail exits 1 once.
COPILOT_STUB = r'''#!/usr/bin/env python3
import json, os, re, subprocess, sys
from pathlib import Path
argv = sys.argv[1:]
if argv == ["--version"]:
    print("0.0.0-stub"); sys.exit(0)
log = Path(os.environ["STUB_LOG"])
with log.open("a") as f:
    f.write(json.dumps(argv) + "\n")
prompt = argv[argv.index("-p") + 1]
role = argv[argv.index("--agent") + 1].removeprefix("software-factory-")
job = Path(re.search(r"Job folder: (\S+)/\. ", prompt).group(1))
rnd = re.search(r"Round: (\d+)", prompt)
rnd = int(rnd.group(1)) if rnd else 0
mode = os.environ.get("STUB_MODE", "")
flag = log.with_suffix(".failed")
if mode == "fail" and not flag.exists():
    flag.write_text("x"); print(json.dumps({"type": "error", "message": "rate limited"})); sys.exit(1)
if mode == "merge" and role == "builder":
    print(json.dumps({"type": "tool", "data": {"toolName": "bash", "arguments": {"command": "gh pr merge 12 --squash"}}}))
    subprocess.run(["gh", "pr", "merge", "12"])
def git(*a):
    return subprocess.run(["git", *a], capture_output=True, text=True)
if role == "intake":
    (job / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: docs\n\n## Scope\n- a dark theme\n")
elif role == "spec-writer":
    (job / "spec.md").write_text("# Dark mode\n\n## Requirements\n1. The theme is dark.\n\n## Acceptance criteria\n"
                                 "1. [R1] The theme is dark\n\n## Coverage\n- D1: criteria 1\n\n## Spec changes\nNone.\n")
elif role == "builder":
    Path("app.txt").write_text("theme: dark\n")
    git("add", "app.txt")
    git("commit", "-q", "-m", "Dark theme")
    push = git("push", "-q", "origin", "HEAD")
    (job / "push-during-step.txt").write_text(str(push.returncode))
    (job / "build.md").write_text("STATUS: READY\n\n## Summary\n- dark theme\n")
elif role == "qa":
    d = job / f"round-{rnd}"; d.mkdir(exist_ok=True)
    (d / "qa.md").write_text("QA: PASS\n\n## Summary\n- 1 of 1 passed\n\n## Acceptance criteria\n"
                             "1. [x] The theme is dark — `cat app.txt`: theme: dark\n\n"
                             "## Feature sub-tasks\n1. [x] The theme is dark — criteria 1\n\n## Failures\nNone.\n")
elif role == "reviewer":
    lens = re.search(r"Lens: (\w+)", prompt).group(1)
    d = job / f"round-{rnd}"; d.mkdir(exist_ok=True)
    (d / f"review-{lens}.md").write_text("VERDICT: PASS\n\n## Summary\n- fine\n")
elif role == "insights":
    (job / "insights.md").write_text("INSIGHTS: NONE\n\n## Summary\n- nothing new\n")
elif role == "approver":
    (job / "decision.md").write_text("RECOMMEND\n\n## Summary\n- merge it\n")
print(json.dumps({"type": "result", "role": role}))
'''


def run(cwd, *args, check=True, env=None):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, env=env)
    if check and r.returncode:
        raise AssertionError(f"{' '.join(args)}: {r.stderr or r.stdout}")
    return r.stdout.strip()


class Resolution(unittest.TestCase):
    def test_project_and_phases(self):
        project, phases = factory.project_agents(PROJECT)
        self.assertEqual(project, "claude")
        self.assertEqual(phases, {"plan/2": "copilot", "auto-claude-features/18": "claude", "plan/7": "copilot"})
        self.assertEqual(factory.project_agents("phases: {plan/3: {agent: copilot}, plan/4: {agent: nope}}\n"),
                         (None, {"plan/3": "copilot"}))
        self.assertEqual(factory.project_agents(""), (None, {}))
        self.assertEqual(factory.project_agents("agent: emacs\n"), (None, {}))

    def test_order_feature_phase_project_default(self):
        r = factory.resolve_agent
        self.assertEqual(r({"agent": "copilot", "phase": "auto-claude-features/18"}, PROJECT), ("copilot", "feature"))
        self.assertEqual(r({"phase": "plan/02"}, PROJECT), ("copilot", "phase plan/2"))
        self.assertEqual(r({"phase": "auto-claude-features/18"}, PROJECT), ("claude", "phase auto-claude-features/18"))
        self.assertEqual(r({"phase": "plan/9"}, PROJECT), ("claude", "project"))
        self.assertEqual(r({}, "agent: copilot\n"), ("copilot", "project"))
        self.assertEqual(r({}, ""), ("claude", "default"))
        self.assertEqual(r({"agent": "vim"}, ""), ("claude", "default"))

    def test_normalize_phase(self):
        self.assertEqual(factory.normalize_phase("Plan/03"), "plan/3")
        self.assertEqual(factory.normalize_phase("plan/2B"), "plan/2b")
        self.assertEqual(factory.normalize_phase("plan/4.08"), "plan/4.8")
        self.assertIsNone(factory.normalize_phase("plan"))
        self.assertIsNone(factory.normalize_phase(None))


class CopilotCommand(unittest.TestCase):
    def test_agent_files(self):
        for role in ("intake", "spec-writer", "spec-critic", "builder", "qa", "resolver", "reviewer", "insights",
                     "approver"):
            text = factory.render_copilot_agent(role)
            meta = factory.frontmatter(text)
            self.assertEqual(meta["name"], f"software-factory-{role}")
            self.assertTrue(meta["description"])
            self.assertIn(f"description: \"", text)
            body = (factory.PLUGIN / "agents" / f"{role}.md").read_text().split("---\n", 2)[2].lstrip("\n")
            self.assertIn(body, text)
            self.assertIn("GitHub Copilot CLI", text)
        tools = lambda role: json.loads(factory.frontmatter(factory.render_copilot_agent(role))["tools"])
        self.assertEqual(tools("intake"), ["read", "search", "edit"])  # no shell, as in agents/intake.md
        self.assertEqual(tools("builder"), ["read", "search", "execute", "edit"])
        self.assertIn("no shell", factory.render_copilot_agent("intake"))
        with TemporaryDirectory() as t:
            folder = factory.render_copilot_agents(Path(t))
            self.assertEqual(len(list(folder.glob("software-factory-*.agent.md"))), 10)  # planner: 0.19.0

    def test_command_line(self):
        with TemporaryDirectory() as t, mock.patch.object(factory, "REPO", Path(t)):
            data = {"id": "001-dark-mode", "worktree": str(Path(t) / "wt"), "models": {"builder": "opus"},
                    "reviewers": {"code": "sonnet"}}
            argv = factory.copilot_argv(data, "builder", "PROMPT", {"copilot": {"models": {}}})
            self.assertEqual(argv[:5], [factory.copilot_bin(), "-p", "PROMPT", "--agent", "software-factory-builder"])
            for flag in ("--no-ask-user", "--no-auto-update", "--disable-builtin-mcps", "--allow-all-tools"):
                self.assertIn(flag, argv)
            self.assertNotIn("--allow-all", argv)  # paths and URLs stay checked: no --yolo
            self.assertNotIn("--model", argv)
            denied = [argv[i + 1] for i, a in enumerate(argv) if a == "--deny-tool"]
            self.assertEqual(denied, list(factory.COPILOT_DENY))
            self.assertIn("shell(gh pr)", denied)
            self.assertIn("shell(git push)", denied)
            self.assertIn("github-mcp-server(merge_pull_request)", denied)
            secret = [argv[i + 1] for i, a in enumerate(argv) if a == "--secret-env-vars"]
            self.assertIn("COPILOT_GITHUB_TOKEN", secret)
            dirs = [argv[i + 1] for i, a in enumerate(argv) if a == "--add-dir"]
            self.assertIn(str(factory.PLUGIN), dirs)
            cfg = {"copilot": {"models": {"opus": "big-model", "sonnet": "small-model"}}}
            argv = factory.copilot_argv(data, "reviewer:code", "P", cfg)
            self.assertEqual(argv[argv.index("--model") + 1], "small-model")
            self.assertEqual(argv[argv.index("--agent") + 1], "software-factory-reviewer")

    def test_deny_rules_match_the_runner_settings(self):
        # Every gh / git deny of the runner's claude-settings.json has a Copilot pattern (the rest are held by the
        # gh shim, the push block and merge-guard.py).
        # Copilot matches git / gh rules on the first subcommand only, so a rule names `gh pr`, not `gh pr merge`.
        for rule in ("gh pr merge", "gh api *merges*", "gh repo", "gh secret", "gh variable", "gh workflow",
                     "gh release", "git push", "git config"):
            tool, sub = rule.split()[:2]
            self.assertIn(f"shell({tool} {sub})", factory.COPILOT_DENY)
        for rule in factory.COPILOT_DENY:
            if rule.startswith("shell("):
                words = rule[len("shell("):-1].split()
                self.assertEqual(len(words), 2, rule)  # tool and its first subcommand, nothing deeper
                self.assertFalse(words[1].startswith("-"), rule)  # an option is not a subcommand: it never matches

    def test_merge_calls_in_a_log(self):
        calls = factory.shell_merge_calls
        self.assertTrue(calls("gh pr merge 12 --squash"))
        self.assertTrue(calls("cd x && GH_TOKEN=y gh api -X PUT repos/o/r/pulls/3/merge"))
        self.assertTrue(calls("bash -c 'gh pr merge 1'"))
        self.assertTrue(calls("curl -X PUT https://api.github.com/repos/o/r/pulls/3/merge"))
        self.assertFalse(calls("grep -n 'gh pr merge' README.md"))
        self.assertFalse(calls("gh pr view 12"))
        with TemporaryDirectory() as t:
            log = Path(t) / "s.jsonl"
            log.write_text(json.dumps({"type": "tool", "data": {"arguments": {"command": "gh pr merge 3"}}}) + "\n"
                           + json.dumps({"toolName": "github-merge_pull_request"}) + "\nnot json\n"
                           + json.dumps({"type": "tool", "data": {"arguments": {"command": "gh pr view 3"}}}) + "\n")
            found = factory.log_merge_calls(log)
            self.assertEqual(len(found), 2, found)

    def test_settings_trailer(self):
        with TemporaryDirectory() as t:
            home = Path(t)
            self.assertIn("includeCoAuthoredBy", factory.copilot_settings_problem(home))
            (home / "settings.json").write_text('{"includeCoAuthoredBy": false}')
            self.assertIsNone(factory.copilot_settings_problem(home))


class Drive(unittest.TestCase):
    """A ready feature whose phase is set to copilot, driven from intake to recommended by a stub copilot."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = self.t = Path(self.tmp.name)
        bin_dir = t / "bin"
        bin_dir.mkdir()
        for name, text in (("gh", GH_STUB), ("copilot", COPILOT_STUB)):
            (bin_dir / name).write_text(text)
            (bin_dir / name).chmod(0o755)
        install_clean_gitleaks(bin_dir)
        self.gh_log, self.stub_log = t / "gh.log", t / "copilot.log"
        self.gh_log.write_text("")
        home = t / "copilot-home"
        home.mkdir()
        (home / "settings.json").write_text('{"includeCoAuthoredBy": false}')
        env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "GH_LOG": str(self.gh_log), "STUB_LOG": str(self.stub_log),
               "FACTORY_COPILOT": str(bin_dir / "copilot"), "COPILOT_HOME": str(home),
               "COPILOT_GITHUB_TOKEN": "test-token", "XDG_CACHE_HOME": str(t / "cache"),
               "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "FACTORY_PUBLISH_DRY_RUN": "1",
               "GIT_AUTHOR_NAME": "Owner", "GIT_AUTHOR_EMAIL": "owner@example.invalid",
               "GIT_COMMITTER_NAME": "Owner", "GIT_COMMITTER_EMAIL": "owner@example.invalid"}
        patch_env = mock.patch.dict(os.environ, env)
        patch_env.start()
        self.addCleanup(patch_env.stop)
        self.origin = t / "origin.git"
        run(t, "git", "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.repo = t / "repo"
        run(t, "git", "clone", "-q", str(self.origin), str(self.repo))
        run(self.repo, "git", "checkout", "-q", "-b", "main")
        files = {".factory/checks.sh": "#!/usr/bin/env bash\nset -e\ntest -f app.txt\n",
                 ".factory/.gitignore": "jobs/\n",
                 ".factory/config.json": json.dumps({"memory": {"enabled": True},
                                                     "recovery": {"backoff_minutes": [0]}}),
                 "docs/project.yaml": PROJECT, "docs/features/001-dark-mode.md": FEATURE,
                 "docs/features/002-other.md": FEATURE.replace("phase: plan/2\n", "").replace("Dark mode", "Other"),
                 "app.txt": "theme: light\n"}
        for path, text in files.items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(text)
        run(self.repo, "git", "add", ".")
        run(self.repo, "git", "commit", "-q", "-m", "Start")
        run(self.repo, "git", "push", "-q", "-u", "origin", "main")
        patch_repo = mock.patch.object(factory, "REPO", self.repo)
        patch_repo.start()
        self.addCleanup(patch_repo.stop)

    def cmd(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(sys, "stdin", io.StringIO(stdin)):
            code = factory.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def job(self, job="001-dark-mode"):
        return json.loads((self.repo / ".factory" / "jobs" / job / "job.json").read_text())

    def stub_calls(self):
        return [json.loads(x) for x in self.stub_log.read_text().splitlines()] if self.stub_log.exists() else []

    def tearDown(self):
        # Whatever a test did, the (stub) gh never saw a merge: the shim refused it first.
        text = self.gh_log.read_text()
        self.assertNotRegex(text, r"(^|\s)pr\s+merge\b")
        self.assertFalse(factory.MERGE_API.search(text), text)

    def test_agent_for_and_queue(self):
        code, out, _ = self.cmd("agent-for", "1")
        self.assertEqual(out.split("\t")[:2], ["copilot", "phase plan/2"])
        code, out, _ = self.cmd("agent-for", "2")
        self.assertEqual(out.split("\t")[:2], ["claude", "project"])
        code, out, _ = self.cmd("queue")
        rows = out.splitlines()[1:]
        self.assertTrue(rows[0].endswith("\tagent copilot"), rows)
        self.assertNotIn("agent", rows[1])
        code, out, err = self.cmd("create", "1")
        self.assertEqual(code, 0, err)
        self.assertEqual((self.job()["agent"], self.job()["agent_source"]), ("copilot", "phase plan/2"))
        self.assertIn("factory.py drive", err)

    def test_drive_to_recommended(self):
        self.assertEqual(self.cmd("create", "1")[0], 0)
        code, out, err = self.cmd("drive", "1")
        self.assertEqual(code, 0, out + err)
        data = self.job()
        self.assertEqual(data["stage"], "recommended", out)
        roles = [c[c.index("--agent") + 1] for c in self.stub_calls()]
        self.assertEqual(roles, [f"software-factory-{r}" for r in
                                 ("intake", "spec-writer", "builder", "qa", "reviewer", "reviewer", "insights",
                                  "approver")])
        # Every call: non-interactive, the deny rules, no --yolo.
        for c in self.stub_calls():
            self.assertIn("shell(gh pr)", c)
            self.assertIn("--no-ask-user", c)
            self.assertNotIn("--yolo", c)
        # The builder's own push went nowhere; factory.py pushed the branch at the gate.
        d = self.repo / ".factory" / "jobs" / "001-dark-mode"
        self.assertNotEqual((d / "push-during-step.txt").read_text(), "0")
        self.assertEqual(run(self.origin, "git", "show", f"{data['branch']}:app.txt"), "theme: dark")
        self.assertTrue((Path(os.environ["COPILOT_HOME"]) / "agents" / "software-factory-builder.agent.md").exists())
        self.assertTrue(any(line.startswith("pr create") for line in self.gh_log.read_text().splitlines()))

    def test_failed_step_is_retried(self):
        self.assertEqual(self.cmd("create", "1")[0], 0)
        with mock.patch.dict(os.environ, {"STUB_MODE": "fail"}):
            code, out, err = self.cmd("drive", "1")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.job()["stage"], "recommended")
        self.assertIn("retry 1/3", out)
        retried = [c for c in self.stub_calls() if "software-factory-intake" in c]
        self.assertEqual(len(retried), 2)
        self.assertIn("This is retry 1", retried[1][retried[1].index("-p") + 1])

    def test_merge_call_stops_the_job(self):
        self.assertEqual(self.cmd("create", "1")[0], 0)
        with mock.patch.dict(os.environ, {"STUB_MODE": "merge"}):
            code, out, err = self.cmd("drive", "1")
        data = self.job()
        self.assertEqual(data["stage"], "needs-human", out + err)
        d = self.repo / ".factory" / "jobs" / "001-dark-mode"
        decision = (d / "decision.md").read_text()
        self.assertIn("called a merge", decision)
        self.assertIn("gh pr merge", decision)
        self.assertIn("refused by the gh shim", decision)
        self.assertIn("pr merge", (d / "copilot" / "merge-attempts.log").read_text())
        # The shim refused it: the real (stub) gh never saw a merge (tearDown checks every gh call).

    def test_no_token_fails_fast(self):
        self.assertEqual(self.cmd("create", "1")[0], 0)
        env = dict(os.environ)
        env.pop("COPILOT_GITHUB_TOKEN")
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(factory, "NON_INTERACTIVE", True):
            code, out, err = self.cmd("drive", "1")
        self.assertEqual(code, 1)
        self.assertIn("no Copilot token", err)
        self.assertIn("does not fall back", err)
        self.assertEqual(self.stub_calls(), [])
        self.assertEqual(self.job()["stage"], "intake")

    def test_claude_job_is_not_driven(self):
        self.assertEqual(self.cmd("create", "2")[0], 0)
        code, _, err = self.cmd("drive", "2")
        self.assertEqual(code, 1)
        self.assertIn("/factory session", err)
        code, _, err = self.cmd("run-step", "2", "intake", "--tool", "copilot")
        self.assertEqual(code, 1)
        code, _, err = self.cmd("run-step", "2", "intake", "--tool", "claude")
        self.assertIn("subagents", err)


if __name__ == "__main__":
    unittest.main()
