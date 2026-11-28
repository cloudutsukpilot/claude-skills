"""The conflict resolver in factory.py: the gate's resolve step, resolve-done, update, and that none of it merges a PR.

Every test that touches git builds its own repos in a temporary folder: a bare `origin`, the main checkout and the
job's worktree, with a stub `gh` first on PATH that logs its arguments. Nothing reaches a real remote.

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
BRANCH = f"factory/{JOB}"
BASE_TEXT = "title: app\ntheme: light\nfooter: plain\n"
CHECKS = """#!/usr/bin/env bash
# The gate of the test repos: fails on a BROKEN file or a leftover conflict marker.
set -e
test ! -e BROKEN
! grep -rqE '^(<<<<<<<|>>>>>>>)' --exclude-dir=.git .
"""
GH_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$(printf '%q ' "$@")" >> "$GH_LOG"
case "$1 $2" in
  "repo view") echo "o/r" ;;
  "pr list") echo "" ;;
esac
exit 0
"""
SPEC = "# Dark mode\n\n## Acceptance criteria\n1. The theme is dark\n"

RESOLVED_MD = """RESOLVE: RESOLVED
CONFIDENCE: high

## Summary
- app.txt conflicted on the theme line; the base renamed `theme` to `colour-scheme`
- kept the branch's dark value under the base's new key

## Files
### `app.txt`
- Branch: sets the theme to dark (spec criterion 1)
- Base: renames the key to colour-scheme (PR #7)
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


class Repos(unittest.TestCase):
    """origin (bare), the main checkout (factory.REPO) and the job's worktree, with one job in `stage`."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        bin_dir = t / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(GH_STUB)
        (bin_dir / "gh").chmod(0o755)
        install_clean_gitleaks(bin_dir)
        self.gh_log = t / "gh.log"
        self.gh_log.write_text("")
        env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "GH_LOG": str(self.gh_log),
               "XDG_CACHE_HOME": str(t / "cache"),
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
        (self.repo / ".factory").mkdir()
        (self.repo / ".factory" / "checks.sh").write_text(CHECKS)
        (self.repo / ".factory" / ".gitignore").write_text("jobs/\n")
        (self.repo / "app.txt").write_text(BASE_TEXT)
        (self.repo / "notes.txt").write_text("one\n")
        run(self.repo, "git", "add", ".")
        run(self.repo, "git", "commit", "-q", "-m", "Start")
        run(self.repo, "git", "push", "-q", "-u", "origin", "main")
        patch_repo = mock.patch.object(factory, "REPO", self.repo)
        patch_repo.start()
        self.addCleanup(patch_repo.stop)
        self.d = self.repo / ".factory" / "jobs" / JOB
        self.d.mkdir(parents=True)
        (self.d / "spec.md").write_text(SPEC)
        (self.d / "feature.md").write_text("---\ntitle: Dark mode\nstatus: ready\n---\n")
        self.wt = factory.worktree_root() / JOB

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

    def commit(self, cwd, path, text, msg):
        (Path(cwd) / path).write_text(text)
        run(cwd, "git", "add", path)
        run(cwd, "git", "commit", "-q", "-m", msg)

    def build_branch(self, text="title: app\ntheme: dark\nfooter: plain\n"):
        """The builder's commit on the job's branch, pushed as advance build → gate would."""
        self.commit(self.wt, "app.txt", text, "Dark theme")
        run(self.wt, "git", "push", "-q", "origin", f"{BRANCH}:{BRANCH}")

    def move_base(self, text="title: app\ncolour-scheme: light\nfooter: plain\n", path="app.txt"):
        """Another PR merged on the base after the branch started."""
        self.commit(self.repo, path, text, "Merge pull request #7 from o/rename\n\nRename theme to colour-scheme")
        run(self.repo, "git", "push", "-q", "origin", "main")

    def cmd(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(sys, "stdin", io.StringIO(stdin)):
            code = factory.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def resolver(self, text="title: app\ncolour-scheme: dark\nfooter: plain\n", report=RESOLVED_MD, commit=True):
        """A stub resolver: writes the file, commits the merge factory.py started, writes resolve.md."""
        (self.wt / "app.txt").write_text(text)
        if commit:
            run(self.wt, "git", "add", "app.txt")
            run(self.wt, "git", "commit", "-q", "--no-edit")
        (self.d / "resolve.md").write_text(report)

    def remote_head(self):
        return run(self.origin, "git", "rev-parse", BRANCH)

    def gh_calls(self):
        return [shlex.split(line) for line in self.gh_log.read_text().splitlines() if line.strip()]

    def tearDown(self):
        # Whatever a test did, nothing asked gh to merge.
        for args in self.gh_calls():
            self.assertFalse(factory.merge_call(args), args)


class StateMachine(unittest.TestCase):
    def test_transitions(self):
        self.assertIn("resolve", factory.TRANSITIONS["gate"])
        self.assertEqual(factory.TRANSITIONS["resolve"], {"gate", "needs-human", "rejected"})
        for waiting in ("recommended", "needs-human"):
            self.assertIn("resolve", factory.TRANSITIONS[waiting])
        self.assertEqual(factory.STEPS["resolve"], "resolver")
        self.assertEqual(factory.TIMEOUTS["resolver"], "resolve_timeout_minutes")

    def test_update_goes_back_only_where_it_started(self):
        with TemporaryDirectory() as t, mock.patch.object(factory, "REPO", Path(t)), \
                mock.patch.object(factory, "publish_status"):
            (Path(t) / ".factory" / "jobs" / JOB).mkdir(parents=True)
            data = {"id": JOB, "stage": "resolve", "history": [], "resolving": {"mode": "update",
                                                                                 "return_to": "recommended"}}
            with self.assertRaises(factory.Refused):
                factory.move(dict(data, resolving={"mode": "gate", "return_to": None}), "recommended")
            factory.move(data, "recommended")
            self.assertEqual((data["stage"], data["resolving"]), ("recommended", None))

    def test_config(self):
        cfg = json.loads((SCRIPT.parents[1] / "templates" / "config.json").read_text())
        self.assertEqual(factory.resolve_cfg(cfg), {"enabled": True, "retries": 2})
        self.assertEqual(cfg["models"]["resolver"], "opus")
        self.assertEqual(cfg["recovery"]["resolve_timeout_minutes"], 30)
        self.assertTrue(factory.resolve_enabled({}))
        self.assertFalse(factory.resolve_enabled({"resolve": {"enabled": False}}))

    def test_published_stage(self):
        p = factory.status_payload({"id": JOB, "stage": "resolve", "round": 1}, 3, None, "t", None)
        self.assertEqual((p["stage"], p["outcome"]), ("resolve", None))
        self.assertEqual(factory.commit_state({"stage": "resolve"}), "pending")


class Markers(unittest.TestCase):
    def test_conflict_markers(self):
        self.assertEqual(factory.conflict_markers("a\n<<<<<<< HEAD\nb\n=======\nc\n>>>>>>> main\nd\n"), [2, 6])
        self.assertEqual(factory.conflict_markers("|||||||\n"), [1])
        self.assertEqual(factory.conflict_markers("Heading\n=======\n<<<<<<<<< not one\n"), [])

    MARKED = "a\nb\n<<<<<<< ours\nx\n=======\ny\n>>>>>>> theirs\nc\n<<<<<<< ours\n1\n=======\n2\n>>>>>>> theirs\nd\n"

    def test_within_hunks(self):
        self.assertTrue(factory.within_hunks(self.MARKED, "a\nb\nx\ny\nc\n1 and 2\nd\n"))
        self.assertTrue(factory.within_hunks(self.MARKED, "a\nb\nc\nd\n"))
        self.assertFalse(factory.within_hunks(self.MARKED, "a\nB\nx\nc\n2\nd\n"))   # a line before the hunk
        self.assertFalse(factory.within_hunks(self.MARKED, "a\nb\nx\nd\n"))         # lost the line between hunks
        self.assertFalse(factory.within_hunks(self.MARKED, "a\nb\nx\nc\n2\nd\ne\n"))  # added after the last hunk
        self.assertTrue(factory.within_hunks("same\n", "same\n"))
        self.assertFalse(factory.within_hunks("same\n", "other\n"))

    def test_resolve_report(self):
        self.assertEqual(factory.resolve_problems(RESOLVED_MD, ["app.txt"]), [])
        self.assertIsNone(factory.unsure(RESOLVED_MD))
        self.assertEqual(factory.parse_resolve(RESOLVED_MD)["files"], {"app.txt": "high"})
        self.assertTrue(factory.resolve_problems(RESOLVED_MD, ["app.txt", "other.txt"]))
        self.assertTrue(factory.resolve_problems("Done!\n", ["app.txt"]))
        self.assertTrue(factory.resolve_problems(RESOLVED_MD.replace("- Confidence: high\n", ""), ["app.txt"]))
        self.assertTrue(factory.resolve_problems(RESOLVED_MD.replace("CONFIDENCE: high\n", ""), ["app.txt"]))
        unresolved = "RESOLVE: UNRESOLVED\n\n## Summary\n- the base removed the settings page\n"
        self.assertEqual(factory.resolve_problems(unresolved, ["app.txt"]), [])
        self.assertIn("could not resolve", factory.unsure(unresolved))
        self.assertIn("app.txt", factory.unsure(RESOLVED_MD.replace("- Confidence: high", "- Confidence: low")))
        self.assertTrue(factory.unsure(RESOLVED_MD.replace("CONFIDENCE: high", "CONFIDENCE: low")))


class GateResolve(Repos):
    def start(self):
        self.make_job()
        self.build_branch()
        self.move_base()
        return self.cmd("gate", JOB)

    def test_gate_conflict_starts_the_resolver(self):
        code, out, err = self.start()
        self.assertEqual(code, 0, err)
        self.assertIn("→ resolve", out)
        j = self.job()
        self.assertEqual((j["stage"], j["round"]), ("resolve", 0))  # no round used
        self.assertEqual(j["resolving"]["files"], ["app.txt"])
        self.assertEqual(j["resolving"]["kinds"], {"app.txt": "both modified"})
        self.assertEqual(j["resolving"]["mode"], "gate")
        self.assertTrue(factory.merging(str(self.wt)))  # the merge is started, not committed
        ctx = (self.d / "resolve-context.md").read_text()
        self.assertTrue(ctx.startswith("RESOLVE CONTEXT: 1 conflicted file"))
        self.assertIn("Merge pull request #7", ctx)
        self.assertIn("Dark theme", ctx)
        self.assertIn('"stage": "resolve"', err)  # published (dry run)
        _, line, _ = self.cmd("prompt", JOB, "resolver")
        self.assertIn("Resolve: gate.", line)
        self.assertIn("Port: 5146.", line)

    def test_resolve_done_pushes_and_runs_the_gate_again(self):
        self.start()
        before = self.remote_head()
        self.resolver()
        code, out, err = self.cmd("resolve-done", JOB)
        self.assertEqual(code, 0, err)
        j = self.job()
        self.assertEqual((j["stage"], j["resolving"]), ("gate", None))
        self.assertEqual(j["last_resolve"]["beyond_hunks"], [])
        head = self.remote_head()
        parents = run(self.origin, "git", "rev-list", "--parents", "-n", "1", head).split()[1:]
        self.assertEqual(parents, [before, run(self.origin, "git", "rev-parse", "main")])  # a merge commit, pushed
        run(self.origin, "git", "merge-base", "--is-ancestor", before, head)  # the push only moved forward
        self.assertTrue(any(a[:2] == ["pr", "comment"] for a in self.gh_calls()))
        code, out, err = self.cmd("gate", JOB)
        self.assertEqual(code, 0, err)
        self.assertIn("round 1 gate PASS → qa", out)

    def test_markers_left_are_refused(self):
        self.start()
        self.resolver(text="title: app\n<<<<<<< HEAD\ntheme: dark\n=======\ncolour-scheme: light\n>>>>>>> main\n")
        code, _, err = self.cmd("resolve-done", JOB)
        self.assertEqual((code, self.job()["stage"]), (1, "resolve"))
        self.assertIn("conflict markers remain in app.txt (line 2, 6)", err)

    def test_uncommitted_merge_is_refused(self):
        self.start()
        self.resolver(commit=False)
        code, _, err = self.cmd("resolve-done", JOB)
        self.assertEqual(code, 1)
        self.assertIn("the merge is not committed yet", err)

    def test_report_refusals(self):
        self.start()
        code, _, err = self.cmd("resolve-done", JOB)
        self.assertIn("resolve.md is missing", err)
        (self.d / "resolve.md").write_text(RESOLVED_MD.replace("### `app.txt`", "### `other.txt`"))
        code, _, err = self.cmd("resolve-done", JOB)
        self.assertEqual(code, 1)
        self.assertIn("no `### app.txt` section", err)
        self.assertEqual(self.cmd("update", JOB)[0], 1)  # update is for a waiting job

    def test_a_rebased_branch_is_refused(self):
        self.start()
        run(self.wt, "git", "merge", "--abort")
        run(self.wt, "git", "rebase", "-q", "origin/main", check=False)
        run(self.wt, "git", "checkout", "-q", "--theirs", ".", check=False)
        self.resolver()
        run(self.wt, "git", "-c", "core.editor=true", "rebase", "--continue", check=False)
        code, _, err = self.cmd("resolve-done", JOB)
        self.assertEqual(code, 1)
        self.assertIn("no merge commit", err)

    def test_unresolved_goes_to_needs_human_and_undoes_the_merge(self):
        self.start()
        head, remote = run(self.wt, "git", "rev-parse", "HEAD"), self.remote_head()
        (self.d / "resolve.md").write_text("RESOLVE: UNRESOLVED\n\n## Summary\n- the base removed theming\n")
        code, out, _ = self.cmd("resolve-done", JOB)
        self.assertEqual(code, 0)
        j = self.job()
        self.assertEqual((j["stage"], j["resolving"], j["stalled"]), ("needs-human", None, None))
        self.assertFalse(factory.merging(str(self.wt)))
        self.assertEqual(run(self.wt, "git", "rev-parse", "HEAD"), head)
        self.assertEqual(run(self.wt, "git", "status", "--porcelain"), "")
        self.assertEqual(self.remote_head(), remote)
        decision = (self.d / "decision.md").read_text()
        self.assertTrue(decision.startswith("ESCALATE"))
        self.assertIn("could not resolve", decision)

    def test_low_confidence_keeps_the_attempt_on_a_local_branch(self):
        self.start()
        head = run(self.wt, "git", "rev-parse", "HEAD")
        self.resolver(report=RESOLVED_MD.replace("- Confidence: high", "- Confidence: low"))
        self.cmd("resolve-done", JOB)
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertEqual(run(self.wt, "git", "rev-parse", "HEAD"), head)
        attempt = run(self.repo, "git", "rev-parse", f"factory-resolve/{JOB}")
        self.assertNotEqual(attempt, head)
        self.assertNotIn(f"factory-resolve/{JOB}", run(self.origin, "git", "branch", "--list"))

    def test_checks_fail_retry_then_needs_human(self):
        self.start()
        remote = self.remote_head()
        self.resolver()
        (self.wt / "BROKEN").write_text("x\n")
        run(self.wt, "git", "add", "BROKEN")
        run(self.wt, "git", "commit", "-q", "-m", "Break it")
        for k in (1, 2):
            code, out, _ = self.cmd("resolve-done", JOB)
            self.assertTrue(out.startswith(f"retry {k}/2: checks failed"), out)
            self.assertTrue((self.d / f"resolve-checks-{k}.md").read_text().startswith("CHECKS: FAIL"))
            self.assertEqual(self.job()["stage"], "resolve")
        code, out, _ = self.cmd("resolve-done", JOB)
        self.assertIn("→ needs-human (merge undone)", out)
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertFalse((self.wt / "BROKEN").exists())
        self.assertEqual(self.remote_head(), remote)

    def test_resolver_that_keeps_failing_stalls_and_recovers_through_the_gate(self):
        self.start()
        for _ in range(4):
            out = self.cmd("retry", JOB, "resolver", stdin="API Error: 529 overloaded")[1]
        self.assertTrue(out.startswith("needs-human"), out)
        j = self.job()
        self.assertEqual(j["stalled"]["stage"], "gate")
        self.assertFalse(factory.merging(str(self.wt)))
        self.assertEqual(self.cmd("recover", JOB)[0], 0)
        self.assertEqual(self.job()["stage"], "gate")
        self.cmd("gate", JOB)
        self.assertEqual(self.job()["stage"], "resolve")  # a second resolve in the same round
        run(self.wt, "git", "merge", "--abort")
        factory.write_job({**self.job(), "stage": "gate"})
        _, out, _ = self.cmd("gate", JOB)
        self.assertIn("round 1 gate FAIL → build", out)  # two per round, then the builder gets the conflict
        self.assertIn("conflicts with origin/main in: app.txt", (self.d / "round-1" / "checks.md").read_text())

    def test_resolve_off_keeps_the_old_gate(self):
        (self.repo / ".factory" / "config.json").write_text(json.dumps({"resolve": {"enabled": False}}))
        _, out, _ = self.start()
        self.assertIn("round 1 gate FAIL → build", out)
        self.assertFalse(factory.merging(str(self.wt)))


class Update(Repos):
    def waiting(self, stage="recommended", conflict=True):
        self.make_job(stage="gate")
        self.build_branch()
        if conflict:
            self.move_base()
        else:
            self.move_base(text="more\n", path="notes.txt")
        (self.d / "decision.md").write_text("RECOMMEND\n\n## Summary\n- good\n")
        factory.write_job({**self.job(), "stage": stage, "round": 1, "gate": "PASS",
                           "reviews": {"code": "PASS"}})

    def test_resolution_in_the_hunks_keeps_the_recommendation(self):
        self.waiting()
        code, out, err = self.cmd("update", JOB)
        self.assertEqual(code, 0, err)
        j = self.job()
        self.assertEqual((j["stage"], j["resolving"]["mode"], j["resolving"]["return_to"]),
                         ("resolve", "update", "recommended"))
        self.assertIn("Resolve: update.", self.cmd("prompt", JOB, "resolver")[1])
        self.resolver()
        code, out, err = self.cmd("resolve-done", JOB)
        self.assertEqual(code, 0, err)
        j = self.job()
        self.assertEqual((j["stage"], j["round"], j["resolving"]), ("recommended", 1, None))
        self.assertTrue((self.d / "decision.md").read_text().startswith("RECOMMEND"))  # verdict kept
        self.assertEqual(self.remote_head(), run(self.wt, "git", "rev-parse", "HEAD"))
        self.assertIn('"stage": "done"', err)  # re-published as before

    def test_resolution_beyond_the_hunks_is_reviewed_again(self):
        self.waiting()
        self.cmd("update", JOB)
        self.resolver(text="title: my app\ncolour-scheme: dark\nfooter: plain\n")  # changed a line outside the hunk
        code, out, err = self.cmd("resolve-done", JOB)
        self.assertEqual(code, 0, err)
        j = self.job()
        self.assertEqual((j["stage"], j["round_start"]), ("gate", 1))
        self.assertEqual(j["last_resolve"]["beyond_hunks"], ["app.txt"])
        self.assertIn("beyond the hunks: app.txt", out)

    def test_update_on_needs_human_fails_back_to_needs_human(self):
        self.waiting(stage="needs-human")
        (self.d / "decision.md").write_text("ESCALATE\n\n## For you\n- is the copy right?\n")
        self.cmd("update", JOB)
        (self.d / "resolve.md").write_text("RESOLVE: UNRESOLVED\n\n## Summary\n- contradictory\n")
        self.cmd("resolve-done", JOB)
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertIn("is the copy right?", (self.d / "decision-before-update.md").read_text())

    def test_clean_update_merges_and_stays(self):
        self.waiting(conflict=False)
        (self.wt / "__pycache__").mkdir()  # what the checks leave behind doesn't block an update
        (self.wt / "__pycache__" / "app.pyc").write_text("x")
        before = self.remote_head()
        code, out, err = self.cmd("update", JOB)
        self.assertEqual(code, 0, err)
        self.assertIn("(no conflicts), checks pass, pushed; recommended", out)
        self.assertEqual(self.job()["stage"], "recommended")
        head = self.remote_head()
        self.assertNotEqual(head, before)
        self.assertEqual(len(run(self.origin, "git", "rev-list", "--parents", "-n", "1", head).split()), 3)
        self.assertEqual(self.cmd("update", JOB)[1].split(";")[0], f"{JOB}: already up to date with origin/main")

    def test_clean_update_with_failing_checks_undoes_it(self):
        self.waiting(conflict=False)
        self.move_base(text="x\n", path="BROKEN")
        before = self.remote_head()
        code, out, _ = self.cmd("update", JOB)
        self.assertIn("→ needs-human (merge undone)", out)
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertEqual(self.remote_head(), before)
        self.assertIn("RECOMMEND", (self.d / "decision-before-update.md").read_text())

    def test_a_remote_branch_that_moved_ahead_is_followed(self):
        self.waiting(conflict=False)
        other = Path(self.tmp.name) / "other"
        run(Path(self.tmp.name), "git", "clone", "-q", "-b", BRANCH, str(self.origin), str(other))
        self.commit(other, "extra.txt", "x\n", "A commit on the PR from elsewhere")
        run(other, "git", "push", "-q", "origin", BRANCH)
        self.assertEqual(self.cmd("update", JOB)[0], 0)
        self.assertTrue((self.wt / "extra.txt").exists())

    def test_refusals(self):
        self.make_job(stage="build")
        code, _, err = self.cmd("update", JOB)
        self.assertIn("update is for a PR waiting for the owner", err)
        factory.write_job({**self.job(), "stage": "needs-human", "stalled": {"stage": "build", "step": "builder"}})
        self.assertIn("recover", self.cmd("update", JOB)[2])
        factory.write_job({**self.job(), "stage": "recommended", "stalled": None, "pr": None})
        self.assertIn("has no PR", self.cmd("update", JOB)[2])
        (self.repo / ".factory" / "config.json").write_text(json.dumps({"resolve": {"enabled": False}}))
        factory.write_job({**self.job(), "pr": 12})
        self.assertIn("resolve.enabled is false", self.cmd("update", JOB)[2])


class NeverMergesThePr(Repos):
    def test_no_gh_call_merges_in_any_resolve_flow(self):
        calls = []
        real = factory.subprocess.run

        def spy(args, *a, **kw):
            calls.append([str(x) for x in args])
            return real(args, *a, **kw)

        with mock.patch.object(factory.subprocess, "run", side_effect=spy), \
                mock.patch.dict(os.environ, {"FACTORY_PUBLISH_DRY_RUN": "0"}):
            self.make_job()
            self.build_branch()
            self.move_base()
            self.cmd("gate", JOB)
            self.resolver()
            self.cmd("resolve-done", JOB)
            factory.write_job({**self.job(), "stage": "recommended"})
            self.move_base(text="title: app\ncolour-scheme: light\nfooter: fancy\n")
            self.cmd("update", JOB)
        gh = [c for c in calls if os.path.basename(c[0]) == "gh"]
        self.assertTrue(gh)  # it did talk to GitHub (status, comment) ...
        self.assertFalse([c for c in gh if factory.merge_call(c[1:])])  # ... and never to merge
        git_merges = [c for c in calls if c[:2] == ["git", "merge"]]
        self.assertTrue(all(c[2] in ("--no-ff", "--abort", "-q") for c in git_merges), git_merges)
        pushes = [c for c in calls if "push" in c]
        self.assertTrue(pushes)
        self.assertFalse([c for c in pushes if any(f in c for f in ("-f", "--force", "--force-with-lease"))])


if __name__ == "__main__":
    unittest.main()
