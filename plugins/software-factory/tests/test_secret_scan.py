"""The gate's secret scan (gitleaks): a planted fake secret fails the gate, the push before the gate is refused, the
report is redacted, a job's own allowlist goes to the owner, and the copilot step's command allowlist.

Every test builds its own repos in a temporary folder: a bare `origin`, the main checkout and the job's worktree, a
stub `gh` first on PATH, nothing published (FACTORY_PUBLISH_DRY_RUN=1). The scan uses the real gitleaks when there is
one (FACTORY_TEST_GITLEAKS, else `gitleaks` on PATH), and otherwise a stub that finds AWS-style access key ids in the
lines the scanned commits add and writes a redacted report like gitleaks'. The tests that need gitleaks' own
behaviour (ignoring the branch's .gitleaksignore and inline allow comments) run only with the real one.

The fake key is built at runtime, never written in this file, so the repo's own secret scans have nothing to find.

Run: python3 -m unittest discover -s plugins/software-factory/tests
"""

import importlib.util
import io
import json
import os
import secrets
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "factory.py"
spec = importlib.util.spec_from_file_location("factory", SCRIPT)
factory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(factory)

JOB = "004-dark-mode"
BRANCH = f"factory/{JOB}"
CHECKS = "#!/usr/bin/env bash\nset -e\ntest ! -e BROKEN\n"
GH_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$GH_LOG"
case "$1 $2" in
  "repo view") echo "o/r" ;;
  "pr list") echo "" ;;
esac
exit 0
"""
# Finds AWS-style access key ids in the added lines of the commits in --log-opts, in the source repository, and writes
# a report with the fields factory.py reads. Secret and Match are redacted, as with --redact.
GITLEAKS_STUB = r"""#!/usr/bin/env python3
import json, re, subprocess, sys
args = sys.argv[1:]
opt = lambda name: args[args.index(name) + 1] if name in args else None
report, rng, source = opt("--report-path"), opt("--log-opts"), args[-1]
log = subprocess.run(["git", "-C", source, "log", "-p", "--format=COMMIT %H", rng], capture_output=True,
                     text=True).stdout
out, commit, path, line = [], None, None, 0
for row in log.splitlines():
    if row.startswith("COMMIT "):
        commit = row.split()[1]
    elif row.startswith("+++ "):
        path = row[6:] if row.startswith("+++ b/") else None
    elif row.startswith("@@"):
        line = int(re.search(r"\+(\d+)", row).group(1)) - 1
    elif row.startswith("+") and path:
        line += 1
        if re.search(r"\bAKIA[A-Z2-7]{16}\b", row):
            out.append({"RuleID": "aws-access-token", "Description": "AWS access key id", "File": path,
                        "StartLine": line, "Commit": commit, "Secret": "REDACTED", "Match": "REDACTED",
                        "Fingerprint": f"{commit}:{path}:aws-access-token:{line}"})
    elif not row.startswith("-"):
        line += 1
open(report, "w").write(json.dumps(out))
"""


def real_gitleaks():
    p = os.environ.get("FACTORY_TEST_GITLEAKS") or shutil.which("gitleaks")
    return p if p and os.access(p, os.X_OK) else None


REAL = real_gitleaks()


def fake_key():
    """An AWS-style access key id, made up here: the AKIA prefix and 16 random base32 characters."""
    return "AKIA" + "".join(secrets.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567") for _ in range(16))


def run(cwd, *args, check=True):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if check and r.returncode:
        raise AssertionError(f"{' '.join(args)}: {r.stderr or r.stdout}")
    return r.stdout.strip()


class Repos(unittest.TestCase):
    """origin (bare), the main checkout (factory.REPO) and the job's worktree."""

    use_real = True

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        self.bin = t / "bin"
        self.bin.mkdir()
        (self.bin / "gh").write_text(GH_STUB)
        (self.bin / "gh").chmod(0o755)
        if self.use_real and REAL:
            self.gitleaks = REAL
        else:
            (self.bin / "gitleaks").write_text(GITLEAKS_STUB)
            (self.bin / "gitleaks").chmod(0o755)
            self.gitleaks = str(self.bin / "gitleaks")
        self.gh_log = t / "gh.log"
        self.gh_log.write_text("")
        env = {"PATH": f"{self.bin}:{os.environ['PATH']}", "GH_LOG": str(self.gh_log),
               "XDG_CACHE_HOME": str(t / "cache"), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
               "FACTORY_PUBLISH_DRY_RUN": "1", "GIT_AUTHOR_NAME": "Owner",
               "GIT_AUTHOR_EMAIL": "owner@example.invalid", "GIT_COMMITTER_NAME": "Owner",
               "GIT_COMMITTER_EMAIL": "owner@example.invalid"}
        patch_env = mock.patch.dict(os.environ, env)
        patch_env.start()
        self.addCleanup(patch_env.stop)
        self.origin = t / "origin.git"
        run(t, "git", "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.repo = t / "repo"
        run(t, "git", "clone", "-q", str(self.origin), str(self.repo))
        run(self.repo, "git", "checkout", "-q", "-b", "main")
        (self.repo / ".factory").mkdir()
        (self.repo / ".factory" / "checks.sh").write_text(CHECKS)
        (self.repo / ".factory" / ".gitignore").write_text("jobs/\n")
        (self.repo / ".factory" / "config.json").write_text(json.dumps({"gate": {"gitleaks_bin": self.gitleaks}}))
        (self.repo / "app.txt").write_text("title: app\ntheme: light\n")
        run(self.repo, "git", "add", ".")
        run(self.repo, "git", "commit", "-q", "-m", "Start")
        run(self.repo, "git", "push", "-q", "-u", "origin", "main")
        patch_repo = mock.patch.object(factory, "REPO", self.repo)
        patch_repo.start()
        self.addCleanup(patch_repo.stop)
        self.d = self.repo / ".factory" / "jobs" / JOB
        self.d.mkdir(parents=True)
        (self.d / "spec.md").write_text("# Dark mode\n\n## Acceptance criteria\n1. The theme is dark\n")
        (self.d / "feature.md").write_text("---\ntitle: Dark mode\nstatus: ready\n---\n")
        (self.d / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\n\n## Scope\n- the theme\n")
        self.wt = factory.worktree_root() / JOB
        self.key = fake_key()

    def make_job(self, stage="gate", **kw):
        data = {"id": JOB, "title": "Dark mode", "feature_path": f"docs/features/{JOB}.md", "base": "main",
                "branch": BRANCH, "worktree": str(self.wt), "port": 5140, "stage": stage, "round": 0,
                "round_start": 0, "risk": "low", "surfaces": [], "reviewers": {"code": "sonnet"}, "reviews": {},
                "models": {"builder": "opus"}, "pr": 12, "pr_url": "https://github.com/o/r/pull/12", "history": []}
        data.update(kw)
        factory.setup_worktree(data)
        factory.write_job(data)
        return data

    def job(self):
        return json.loads((self.d / "job.json").read_text())

    def commit(self, path, text, msg="Change"):
        (self.wt / path).parent.mkdir(parents=True, exist_ok=True)
        (self.wt / path).write_text(text)
        run(self.wt, "git", "add", path)
        run(self.wt, "git", "commit", "-q", "-m", msg)

    def push(self):
        run(self.wt, "git", "push", "-q", "origin", f"{BRANCH}:{BRANCH}")

    def cmd(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(sys, "stdin", io.StringIO(stdin)):
            code = factory.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def plant(self, path="config/aws.ini"):
        """The planted fake secret: an AWS-style key id in a config file, committed on the job's branch."""
        self.commit(path, f'[default]\naws_access_key_id = "{self.key}"\nregion = "eu-west-1"\n', "Add AWS settings")

    def assertNoSecret(self, *texts):
        for text in texts:
            self.assertNotIn(self.key, text)
        for f in self.d.rglob("*"):
            if f.is_file():
                self.assertNotIn(self.key, f.read_text(errors="replace"), f)


class PlantedSecret(Repos):
    def test_planted_fake_secret_fails_the_gate(self):
        self.make_job()
        self.commit("app.txt", "title: app\ntheme: dark\n", "Dark theme")
        self.plant()
        self.push()
        code, out, err = self.cmd("gate", JOB)
        self.assertEqual(code, 0, err)
        self.assertIn("gate FAIL → build", out)
        checks = (self.d / "round-1" / "checks.md").read_text()
        self.assertTrue(checks.startswith("GATE: FAIL"))
        self.assertIn("The secret scan (gitleaks) found 1 secret(s) the branch adds", checks)
        self.assertIn("| `config/aws.ini` | 2 | aws-access-token |", checks)
        self.assertIn("Never add it to `.gitleaks.toml`", checks)
        self.assertEqual(self.job()["stage"], "build")
        self.assertNoSecret(out, err)

    def test_removed_secret_passes_the_next_round_before_it_is_pushed(self):
        # The builder planted it, the pre-push scan refused it, the builder rewrote its unpushed commits: clean.
        self.make_job(stage="build")
        self.plant()
        (self.d / "build.md").write_text("STATUS: READY\n\n## Summary\n- settings\n")
        code, _, err = self.cmd("advance", JOB, "gate")
        self.assertEqual(code, 1)
        self.assertIn("nothing was pushed", err)
        self.assertEqual(run(self.origin, "git", "branch", "--list", BRANCH), "")
        report = (self.d / "secret-scan.md").read_text()
        self.assertIn("git reset --soft origin/main", report)
        self.assertNoSecret(err)
        run(self.wt, "git", "reset", "-q", "--soft", "origin/main")
        (self.wt / "config" / "aws.ini").write_text('[default]\naws_access_key_id = "${AWS_ACCESS_KEY_ID}"\n')
        run(self.wt, "git", "add", "-A")
        run(self.wt, "git", "commit", "-q", "-m", "Read the AWS key from the environment")
        code, out, err = self.cmd("advance", JOB, "gate")
        self.assertEqual(code, 0, err)
        self.assertEqual(run(self.origin, "git", "rev-parse", BRANCH), run(self.wt, "git", "rev-parse", "HEAD"))
        code, out, err = self.cmd("gate", JOB)
        self.assertIn("gate PASS", out)
        self.assertIn("gitleaks: no secrets", (self.d / "round-1" / "checks.md").read_text())

    def test_secret_only_in_pushed_history_goes_to_the_owner(self):
        self.make_job()
        self.plant()
        self.commit("config/aws.ini", '[default]\nregion = "eu-west-1"\n', "Drop the key")
        self.push()
        code, out, err = self.cmd("gate", JOB)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.job()["stage"], "needs-human")
        decision = (self.d / "decision.md").read_text()
        self.assertTrue(decision.startswith("ESCALATE"))
        self.assertIn("Rotate", decision)
        self.assertIn("no (history only)", (self.d / "round-1" / "checks.md").read_text())
        self.assertNoSecret(out, err)

    def test_clean_branch_passes(self):
        self.make_job()
        self.commit("app.txt", "title: app\ntheme: dark\n", "Dark theme")
        self.push()
        code, out, err = self.cmd("gate", JOB)
        self.assertIn("gate PASS → qa", out)
        self.assertNotIn("secret_allowlist", self.job())

    def test_secret_already_on_the_base_is_not_the_jobs(self):
        (self.repo / "legacy.ini").write_text(f"key = {self.key}\n")
        run(self.repo, "git", "add", "legacy.ini")
        run(self.repo, "git", "commit", "-q", "-m", "Old")
        run(self.repo, "git", "push", "-q", "origin", "main")
        self.make_job()
        self.commit("app.txt", "title: app\ntheme: dark\n", "Dark theme")
        self.push()
        code, out, err = self.cmd("gate", JOB)
        self.assertIn("gate PASS", out)


class Allowlist(Repos):
    def test_the_jobs_own_ignore_file_goes_to_security_and_the_owner(self):
        self.make_job()
        self.commit("app.txt", "title: app\ntheme: dark\n", "Dark theme")
        self.commit(".gitleaksignore", "abc:config/aws.ini:aws-access-token:2\n", "Ignore a finding")
        self.push()
        code, out, err = self.cmd("gate", JOB)
        self.assertIn("gate PASS", out)
        job = self.job()
        self.assertEqual(job["secret_allowlist"], [".gitleaksignore changed"])
        self.assertIn("security", job["reviewers"])
        checks = (self.d / "round-1" / "checks.md").read_text()
        self.assertIn("## Secret allowlist changed by this job", checks)
        # The approver recommends; finish escalates anyway.
        job["stage"] = "approve"
        factory.write_job(job)
        (self.d / "decision.md").write_text("RECOMMEND\n\n## Summary\n- fine\n\n## For you\nN/A\n")
        code, out, err = self.cmd("finish", JOB)
        self.assertEqual(code, 0, err)
        self.assertIn("ESCALATE → needs-human", out)
        self.assertIn("secret scan's allowlist", (self.d / "decision.md").read_text())

    def test_inline_allow_comment_is_flagged(self):
        self.make_job()
        self.commit("app.txt", "title: app\ntheme: dark  # gitleaks:allow\n", "Dark theme")
        self.push()
        self.cmd("gate", JOB)
        self.assertEqual(self.job()["secret_allowlist"], ["app.txt: adds a `gitleaks:allow` comment"])

    @unittest.skipUnless(REAL, "needs the real gitleaks (FACTORY_TEST_GITLEAKS or gitleaks on PATH)")
    def test_branch_cannot_silence_its_own_finding(self):
        self.make_job()
        self.plant()
        sha = run(self.wt, "git", "rev-parse", "HEAD")
        self.commit(".gitleaksignore", f"{sha}:config/aws.ini:aws-access-token:2\n", "Ignore it")
        self.commit(".gitleaks.toml", '[extend]\nuseDefault = true\n[allowlist]\npaths = ["config/.*"]\n', "Allow")
        self.commit("more.ini", f'key = "{fake_key()}"  # gitleaks:allow\n', "Inline allow")
        self.push()
        code, out, err = self.cmd("gate", JOB)
        checks = (self.d / "round-1" / "checks.md").read_text()
        self.assertIn("found 2 secret(s)", checks)
        self.assertIn("`config/aws.ini`", checks)
        self.assertIn("`more.ini`", checks)
        self.assertEqual(len(self.job()["secret_allowlist"]), 3)
        self.assertNoSecret(out, err)

    @unittest.skipUnless(REAL, "needs the real gitleaks (FACTORY_TEST_GITLEAKS or gitleaks on PATH)")
    def test_the_bases_ignore_file_applies(self):
        self.make_job()
        self.plant()
        sha = run(self.wt, "git", "rev-parse", "HEAD")
        (self.repo / ".gitleaksignore").write_text(f"{sha}:config/aws.ini:aws-access-token:2\n")
        run(self.repo, "git", "add", ".gitleaksignore")
        run(self.repo, "git", "commit", "-q", "-m", "Known test key")
        run(self.repo, "git", "push", "-q", "origin", "main")
        run(self.wt, "git", "merge", "-q", "--no-edit", "origin/main")
        self.push()
        code, out, err = self.cmd("gate", JOB)
        self.assertIn("gate PASS", out)


class Missing(Repos):
    def setUp(self):
        super().setUp()
        (self.repo / ".factory" / "config.json").write_text(
            json.dumps({"gate": {"gitleaks_bin": str(Path(self.tmp.name) / "no-such-gitleaks")}}))

    def test_missing_gitleaks_fails_the_gate_with_a_clear_warning(self):
        self.make_job()
        self.commit("app.txt", "title: app\ntheme: dark\n", "Dark theme")
        self.push()
        code, out, err = self.cmd("gate", JOB)
        self.assertIn("WARNING: gitleaks is not installed", err)
        self.assertIn("gate FAIL", out)
        self.assertIn("secret_scan\": false", (self.d / "round-1" / "checks.md").read_text())

    def test_missing_gitleaks_refuses_the_push(self):
        self.make_job(stage="build")
        self.commit("app.txt", "title: app\ntheme: dark\n", "Dark theme")
        (self.d / "build.md").write_text("STATUS: READY\n")
        code, _, err = self.cmd("advance", JOB, "gate")
        self.assertEqual(code, 1)
        self.assertIn("gitleaks is not installed", err)

    def test_secret_scan_off(self):
        (self.repo / ".factory" / "config.json").write_text(json.dumps({"gate": {"secret_scan": False}}))
        self.make_job()
        self.plant()
        self.push()
        code, out, err = self.cmd("gate", JOB)
        self.assertIn("gate PASS", out)
        self.assertIn("Off (`gate.secret_scan: false`)", (self.d / "round-1" / "checks.md").read_text())


class StubScan(PlantedSecret):
    """The same planted-secret tests with the stub, so they run on a machine without gitleaks too."""

    use_real = False


class Config(unittest.TestCase):
    def test_defaults(self):
        cfg = json.loads((SCRIPT.parents[1] / "templates" / "config.json").read_text())
        self.assertEqual(cfg["gate"], {"secret_scan": True, "gitleaks_bin": "gitleaks"})
        self.assertEqual(factory.gate_cfg({}), {"secret_scan": True, "gitleaks_bin": "gitleaks"})
        self.assertFalse(factory.gate_cfg({"gate": {"secret_scan": False}})["secret_scan"])


class CopilotAllowlist(unittest.TestCase):
    def argv(self, env):
        data = {"id": JOB, "worktree": "/nonexistent", "models": {"builder": "opus"}, "reviewers": {}}
        with TemporaryDirectory() as t, mock.patch.object(factory, "REPO", Path(t)), \
                mock.patch.dict(os.environ, env, clear=False):
            if "FACTORY_COPILOT_ALLOW_TOOLS" not in env:
                os.environ.pop("FACTORY_COPILOT_ALLOW_TOOLS", None)
            return factory.copilot_argv(data, "builder", "go", {"copilot": {}})

    def test_no_list_keeps_allow_all(self):
        argv = self.argv({})
        self.assertIn("--allow-all-tools", argv)
        self.assertNotIn("--allow-tool", argv)

    def test_list_replaces_allow_all(self):
        with TemporaryDirectory() as t:
            f = Path(t) / "allow.txt"
            f.write_text("# python-uv\nwrite\nread\nshell(uv:*)\nshell(git:*)\n")
            argv = self.argv({"FACTORY_COPILOT_ALLOW_TOOLS": str(f)})
        self.assertNotIn("--allow-all-tools", argv)
        allowed = [argv[i + 1] for i, a in enumerate(argv) if a == "--allow-tool"]
        self.assertEqual(allowed, ["write", "read", "shell(uv:*)", "shell(git:*)"])
        denied = [argv[i + 1] for i, a in enumerate(argv) if a == "--deny-tool"]
        self.assertIn("shell(git push)", denied)  # the deny rules stay, and win

    def test_bad_pattern_refused(self):
        with TemporaryDirectory() as t:
            f = Path(t) / "allow.txt"
            f.write_text("shell(uv:*)\n--allow-all-tools\n")
            with self.assertRaises(factory.Refused):
                self.argv({"FACTORY_COPILOT_ALLOW_TOOLS": str(f)})


if __name__ == "__main__":
    unittest.main()
