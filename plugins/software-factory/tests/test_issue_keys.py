"""Jira issue keys and feature sub-tasks in factory.py (0.10.0): the branch, commit subjects and PR title with and
without a key, the key from FACTORY_ISSUE_KEY or `create --issue-key`, the feature's sub-tasks, qa.md's
`## Feature sub-tasks` section and its check, and the optional status fields `issue_key` and `subtasks_done`.

Tests that touch git build their own repos in a temporary folder (a bare `origin`, the main checkout, the job's
worktree) with a stub `gh` first on PATH that logs its arguments; nothing reaches a real remote, and
FACTORY_PUBLISH_DRY_RUN=1.

Run: python3 -m unittest discover -s plugins/software-factory/tests
"""

import importlib.util
import io
import json
import os
import re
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

FEATURE = """---
title: Board view
status: ready
component: ui
---

## What
A board.

## Why
To see the jobs.

## Done when
- Columns per stage
- [ ] Cards show the job's round
  and its sub-tasks
  - nested detail joins its parent
- Filters by repo

```
- not a bullet: inside a fence
```

## Notes
- not a sub-task
"""

SPEC = """# Board view

## Requirements
1. One column per stage.
2. Cards show the round and the sub-tasks.
3. A repo filter.

## Acceptance criteria
1. [R1] The board has one column per stage
2. [R2] A card shows the round
3. [R2] A card shows the sub-task count
4. [R3] The repo filter narrows the cards

## Coverage
- D1: criteria 1
- D2: criteria 2, 3
- D3: criteria 4

## Spec changes
None.
"""

QA = """QA: {verdict}

## Summary
- checked

## Acceptance criteria
1. [x] The board has one column per stage — `npm test board` exit 0
2. [x] A card shows the round — Playwright: round-1/qa-2.png
3. [{c3}] A card shows the sub-task count — Playwright: {e3}
4. [x] The repo filter narrows the cards — Playwright: round-1/qa-4.png

## Feature sub-tasks
{subs}

## Failures
None.
"""

SUBS_OK = """1. [x] Columns per stage — criterion 1
2. [x] Cards show the job's round and its sub-tasks — criteria 2, 3
3. [x] Filters by repo — criterion 4"""


def qa(verdict="PASS", c3="x", subs=SUBS_OK):
    e3 = "3/5 shown" if c3 == "x" else "expected 3/5, got nothing"
    return QA.format(verdict=verdict, c3=c3, e3=e3, subs=subs)


class Names(unittest.TestCase):
    def test_branch_with_and_without_a_key(self):
        self.assertEqual(factory.job_branch("014-board-view"), "factory/014-board-view")
        b = factory.job_branch("014-board-view", "PMAP-123")
        self.assertEqual(b, "factory/014-PMAP-123-board-view")
        # portfolio-map's status reader and the runners match factory/NNN-*
        self.assertTrue(b.startswith("factory/014-"))
        self.assertRegex(b, r"^factory/\d{3}-")

    def test_subject_and_title(self):
        data = {"issue_key": "PMAP-12", "title": "Board view"}
        self.assertEqual(factory.subject(data, "Add the board"), "PMAP-12: Add the board")
        self.assertEqual(factory.subject(data, "PMAP-12: Add the board"), "PMAP-12: Add the board")
        self.assertEqual(factory.pr_title(data), "PMAP-12 Board view")
        plain = {"issue_key": None, "title": "Board view"}
        self.assertEqual(factory.subject(plain, "Add the board"), "Add the board")
        self.assertEqual(factory.pr_title(plain), "Board view")
        self.assertEqual(factory.subject(None, "x"), "x")

    def test_key_shape(self):
        for good in ("PMAP-12", "AB-1", "A1_B-999999"):
            self.assertEqual(factory.issue_key(good), good)
        for bad in ("pmap-12", "PMAP-0", "PMAP12", "P-1", "PMAP-12; rm -rf /", "", None, "TOOLONGKEY1-2"):
            self.assertIsNone(factory.issue_key(bad), bad)

    def test_from_env(self):
        env = {"FACTORY_ISSUE_KEY": "PMAP-12", "FACTORY_ISSUE_URL": "https://example.atlassian.net/browse/PMAP-12",
               "FACTORY_ISSUE_SUBTASKS": "PMAP-13,,PMAP-15"}
        self.assertEqual(factory.issue_from_env("014-board", env), {
            "key": "PMAP-12", "url": "https://example.atlassian.net/browse/PMAP-12",
            "subtasks": ["PMAP-13", None, "PMAP-15"]})
        # limited to one feature
        self.assertIsNone(factory.issue_from_env("015-other", {**env, "FACTORY_ISSUE_FEATURE": "014"}))
        self.assertEqual(factory.issue_from_env("014-board", {**env, "FACTORY_ISSUE_FEATURE": "14"})["key"], "PMAP-12")
        # a URL for another issue, or not https, is dropped; the key stays
        self.assertIsNone(factory.issue_from_env(
            "014-board", {**env, "FACTORY_ISSUE_URL": "https://example.atlassian.net/browse/PMAP-1"})["url"])
        self.assertIsNone(factory.issue_from_env(
            "014-board", {**env, "FACTORY_ISSUE_URL": "javascript:alert(1)//browse/PMAP-12"})["url"])
        self.assertIsNone(factory.issue_from_env("014-board", {}))
        self.assertIsNone(factory.issue_from_env("014-board", {"FACTORY_ISSUE_KEY": ""}))
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertIsNone(factory.issue_from_env("014-board", {"FACTORY_ISSUE_KEY": "not a key"}))
        self.assertIn("is not an issue key", err.getvalue())


class FeatureSubtasks(unittest.TestCase):
    def test_done_when_bullets(self):
        self.assertEqual(factory.feature_subtasks(FEATURE), [
            "Columns per stage",
            "Cards show the job's round and its sub-tasks nested detail joins its parent",
            "Filters by repo",
        ])

    def test_subtasks_list_wins(self):
        text = FEATURE.replace("component: ui\n", "component: ui\nsubtasks:\n  - One\n  - \"Two: with a colon\"\n")
        self.assertEqual(factory.feature_subtasks(text), ["One", "Two: with a colon"])
        flow = FEATURE.replace("component: ui\n", "component: ui\nsubtasks: [A, B]\n")
        self.assertEqual(factory.feature_subtasks(flow), ["A", "B"])

    def test_none(self):
        self.assertEqual(factory.feature_subtasks("---\ntitle: x\n---\n\n## What\nx\n"), [])
        self.assertEqual(factory.feature_subtasks(""), [])

    def test_same_rule_as_portfolio_map(self):
        # portfolio-map's parse.done_when_items: numbered bullets count, a checkbox is stripped, case-insensitive
        text = "## done WHEN\n1. First\n2) [x] Second\n   more\n* Third\n"
        self.assertEqual(factory.feature_subtasks(text), ["First", "Second more", "Third"])


class QaSubtasks(unittest.TestCase):
    subs = ["Columns per stage", "Cards show the job's round and its sub-tasks", "Filters by repo"]

    def problems(self, text):
        return factory.qa_problems(text, SPEC, self.subs)

    def test_good(self):
        self.assertEqual(self.problems(qa()), [])
        self.assertEqual(factory.subtasks_done(qa(), 3), [1, 2, 3])
        # a failed criterion: the sub-task it covers stays open, and QA fails on the criterion alone
        fail = qa("FAIL", c3=" ", subs=SUBS_OK.replace("2. [x]", "2. [ ]"))
        self.assertEqual(self.problems(fail), [])
        self.assertEqual(factory.subtasks_done(fail, 3), [1, 3])
        # a sub-task the spec doesn't cover stays [ ] and doesn't change the verdict
        uncovered = qa(subs=SUBS_OK.replace("3. [x] Filters by repo — criterion 4",
                                            "3. [ ] Filters by repo — not covered: out of scope"))
        self.assertEqual(self.problems(uncovered), [])
        self.assertEqual(factory.subtasks_done(uncovered, 3), [1, 2])

    def test_refused(self):
        no_section = re.sub(r"## Feature sub-tasks\n.*?\n\n", "", qa(), flags=re.S)
        self.assertIn("no ## Feature sub-tasks section", " ".join(self.problems(no_section)))
        skipped = qa(subs="1. [x] Columns per stage — criterion 1\n3. [x] Filters by repo — criterion 4")
        self.assertIn("lists [1, 3]", " ".join(self.problems(skipped)))
        no_box = qa(subs=SUBS_OK.replace("1. [x] ", "1. "))
        self.assertIn("sub-task 1 has no [x] or [ ] box", self.problems(no_box))
        no_cover = qa(subs=SUBS_OK.replace("Columns per stage — criterion 1", "Columns per stage"))
        self.assertIn("sub-task 1 doesn't say which criteria cover it", " ".join(self.problems(no_cover)))
        no_ref = qa(subs=SUBS_OK.replace("— criterion 1", "— looks fine"))
        self.assertIn("sub-task 1 is [x] but names no criterion", " ".join(self.problems(no_ref)))
        unknown = qa(subs=SUBS_OK.replace("criterion 4", "criterion 9"))
        self.assertIn("names criteria 9, which spec.md doesn't have", " ".join(self.problems(unknown)))
        ticked_on_failure = qa("FAIL", c3=" ")
        self.assertIn("sub-task 2 is [x] but criteria 3 are not", " ".join(self.problems(ticked_on_failure)))
        self.assertIsNone(factory.subtasks_done(skipped, 3))
        self.assertIsNone(factory.subtasks_done(no_section, 3))

    def test_not_needed_without_subtasks(self):
        no_section = re.sub(r"## Feature sub-tasks\n.*?\n\n", "", qa(), flags=re.S)
        self.assertEqual(factory.qa_problems(no_section, SPEC, []), [])
        self.assertEqual(factory.qa_problems(no_section, SPEC), [])


class Payload(unittest.TestCase):
    base = {"id": "014-board-view", "feature_path": "docs/features/014-board-view.md", "stage": "qa", "round": 1,
            "round_start": 0, "branch": "factory/014-board-view"}

    def test_without_a_key_nothing_new(self):
        p = factory.status_payload(self.base, 3, None, "2026-11-29T10:00:00Z", None)
        self.assertNotIn("issue_key", p)
        self.assertNotIn("subtasks_done", p)
        self.assertEqual(p["schema"], "factory-status/v1")

    def test_with_a_key_and_subtasks(self):
        data = {**self.base, "issue_key": "PMAP-12", "branch": "factory/014-PMAP-12-board-view"}
        p = factory.status_payload(data, 3, None, "2026-11-29T10:00:00Z", None, {"done": [1, 3], "total": 3})
        self.assertEqual((p["issue_key"], p["subtasks_done"], p["subtasks_total"]), ("PMAP-12", [1, 3], 3))
        self.assertEqual(p["schema"], "factory-status/v1")
        # QA hasn't reported them yet: no subtasks_done
        p = factory.status_payload(data, 3, None, "t", None, {"done": None, "total": 3})
        self.assertNotIn("subtasks_done", p)


GH_STUB = """#!/usr/bin/env bash
python3 -c 'import json, sys; print(json.dumps(sys.argv[1:]))' "$@" >> "$GH_LOG"
case "$1 $2" in
  "repo view") echo "o/r" ;;
  "pr list") echo "" ;;
  "pr create") echo "https://github.com/o/r/pull/7" ;;
esac
exit 0
"""


def run(cwd, *args, check=True):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if check and r.returncode:
        raise AssertionError(f"{' '.join(args)}: {r.stderr or r.stdout}")
    return r.stdout.strip()


class OnARepo(unittest.TestCase):
    """A bare origin and the main checkout with one ready feature on main; a stub gh."""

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
               "XDG_CACHE_HOME": str(t / "cache"), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
               "FACTORY_PUBLISH_DRY_RUN": "1", "GIT_AUTHOR_NAME": "Owner", "GIT_AUTHOR_EMAIL": "owner@example.invalid",
               "GIT_COMMITTER_NAME": "Owner", "GIT_COMMITTER_EMAIL": "owner@example.invalid"}
        for k in ("FACTORY_ISSUE_KEY", "FACTORY_ISSUE_URL", "FACTORY_ISSUE_FEATURE", "FACTORY_ISSUE_SUBTASKS"):
            env[k] = ""
        patch_env = mock.patch.dict(os.environ, env)
        patch_env.start()
        self.addCleanup(patch_env.stop)
        origin = t / "origin.git"
        run(t, "git", "init", "-q", "--bare", "-b", "main", str(origin))
        self.repo = t / "repo"
        run(t, "git", "clone", "-q", str(origin), str(self.repo))
        run(self.repo, "git", "checkout", "-q", "-b", "main")
        (self.repo / ".factory").mkdir()
        (self.repo / ".factory" / "checks.sh").write_text("#!/usr/bin/env bash\ntrue\n")
        (self.repo / ".factory" / ".gitignore").write_text("jobs/\n")
        (self.repo / "docs" / "features").mkdir(parents=True)
        (self.repo / "docs" / "features" / "014-board-view.md").write_text(FEATURE)
        (self.repo / "app.txt").write_text("app\n")
        run(self.repo, "git", "add", ".")
        run(self.repo, "git", "commit", "-q", "-m", "Start")
        run(self.repo, "git", "push", "-q", "-u", "origin", "main")
        patch_repo = mock.patch.object(factory, "REPO", self.repo)
        patch_repo.start()
        self.addCleanup(patch_repo.stop)
        self.d = self.repo / ".factory" / "jobs" / "014-board-view"

    def cmd(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = factory.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def job(self):
        return json.loads((self.d / "job.json").read_text())

    def accept_and_build(self):
        (self.d / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: ui\n\n## Scope\n- the board\n")
        self.assertEqual(self.cmd("advance", "14", "spec")[0], 0)
        (self.d / "spec.md").write_text(SPEC)
        self.assertEqual(self.cmd("advance", "14", "build")[0], 0)
        wt = self.job()["worktree"]
        (Path(wt) / "app.txt").write_text("board\n")
        run(wt, "git", "add", "app.txt")
        run(wt, "git", "commit", "-q", "-m", factory.subject(self.job(), "Add the board"))
        (self.d / "build.md").write_text("STATUS: READY\n\n## Summary\n- built\n")
        code, out, err = self.cmd("advance", "14", "gate")
        self.assertEqual(code, 0, out + err)
        return wt

    def gh_calls(self):
        return [json.loads(line) for line in self.gh_log.read_text().splitlines()]

    def test_without_a_key(self):
        code, out, _ = self.cmd("create", "14")
        self.assertEqual((code, out.strip()), (0, "014-board-view"))
        j = self.job()
        self.assertEqual((j["branch"], j["issue_key"]), ("factory/014-board-view", None))
        self.accept_and_build()
        create = next(c for c in self.gh_calls() if c[:2] == ["pr", "create"])
        self.assertEqual(create[create.index("--title") + 1], "Board view")
        self.assertNotIn("Jira", create[create.index("--body") + 1])
        _, out, _ = self.cmd("prompt", "14", "builder")
        self.assertNotIn("Issue:", out)

    def test_key_from_the_environment(self):
        with mock.patch.dict(os.environ, {"FACTORY_ISSUE_KEY": "PMAP-12", "FACTORY_ISSUE_FEATURE": "014",
                                          "FACTORY_ISSUE_URL": "https://example.atlassian.net/browse/PMAP-12",
                                          "FACTORY_ISSUE_SUBTASKS": "PMAP-13,PMAP-14"}):
            code, out, err = self.cmd("create", "014-board-view")
        self.assertEqual((code, out.strip()), (0, "014-board-view"))
        self.assertIn("issue PMAP-12, branch factory/014-PMAP-12-board-view", err)
        j = self.job()
        self.assertEqual((j["branch"], j["issue_key"], j["issue_subtasks"]),
                         ("factory/014-PMAP-12-board-view", "PMAP-12", ["PMAP-13", "PMAP-14"]))
        wt = self.accept_and_build()
        # the branch on origin carries the key and still matches factory/NNN-*
        self.assertEqual(run(wt, "git", "ls-remote", "--heads", "origin", "factory/014-*").split()[-1],
                         "refs/heads/factory/014-PMAP-12-board-view")
        self.assertEqual(run(wt, "git", "log", "-1", "--format=%s"), "PMAP-12: Add the board")
        create = next(c for c in self.gh_calls() if c[:2] == ["pr", "create"])
        self.assertEqual(create[create.index("--title") + 1], "PMAP-12 Board view")
        self.assertEqual(create[create.index("--head") + 1], "factory/014-PMAP-12-board-view")
        body = create[create.index("--body") + 1]
        self.assertIn("Jira: [PMAP-12](https://example.atlassian.net/browse/PMAP-12)", body)
        self.assertIn("1. [PMAP-13](https://example.atlassian.net/browse/PMAP-13): Columns per stage", body)
        self.assertIn("3. not in Jira: Filters by repo", body)
        for role, has in (("builder", True), ("resolver", True), ("insights", True), ("qa", False),
                          ("reviewer", False), ("intake", False)):
            _, out, _ = self.cmd("prompt", "14", role)
            self.assertEqual("Issue: PMAP-12." in out, has, role)
        _, out, _ = self.cmd("prompt", "14", "qa")
        self.assertIn("Feature sub-tasks (from feature.md", out)
        self.assertIn("2. Cards show the job's round and its sub-tasks nested detail joins its parent", out)

    def test_key_from_the_flag_without_a_url(self):
        code, _, _ = self.cmd("create", "14", "--issue-key", "PMAP-7")
        self.assertEqual(code, 0)
        self.assertEqual(self.job()["branch"], "factory/014-PMAP-7-board-view")
        self.accept_and_build()
        create = next(c for c in self.gh_calls() if c[:2] == ["pr", "create"])
        body = create[create.index("--body") + 1]
        self.assertIn("Jira: PMAP-7\n", body)
        self.assertNotIn("](", body.split("## Scope")[0].split("from [")[1].split(")", 1)[1])

    def test_bad_flag(self):
        code, _, err = self.cmd("create", "14", "--issue-key", "nope")
        self.assertEqual(code, 1)
        self.assertIn("is not an issue key", err)
        code, _, err = self.cmd("create", "14", "--colour", "red")
        self.assertEqual(code, 1)

    def test_env_key_for_another_feature_is_ignored(self):
        with mock.patch.dict(os.environ, {"FACTORY_ISSUE_KEY": "PMAP-12", "FACTORY_ISSUE_FEATURE": "015"}):
            self.cmd("create", "14")
        self.assertEqual(self.job()["branch"], "factory/014-board-view")

    def test_qa_done_publishes_subtasks_done(self):
        with mock.patch.dict(os.environ, {"FACTORY_ISSUE_KEY": "PMAP-12"}):
            self.cmd("create", "14")
        self.accept_and_build()
        code, out, err = self.cmd("gate", "14")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.job()["stage"], "qa")
        rd = self.d / "round-1"
        rd.mkdir(exist_ok=True)
        (rd / "qa.md").write_text(qa(subs=SUBS_OK.replace("3. [x] Filters by repo — criterion 4",
                                                          "3. [ ] Filters by repo — not covered")))
        code, out, err = self.cmd("qa-done", "14")
        self.assertEqual(code, 0, out + err)
        self.assertIn("feature sub-tasks 2/3", out)
        self.assertEqual(self.job()["subtasks_done"], [1, 2])
        payload = json.loads(re.search(r"```json\n(.*?)\n```", err, re.S).group(1))
        self.assertEqual((payload["issue_key"], payload["subtasks_done"], payload["subtasks_total"]),
                         ("PMAP-12", [1, 2], 3))
        self.assertEqual(payload["branch"], "factory/014-PMAP-12-board-view")


if __name__ == "__main__":
    unittest.main()
