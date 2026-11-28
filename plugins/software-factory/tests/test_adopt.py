"""Adopting a job from its PR: `factory.py update <job>` (and `adopt`) on a checkout with no .factory/jobs/<job>.

A runner that never built the job has only the repo: the job is rebuilt from the PR (its branch, base, feature file
and the factory-status/v1 comment), then updated as usual: merge the base in, the resolver on a conflict, checks,
push, never a merge of the PR.

Each test builds a bare `origin`, a "runner" clone of it (factory.REPO, no job folder) and the PR's branch pushed by
"another machine", with a stub `gh` first on PATH that answers from files and logs its arguments.

Run: python3 -m unittest discover -s plugins/software-factory/tests
"""

import importlib.util
import io
import json
import os
import shlex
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

JOB = "004-dark-mode"
FEATURE = f"docs/features/{JOB}.md"
FEATURE_TEXT = "---\ntitle: Dark mode\nstatus: ready\ncomponent: app\n---\n\n## What\nDark.\n\n## Why\nEyes.\n\n" \
               "## Done when\n- the theme is dark\n"
CHECKS = """#!/usr/bin/env bash
set -e
test ! -e BROKEN
! grep -rqE '^(<<<<<<<|>>>>>>>)' --exclude-dir=.git .
"""
# Answers from files: $GH_DIR/pr-view.json, pr-list.json, comments.jsonl (one {id, body} per line, as --jq prints).
GH_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$(printf '%q ' "$@")" >> "$GH_LOG"
case "$1 $2" in
  "repo view") echo "o/r" ;;
  "pr view") cat "$GH_DIR/pr-view.json" ;;
  "pr list") cat "$GH_DIR/pr-list.json" 2>/dev/null || echo "[]" ;;
  "pr comment") cat > /dev/null ;;
  "api --paginate") cat "$GH_DIR/comments.jsonl" 2>/dev/null ;;
esac
exit 0
"""
RESOLVED_MD = """RESOLVE: RESOLVED
CONFIDENCE: high

## Summary
- kept the branch's dark value under the base's new key

## Files
### `app.txt`
- Branch: dark theme
- Base: renamed the key
- Resolution: `colour-scheme: dark`
- Confidence: high

## Beyond the conflicts
None.

## Checks
- bash .factory/checks.sh: exit 0
"""


def run(cwd, *args, check=True):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if check and r.returncode:
        raise AssertionError(f"{' '.join(args)}: {r.stderr or r.stdout}")
    return r.stdout.strip()


def status_body(**over):
    payload = {"schema": "factory-status/v1", "job": JOB, "feature": "004", "feature_file": FEATURE,
               "branch": f"factory/{JOB}", "stage": "done", "round": 2, "max_rounds": 3,
               "subtasks": {"done": 1, "total": 1}, "outcome": "recommend", "updated": "2026-11-29T10:00:00Z",
               "trace_url": None}
    payload.update(over)
    return (f"{factory.STATUS_MARKER}\n**Software factory** `{JOB}`: done\n\n```json\n"
            f"{json.dumps(payload, indent=2)}\n```\n")


class Adopt(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        bin_dir = t / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(GH_STUB)
        (bin_dir / "gh").chmod(0o755)
        install_clean_gitleaks(bin_dir)
        self.gh_dir = t / "gh"
        self.gh_dir.mkdir()
        self.gh_log = t / "gh.log"
        self.gh_log.write_text("")
        env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "GH_LOG": str(self.gh_log), "GH_DIR": str(self.gh_dir),
               "XDG_CACHE_HOME": str(t / "cache"), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
               "FACTORY_PUBLISH_DRY_RUN": "1", "FACTORY_UPDATE_PR": "",
               "GIT_AUTHOR_NAME": "Owner", "GIT_AUTHOR_EMAIL": "owner@example.invalid",
               "GIT_COMMITTER_NAME": "Owner", "GIT_COMMITTER_EMAIL": "owner@example.invalid"}
        patch_env = mock.patch.dict(os.environ, env)
        patch_env.start()
        self.addCleanup(patch_env.stop)
        self.origin = t / "origin.git"
        run(t, "git", "init", "-q", "--bare", "-b", "main", str(self.origin))
        # The machine that built the job: the base, then the job's branch with its commit, pushed.
        self.builder = t / "builder"
        run(t, "git", "clone", "-q", str(self.origin), str(self.builder))
        run(self.builder, "git", "checkout", "-q", "-b", "main")
        (self.builder / ".factory").mkdir()
        (self.builder / ".factory" / "checks.sh").write_text(CHECKS)
        (self.builder / ".factory" / ".gitignore").write_text("jobs/\n")
        (self.builder / "docs" / "features").mkdir(parents=True)
        (self.builder / FEATURE).write_text(FEATURE_TEXT)
        (self.builder / "app.txt").write_text("title: app\ntheme: light\nfooter: plain\n")
        (self.builder / "notes.txt").write_text("one\n")
        run(self.builder, "git", "add", ".")
        run(self.builder, "git", "commit", "-q", "-m", "Start")
        run(self.builder, "git", "push", "-q", "-u", "origin", "main")
        self.set_branch(f"factory/{JOB}")
        # The runner: a fresh clone of the default branch, no .factory/jobs/.
        self.repo = t / "runner"
        run(t, "git", "clone", "-q", "-b", "main", str(self.origin), str(self.repo))
        patch_repo = mock.patch.object(factory, "REPO", self.repo)
        patch_repo.start()
        self.addCleanup(patch_repo.stop)
        self.pr_view()
        self.comments(status_body())

    def set_branch(self, branch, text="title: app\ntheme: dark\nfooter: plain\n"):
        self.branch = branch
        run(self.builder, "git", "checkout", "-q", "-b", branch, "main")
        (self.builder / "app.txt").write_text(text)
        run(self.builder, "git", "commit", "-qam", "Dark theme")
        run(self.builder, "git", "push", "-q", "origin", f"{branch}:{branch}")
        run(self.builder, "git", "checkout", "-q", "main")

    def move_base(self, text="title: app\ncolour-scheme: light\nfooter: plain\n", path="app.txt"):
        (self.builder / path).write_text(text)
        run(self.builder, "git", "add", path)
        run(self.builder, "git", "commit", "-q", "-m", "Merge pull request #7 from o/rename")
        run(self.builder, "git", "push", "-q", "origin", "main")

    def pr_view(self, **over):
        view = {"number": 12, "url": "https://github.com/o/r/pull/12", "state": "OPEN", "isDraft": False,
                "headRefName": self.branch, "baseRefName": "main", "isCrossRepository": False,
                "title": "Dark mode", "body": "Built by the software factory.", "files": [{"path": "app.txt"}]}
        view.update(over)
        (self.gh_dir / "pr-view.json").write_text(json.dumps(view))

    def comments(self, *bodies):
        (self.gh_dir / "comments.jsonl").write_text(
            "".join(json.dumps({"id": i + 1, "body": b}) + "\n" for i, b in enumerate(bodies)))

    def cmd(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(sys, "stdin", io.StringIO("")):
            code = factory.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def job(self, job=JOB):
        return json.loads((self.repo / ".factory" / "jobs" / job / "job.json").read_text())

    def remote_head(self):
        return run(self.origin, "git", "rev-parse", self.branch)

    def gh_calls(self):
        return [shlex.split(line) for line in self.gh_log.read_text().splitlines() if line.strip()]

    def tearDown(self):
        for args in self.gh_calls():
            self.assertFalse(factory.merge_call(args), args)

    # ------------------------------------------------------------ the update flows

    def test_conflicting_update_adopts_then_resolves_back_to_recommended(self):
        self.move_base()
        before = self.remote_head()
        code, out, err = self.cmd("update", JOB, "--pr", "12")
        self.assertEqual(code, 0, err)
        self.assertIn("adopted from PR #12", err)
        self.assertIn("→ resolve", out)
        data = self.job()
        self.assertEqual((data["stage"], data["branch"], data["base"], data["pr"], data["feature_path"]),
                         ("resolve", f"factory/{JOB}", "main", 12, FEATURE))
        self.assertEqual(data["resolving"]["return_to"], "recommended")
        self.assertEqual((data["round"], data["round_start"]), (2, 0))
        d = self.repo / ".factory" / "jobs" / JOB
        self.assertIn("Dark mode", (d / "feature.md").read_text())
        self.assertIn("ADOPTED: PR #12", (d / "adopted.md").read_text())
        self.assertIn("Adopted from PR #12", (d / "resolve-context.md").read_text())
        self.assertIn("Adopted: from PR #12", self.cmd("prompt", JOB, "resolver")[1])
        # The resolver (stubbed): resolve the file and commit the merge factory.py started.
        wt = Path(data["worktree"])
        (wt / "app.txt").write_text("title: app\ncolour-scheme: dark\nfooter: plain\n")
        run(wt, "git", "add", "app.txt")
        run(wt, "git", "commit", "-q", "--no-edit")
        (d / "resolve.md").write_text(RESOLVED_MD)
        code, out, err = self.cmd("resolve-done", JOB)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.job()["stage"], "recommended")
        after = self.remote_head()
        self.assertNotEqual(before, after)
        # A normal push: the old head is an ancestor of the new one.
        self.assertEqual(subprocess.run(["git", "merge-base", "--is-ancestor", before, after],
                                        cwd=self.origin).returncode, 0)
        self.assertIn("publish (dry run) PR #12", err)
        published = err.split("```json\n")[-1].split("\n```")[0]
        self.assertEqual(json.loads(published)["subtasks"], {"done": 1, "total": 1})

    def test_resolution_beyond_the_hunks_goes_to_the_owner(self):
        self.move_base()
        self.cmd("update", JOB, "--pr", "12")
        data = self.job()
        wt, d = Path(data["worktree"]), self.repo / ".factory" / "jobs" / JOB
        (wt / "app.txt").write_text("title: app\ncolour-scheme: dark\nfooter: plain\n")
        (wt / "notes.txt").write_text("one\ntwo\n")
        run(wt, "git", "add", "app.txt", "notes.txt")
        run(wt, "git", "commit", "-q", "--no-edit")
        (d / "resolve.md").write_text(RESOLVED_MD)
        code, _, err = self.cmd("resolve-done", JOB)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertIn("adopted from PR #12", (d / "decision.md").read_text())

    def test_clean_update_adopts_merges_and_stays(self):
        self.move_base("one\nbase\n", "notes.txt")
        before = self.remote_head()
        code, out, err = self.cmd("update", JOB, "--pr", "12")
        self.assertEqual(code, 0, err)
        self.assertIn("no conflicts", out)
        self.assertEqual(self.job()["stage"], "recommended")
        self.assertNotEqual(self.remote_head(), before)

    def test_up_to_date(self):
        code, out, err = self.cmd("update", JOB, "--pr", "12")
        self.assertEqual(code, 0, err)
        self.assertIn("already up to date", out)

    def test_pr_from_env_and_jira_key_branch(self):
        self.set_branch(f"factory/004-PMAP-12-dark-mode")
        self.pr_view(title="PMAP-12 Dark mode")
        self.comments("unrelated", status_body(branch=self.branch, issue_key="PMAP-12", stage="needs-human",
                                               outcome="escalate"))
        with mock.patch.dict(os.environ, {"FACTORY_UPDATE_PR": "12"}):
            code, _, err = self.cmd("adopt", "4")
        self.assertEqual(code, 0, err)
        data = self.job()
        self.assertEqual((data["id"], data["issue_key"], data["stage"], data["title"]),
                         (JOB, "PMAP-12", "needs-human", "Dark mode"))
        self.assertIn("Issue: PMAP-12.", self.cmd("prompt", JOB, "resolver")[1])

    def test_finds_the_pr_by_branch(self):
        (self.gh_dir / "pr-list.json").write_text(json.dumps([{"number": 9, "headRefName": "feature/x"},
                                                              {"number": 12, "headRefName": self.branch}]))
        code, out, err = self.cmd("adopt", JOB)
        self.assertEqual((code, out.strip()), (0, JOB), err)
        self.assertEqual(self.job()["pr"], 12)

    def test_no_status_comment_uses_the_pr(self):
        self.comments("just a comment")
        self.pr_view(isDraft=True, files=[{"path": "app.txt"}, {"path": FEATURE}])
        code, _, err = self.cmd("adopt", JOB, "--pr", "12")
        self.assertEqual(code, 0, err)
        data = self.job()
        self.assertEqual((data["stage"], data["feature_path"], data["adopted"]["from_status"]),
                         ("needs-human", FEATURE, False))

    # ------------------------------------------------------------ refusals

    def refused(self, *argv):
        code, _, err = self.cmd(*argv)
        self.assertEqual(code, 1, err)
        self.assertFalse((self.repo / ".factory" / "jobs" / JOB / "job.json").exists())
        return err

    def test_not_a_factory_pr(self):
        self.pr_view(headRefName="feature/dark-mode")
        self.assertIn("not a factory pull request", self.refused("update", JOB, "--pr", "12"))

    def test_closed_pr(self):
        self.pr_view(state="MERGED")
        self.assertIn("not open", self.refused("update", JOB, "--pr", "12"))

    def test_fork(self):
        self.pr_view(isCrossRepository=True)
        self.assertIn("fork", self.refused("update", JOB, "--pr", "12"))

    def test_still_running(self):
        self.comments(status_body(stage="build", outcome=None))
        self.assertIn("still running", self.refused("update", JOB, "--pr", "12"))

    def test_rejected(self):
        self.comments(status_body(stage="rejected", outcome="rejected"))
        self.assertIn("rejected", self.refused("update", JOB, "--pr", "12"))

    def test_another_job(self):
        self.assertIn("not a branch of job 005", self.refused("update", "005-other", "--pr", "12"))
        self.assertIn("not 004-light", self.refused("update", "004-light", "--pr", "12"))

    def test_main_checkout_on_the_branch(self):
        run(self.repo, "git", "checkout", "-q", "-b", self.branch)
        self.assertIn("check out main there", self.refused("update", JOB, "--pr", "12"))

    def test_no_open_pr(self):
        self.assertIn("no open pull request", self.refused("update", JOB))

    def test_bad_options(self):
        self.assertEqual(self.cmd("update", JOB, "--pr", "x")[0], 1)
        with mock.patch.dict(os.environ, {"FACTORY_UPDATE_PR": "x"}):
            self.assertIn("not a PR number", self.cmd("update", JOB)[2])

    def test_existing_job_is_not_adopted_again(self):
        self.assertEqual(self.cmd("adopt", JOB, "--pr", "12")[0], 0)
        self.assertIn("already has a job", self.cmd("adopt", JOB, "--pr", "12")[2])
        self.assertIn("not #13", self.cmd("update", JOB, "--pr", "13")[2])


class Parsing(unittest.TestCase):
    def test_branch_job(self):
        self.assertEqual(factory.branch_job("factory/004-dark-mode"), ("004-dark-mode", None))
        self.assertEqual(factory.branch_job("factory/004-PMAP-12-dark-mode"), ("004-dark-mode", "PMAP-12"))
        self.assertIsNone(factory.branch_job("feature/004-dark-mode"))
        self.assertIsNone(factory.branch_job("factory/4-dark"))

    def test_adopted_stage(self):
        self.assertEqual(factory.adopted_stage(None, False)[0], "recommended")
        self.assertEqual(factory.adopted_stage(None, True)[0], "needs-human")
        self.assertEqual(factory.adopted_stage({"stage": "done", "outcome": "recommend"}, True)[0], "recommended")
        self.assertEqual(factory.adopted_stage({"stage": "needs-human", "outcome": "escalate"}, False)[0],
                         "needs-human")
        for stage in ("gate", "resolve", "approver"):
            with self.assertRaises(factory.Refused):
                factory.adopted_stage({"stage": stage, "outcome": None}, False)

    def test_status_from_comments(self):
        self.assertIsNone(factory.status_from_comments([{"body": "hi"}]))
        self.assertIsNone(factory.status_from_comments([{"body": factory.STATUS_MARKER + "\n```json\n{]\n```"}]))
        self.assertEqual(factory.status_from_comments([{"body": status_body()}])["job"], JOB)


if __name__ == "__main__":
    unittest.main()
