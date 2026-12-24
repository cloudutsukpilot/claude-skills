"""Tasks in epic/ (portfolio-map's portfolio-epic/v1, homelab-gitops ADR 0129): discovery, readiness, the phase's
coding tool, and closing a task with a `factory` comment in the job's branch.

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

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "factory.py"
spec = importlib.util.spec_from_file_location("factory_epic", SCRIPT)
factory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(factory)

PROJECT = """schema: portfolio/v2
name: demo
type: app
agent: claude
components:
  - id: backend
    name: Backend
  - id: ui
    name: UI
"""

EPIC = """---
schema: portfolio-epic/v1
title: demo
summary: A demo repo.
status: in-progress
owner: SakharamS
reporter: SakharamS
created: 2026-11-20
updated: 2026-11-29
---

## Description
The demo.

## Progress

<!-- epic:progress begin -->
| Phase | Status | PRs | What is left |
|---|---|---|---|
| [10. Board](10-board/PHASE.md) | To do | — | Everything |
| [20. Jira \\| mirror](20-jira/PHASE.md) | To do | demo#4 | — |
<!-- epic:progress end -->
"""


def phase(title, agent=None):
    return (f"---\ntitle: {title}\nsummary: The {title.lower()}.\nstatus: todo\nreporter: SakharamS\n"
            + (f"agent: {agent}\n" if agent else "")
            + "created: 2026-11-20\nupdated: 2026-11-20\n---\n\n## Description\n- It.\n\n## Done when\n- [ ] Done\n")


def task(title, status="todo", ready=True, extra="", comments=""):
    return (f"---\ntitle: \"{title}\"\nstatus: {status}\n" + ("ready: true\n" if ready else "")
            + f"priority: high\ncomponent: backend\nreporter: SakharamS\n{extra}created: 2026-11-20\n"
            "updated: 2026-11-20\n---\n\n## What\nA board.\n\n## Why\nTo see the work.\n\n## Done when\n"
            "- [ ] `npm test` passes\n- [ ] The board shows three columns\n  on a phone too\n- [x] Already true\n"
            + comments)


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class EpicRepo(unittest.TestCase):
    """A bare origin and a checkout with epic/ (two phases and the backlog) and one docs/features/ file."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.origin = root / "origin.git"
        git(root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.repo = root / "demo"
        git(root, "clone", "-q", str(self.origin), str(self.repo))
        for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            git(self.repo, "config", k, v)
        files = {
            "docs/project.yaml": PROJECT,
            "epic/EPIC.md": EPIC,
            "epic/10-board/PHASE.md": phase("Board", agent="copilot"),
            "epic/10-board/003-board-columns.md": task("UI - board: three columns"),
            "epic/10-board/004-side-panel.md": task("Side panel", ready=False),
            "epic/20-jira/PHASE.md": phase("Jira mirror"),
            "epic/20-jira/005-sync.md": task("Sync", extra="agent: claude\n"),
            "epic/backlog/PHASE.md": phase("Backlog").replace("\n## Done when\n- [ ] Done\n", "\n"),
            "epic/backlog/007-export.md": task("Export", ready=False),
            "docs/features/001-old.md": "---\ntitle: Old\nstatus: ready\npriority: 1\n---\n\n## What\nx\n",
            ".factory/checks.sh": "#!/bin/sh\nexit 0\n",
            ".factory/config.json": json.dumps({"gate": {"secret_scan": False}, "publish_status": False}),
        }
        for rel, text in files.items():
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / rel).write_text(text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "init")
        git(self.repo, "push", "-q", "origin", "main")
        patch = mock.patch.object(factory, "REPO", self.repo)
        patch.start()
        self.addCleanup(patch.stop)
        env = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(root / "cache"), "FACTORY_COMMENT_LOGIN": "SakharamS"})
        env.start()
        self.addCleanup(env.stop)
        self.cfg = factory.load_config()

    def run_cmd(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(sys, "stdin", io.StringIO("")):
            code = factory.main(list(argv))
        return code, out.getvalue(), err.getvalue()


class Discovery(EpicRepo):
    def test_tasks_on_the_base(self):
        found = {f["id"]: f for f in factory.features_on_base(self.cfg)}
        self.assertEqual(set(found), {"001-old", "003-board-columns", "004-side-panel", "005-sync", "007-export"})
        self.assertEqual(found["003-board-columns"]["status"], "ready")
        self.assertEqual(found["003-board-columns"]["phase"], "10")
        self.assertEqual(found["003-board-columns"]["path"], "epic/10-board/003-board-columns.md")
        self.assertEqual(found["004-side-panel"]["status"], "todo")  # no ready: true, not queued
        self.assertEqual(found["007-export"]["phase"], "backlog")
        self.assertEqual(found["001-old"]["status"], "ready")  # docs/features/ still read (until phase 6)
        self.assertEqual(found["003-board-columns"]["priority"], 2)  # high

    def test_queue_and_the_phase_tool(self):
        code, out, _ = self.run_cmd("queue")
        self.assertEqual(code, 0)
        rows = [r.split("\t") for r in out.splitlines()[1:]]
        new = {r[1]: r for r in rows if r[0] == "new"}
        self.assertEqual(set(new), {"001-old", "003-board-columns", "005-sync"})
        self.assertIn("agent copilot", new["003-board-columns"])  # from 10-board/PHASE.md
        self.assertEqual(len(new["005-sync"]), 4)  # its own agent: claude wins over the phase

    def test_agent_for_a_task_file(self):
        code, out, _ = self.run_cmd("agent-for", str(self.repo / "epic/10-board/003-board-columns.md"))
        self.assertEqual(out.split("\t")[:2], ["copilot", "phase 10"])
        code, out, _ = self.run_cmd("agent-for", "7")
        self.assertEqual(out.split("\t")[:2], ["claude", "project"])

    def test_create_takes_the_folder_as_the_phase(self):
        code, out, err = self.run_cmd("create", "3")
        self.assertEqual(code, 0, err)
        job = json.loads((self.repo / ".factory/jobs/003-board-columns/job.json").read_text())
        self.assertEqual(job["layout"], "epic")
        self.assertEqual(job["phase"], "10")
        self.assertEqual(job["agent_source"], "phase 10")
        line = factory.prompt_text("003-board-columns", "builder")
        self.assertIn("Task: epic/10-board/003-board-columns.md (epic/ layout, phase 10;", line)

    def test_create_refuses_a_task_without_ready(self):
        code, _, err = self.run_cmd("create", "4")
        self.assertNotEqual(code, 0)
        self.assertIn("only status: todo with ready: true runs", err)

    def test_init_check_knows_the_layout(self):
        missing = factory.cmd_init_check  # prints; the epic repo needs no docs/features or docs/plans
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(factory, "gitleaks_path", return_value="/bin/true"), \
                mock.patch.object(factory.subprocess, "run", return_value=mock.Mock(returncode=0)):
            missing()
        self.assertNotIn("docs/features", out.getvalue())
        self.assertNotIn("epic/EPIC.md", out.getvalue())


class Readiness(EpicRepo):
    path = "epic/10-board/003-board-columns.md"

    def problems(self, text):
        return factory.feature_problems(text, self.cfg, self.path)

    def test_ready_task(self):
        self.assertEqual(self.problems(task("Board")), [])

    def test_task_rules(self):
        self.assertTrue(any("only status: todo with ready: true" in p for p in self.problems(task("B", ready=False))))
        self.assertTrue(any("only status: todo with ready: true" in p
                            for p in self.problems(task("B", status="in-progress"))))
        self.assertTrue(any("phase is retired" in p for p in self.problems(task("B", extra="phase: plan/3\n"))))
        self.assertTrue(any("subtasks is retired" in p for p in self.problems(task("B", extra="subtasks: [a]\n"))))
        text = task("B").replace("priority: high", "priority: 2")
        self.assertTrue(any("priority '2'" in p for p in self.problems(text)))
        text = task("B").replace("- [ ] `npm test` passes", "- `npm test` passes")
        self.assertTrue(any("is not a checkbox" in p for p in self.problems(text)))
        text = task("B").replace("component: backend", "component: nope")
        self.assertTrue(any("component 'nope'" in p for p in self.problems(text)))
        bad = "\n## Comments\n\n### yesterday · me\nx\n"
        self.assertTrue(any("is not '<YYYY-MM-DD" in p for p in self.problems(task("B", comments=bad))))

    def test_check_command_on_a_branch_file(self):
        f = self.repo / "epic/10-board/009-new.md"
        f.write_text(task("New"))
        code, out, err = self.run_cmd("check", str(f))
        self.assertIn("problems: none", out, out + err)
        self.assertIn("agent: copilot (phase 10)", out)

    def test_images_in_the_phase_assets(self):
        files = ["epic/10-board/assets/003-sketch.png", "epic/10-board/assets/003-notes.txt",
                 "docs/features/assets/003-other.png"]
        images, problems = factory.feature_images("003-board-columns", "", self.path, files)
        self.assertEqual(images, ["epic/10-board/assets/003-sketch.png"])
        self.assertEqual(len(problems), 1)


class Comments(unittest.TestCase):
    def test_append_and_unique_headings(self):
        text = task("B")
        one = factory.append_comment(text, "SakharamS", "factory", "job 003-b · round 1", "Built it.",
                                     at="2026-11-29 10:00")
        self.assertTrue(one.endswith("## Comments\n\n### 2026-11-29 10:00 UTC · @SakharamS · factory · job 003-b · "
                                     "round 1\nBuilt it.\n"))
        two = factory.append_comment(one, "SakharamS", "factory", "job 003-b · round 1", "Again.",
                                     at="2026-11-29 10:00")
        heads = factory.comment_headings(two)
        self.assertEqual(heads[1], "2026-11-29 10:00 UTC · @SakharamS · factory · job 003-b · round 1 · 2")
        self.assertEqual(factory.comment_problems(two), [])
        self.assertTrue(factory.has_comment_ref(two, "factory", "job 003-b · round 1"))
        self.assertFalse(factory.has_comment_ref(two, "factory", "job 003-b · round 2"))

    def test_entry_goes_before_a_later_section_and_body_is_safe(self):
        text = task("B", comments="\n## Comments\n\n### 2026-11-28 09:00 UTC · @SakharamS · owner\nFirst.\n\n"
                                  "## Notes\nKeep me.\n")
        out = factory.append_comment(text, "SakharamS", "factory", "job 1", "## Heading\n<b>bold</b> text",
                                     at="2026-11-29 10:00")
        self.assertIn("First.\n\n### 2026-11-29 10:00 UTC · @SakharamS · factory · job 1\n#### Heading\nbold text\n"
                      "\n## Notes\nKeep me.\n", out)

    def test_refuses_bad_login_and_source(self):
        with self.assertRaises(factory.Refused):
            factory.append_comment("", "not a login", "factory", "", "x")
        with self.assertRaises(factory.Refused):
            factory.append_comment("", "SakharamS", "robot", "", "x")

    def test_front_matter_and_ticks(self):
        text = factory.set_front(task("B", extra="references:\n  - a.py\n"), {"status": "done", "ready": None,
                                                                            "updated": "2026-11-29"})
        meta = factory.frontmatter(text)
        self.assertEqual((meta["status"], meta["updated"]), ("done", "2026-11-29"))
        self.assertNotIn("ready", meta)
        self.assertIn("references:\n  - a.py\n", text)
        ticked = factory.tick_checks(text, [2])
        checks, errors = factory.done_when_checks(ticked)
        self.assertEqual([c["checked"] for c in checks], [False, True, True])
        self.assertEqual(checks[1]["text"], "The board shows three columns on a phone too")
        self.assertEqual(errors, [])

    def test_phase_status_and_the_progress_row(self):
        self.assertEqual(factory.phase_file_status("todo", ["done", "done"]), "done")
        self.assertEqual(factory.phase_file_status("todo", ["done", "todo"]), "in-progress")
        self.assertEqual(factory.phase_file_status("todo", []), "todo")
        self.assertEqual(factory.phase_file_status("done", ["done"], backlog=True), "in-progress")
        self.assertEqual(factory.phase_file_status("done", [], backlog=True), "todo")
        out = factory.progress_with_status(EPIC, "20-jira", "in-progress")
        self.assertIn("| [20. Jira \\| mirror](20-jira/PHASE.md) | In progress | demo#4 | — |", out)
        self.assertIn("| [10. Board](10-board/PHASE.md) | To do | — | Everything |", out)
        self.assertEqual(factory.progress_with_status(EPIC, "30-none", "done"), EPIC)


class CloseTask(EpicRepo):
    """task_comment in a real worktree: the task closed in the job's branch, pushed, once per job and round."""

    def setUp(self):
        super().setUp()
        self.wt = Path(self.tmp.name) / "wt"
        git(self.repo, "worktree", "add", "-q", "-b", "factory/003-board-columns", str(self.wt), "origin/main")
        self.data = {"id": "003-board-columns", "feature_path": "epic/10-board/003-board-columns.md",
                     "worktree": str(self.wt), "branch": "factory/003-board-columns", "base": "main", "round": 2,
                     "tier": "standard", "pr": 12, "subtasks_done": [1, 2], "issue_key": "DEMO-7"}
        d = self.repo / ".factory/jobs/003-board-columns"
        d.mkdir(parents=True)
        (d / "feature.md").write_text(task("UI - board: three columns"))

    def test_close_then_nothing_twice(self):
        decision = "RECOMMEND\n\n## Summary\n- Three columns\n- Tests\n\n## For you\nN/A\n"
        self.assertEqual(factory.task_comment(self.data, self.cfg, "recommended", decision, close=True), "pushed")
        text = (self.wt / self.data["feature_path"]).read_text()
        meta = factory.frontmatter(text)
        self.assertEqual(meta["status"], "done")
        self.assertNotIn("ready", meta)
        checks, _ = factory.done_when_checks(text)
        self.assertTrue(all(c["checked"] for c in checks))
        heads = factory.comment_headings(text)
        self.assertEqual(len(heads), 1)
        self.assertRegex(heads[0], r"^\d{4}-\d\d-\d\d \d\d:\d\d UTC · @SakharamS · factory · "
                                   r"job 003-board-columns · round 2$")
        self.assertIn("Recommended for merge after round 2, tier standard: PR #12.\nQA ticked 2 of 3 checks.", text)
        self.assertIn("Built:\n- Three columns", text)
        self.assertNotIn("For the owner", text)
        epic = (self.wt / "epic/EPIC.md").read_text()
        self.assertIn("| [10. Board](10-board/PHASE.md) | In progress | — | Everything |", epic)
        self.assertEqual(git(self.wt, "log", "-1", "--format=%s"),
                         "DEMO-7: Close task 003-board-columns (recommended, round 2)")
        self.assertEqual(git(self.repo, "rev-parse", "origin/factory/003-board-columns"),
                         git(self.wt, "rev-parse", "HEAD"))
        head = git(self.wt, "rev-parse", "HEAD")
        self.assertEqual(factory.task_comment(self.data, self.cfg, "recommended", decision, close=True), "unchanged")
        self.assertEqual(git(self.wt, "rev-parse", "HEAD"), head)

    def test_escalation_comment_keeps_the_status(self):
        decision = "ESCALATE\n\n## Summary\n- QA fails 2\n\n## For you\nRead round-2/qa.md.\n"
        self.assertEqual(factory.task_comment(self.data, self.cfg, "needs-human", decision), "pushed")
        text = (self.wt / self.data["feature_path"]).read_text()
        self.assertEqual(factory.frontmatter(text)["status"], "todo")
        self.assertIn("factory · job 003-board-columns · round 2 · needs-human", text)
        self.assertIn("For the owner:\nRead round-2/qa.md.", text)

    def test_a_feature_job_is_left_alone(self):
        data = {**self.data, "feature_path": "docs/features/001-old.md"}
        self.assertIsNone(factory.task_comment(data, self.cfg, "recommended", "", close=True))

    def test_a_dirty_worktree_is_left_alone(self):
        (self.wt / "stray.txt").write_text("x")
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertIsNone(factory.task_comment(self.data, self.cfg, "recommended", "", close=True))
        self.assertIn("uncommitted changes", err.getvalue())


class ManifestComponents(unittest.TestCase):
    """docs/project.yaml may write a component as a block entry or as a flow entry on one line (portfolio/v2)."""

    MANIFEST = """schema: portfolio/v2
name: demo
components:
  # areas at level 1
  - id: ui
    name: UI
    path: frontend
  - {id: ui-main, name: "UI - main view, board", parent: ui, path: frontend/src/BoardView.tsx}
  - {id: ai, name: AI and agents}
  - {id: backend-api, name: Backend - APIs, paths: [backend/api.py, "backend/routes"]}   # two globs
relations: [{id: not-a-component}]
"""

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Path(tmp.name)
        (repo / "docs").mkdir()
        (repo / "docs" / "project.yaml").write_text(self.MANIFEST)
        patch = mock.patch.object(factory, "REPO", repo)
        patch.start()
        self.addCleanup(patch.stop)

    def test_ids_from_both_styles(self):
        self.assertEqual(factory.component_ids(), {"ui", "ui-main", "ai", "backend-api"})

    def test_paths_from_both_styles(self):
        self.assertEqual(factory.component_paths(), {
            "ui": ["frontend"], "ui-main": ["frontend/src/BoardView.tsx"],
            "backend-api": ["backend/api.py", "backend/routes"]})


if __name__ == "__main__":
    unittest.main()
