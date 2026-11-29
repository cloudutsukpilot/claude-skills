"""The owner's approval from portfolio-map's board (homelab-gitops ADR 0132): `create` and `check` with
`--approved-by <login> [--approved-at <ISO-8601 UTC>]` take a task with `status: todo` and no `ready: true` (and a
docs/features/ file in draft or ready), job.json keeps the approval, and the PR body and the factory comment carry it.

Run: python3 -m unittest discover -s plugins/software-factory/tests
"""

import json
import re
import unittest
from pathlib import Path
from unittest import mock

import test_epic_layout as base

factory = base.factory
APPROVE = ("--approved-by", "SakharamS", "--approved-at", "2026-11-28T10:15:00Z")


class BoardRepo(base.EpicRepo):
    """The epic repo plus tasks in every status and docs/features/ files in draft and done."""

    def setUp(self):
        super().setUp()
        files = {
            "epic/10-board/011-done.md": base.task("Done one", status="done", ready=False),
            "epic/10-board/012-going.md": base.task("Going", status="in-progress", ready=False),
            "epic/10-board/013-stuck.md": base.task("Stuck", status="blocked", ready=False),
            "epic/10-board/014-no.md": base.task("No", status="rejected", ready=False),
            "docs/features/021-draft.md": "---\ntitle: Draft\nstatus: draft\npriority: 1\n---\n\n## What\nx\n\n"
                                          "## Why\ny\n\n## Done when\n- z\n",
            "docs/features/022-shipped.md": "---\ntitle: Shipped\nstatus: done\n---\n\n## What\nx\n",
        }
        for rel, text in files.items():
            (self.repo / rel).write_text(text)
        base.git(self.repo, "add", "-A")
        base.git(self.repo, "commit", "-q", "-m", "more")
        base.git(self.repo, "push", "-q", "origin", "main")

    def job(self, job_id):
        return json.loads((self.repo / ".factory/jobs" / job_id / "job.json").read_text())


class Create(BoardRepo):
    def test_a_todo_task_without_ready(self):
        code, out, err = self.run_cmd("create", "4", *APPROVE)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "004-side-panel")
        job = self.job("004-side-panel")
        self.assertEqual(job["approval"], {"by": "SakharamS", "at": "2026-11-28T10:15:00Z", "source": "board"})
        self.assertIn("Marked ready on the board by @SakharamS at 2026-11-28 10:15 UTC.", err)

    def test_the_time_defaults_to_now_and_is_normalised(self):
        code, _, err = self.run_cmd("create", "epic/backlog/007-export.md", "--approved-by", "SakharamS")
        self.assertEqual(code, 0, err)
        self.assertRegex(self.job("007-export")["approval"]["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        code, _, err = self.run_cmd("create", "21", "--approved-by", "SakharamS",
                                    "--approved-at", "2026-11-28T10:15+00:00")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.job("021-draft")["approval"]["at"], "2026-11-28T10:15:00Z")

    def test_with_an_issue_key_too(self):
        code, _, err = self.run_cmd("create", "4", "--issue-key", "DEMO-9", *APPROVE)
        self.assertEqual(code, 0, err)
        job = self.job("004-side-panel")
        self.assertEqual((job["issue_key"], job["approval"]["by"]), ("DEMO-9", "SakharamS"))

    def test_a_ready_task_and_a_ready_feature(self):
        for feature, job_id in (("3", "003-board-columns"), ("1", "001-old")):
            code, _, err = self.run_cmd("create", feature, *APPROVE)
            self.assertEqual(code, 0, err)
            self.assertEqual(self.job(job_id)["approval"]["source"], "board")

    def test_refuses_what_is_not_open(self):
        for feature, status in (("11", "done"), ("12", "in-progress"), ("13", "blocked"), ("14", "rejected"),
                                ("22", "done")):
            code, _, err = self.run_cmd("create", feature, *APPROVE)
            self.assertEqual(code, 1, feature)
            self.assertIn(f"has status '{status}'", err)
            self.assertIn("marked ready on the board", err)
        self.assertFalse((self.repo / ".factory/jobs/011-done").exists())

    def test_refuses_a_feature_with_a_job_and_one_not_on_the_base(self):
        self.assertEqual(self.run_cmd("create", "4", *APPROVE)[0], 0)
        code, _, err = self.run_cmd("create", "4", *APPROVE)
        self.assertEqual(code, 1)
        self.assertIn("already has a job in stage intake", err)
        (self.repo / "epic/10-board/030-local.md").write_text(base.task("Local", ready=False))
        code, _, err = self.run_cmd("create", "30", *APPROVE)
        self.assertEqual(code, 1)
        self.assertIn("no feature 30", err)

    def test_refuses_bad_flags(self):
        for argv, why in ((("--approved-by", "not a login"), "is not a GitHub login"),
                          (("--approved-by", "a" * 40), "is not a GitHub login"),
                          (("--approved-by", "me", "--approved-at", "2026-11-30"), "not a UTC date and time"),
                          (("--approved-by", "me", "--approved-at", "2026-11-28T10:15:00+05:30"),
                           "not a UTC date and time"),
                          (("--approved-by", "me", "--approved-at", "yesterday"), "not an ISO-8601 time"),
                          (("--approved-at", "2026-11-28T10:15:00Z"), "needs --approved-by"),
                          (("--approved-by",), "without a value"),
                          (("--approved-by", "--"), "is not a GitHub login"),
                          (("--approved-by", "-me"), "is not a GitHub login"),
                          (("--approved-by", "a--b"), "is not a GitHub login"),
                          (("--approved-by", "me", "--approved-by", "you"), "takes --approved-by once"),
                          (("--approved-by", "me", "--approved-at", "2099-01-01T00:00:00Z"), "is in the future"),
                          (("--ready",), "not --ready")):
            code, _, err = self.run_cmd("create", "4", *argv)
            self.assertEqual(code, 1, argv)
            self.assertIn(why, err)
        self.assertFalse((self.repo / ".factory/jobs/004-side-panel").exists())
        self.assertEqual(self.run_cmd("create")[0], 2)

    def test_without_approval_nothing_changes(self):
        code, _, err = self.run_cmd("create", "4")
        self.assertEqual(code, 1)
        self.assertIn("only status: todo with ready: true runs", err)
        self.assertEqual(self.run_cmd("create", "21")[0], 1)
        code, _, err = self.run_cmd("create", "3")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.job("003-board-columns")["approval"], {"source": "file"})

    def test_queue_still_skips_a_task_without_ready(self):
        _, out, _ = self.run_cmd("queue")
        new = {r.split("\t")[1] for r in out.splitlines()[1:] if r.startswith("new")}
        self.assertEqual(new, {"001-old", "003-board-columns", "005-sync"})


class Check(BoardRepo):
    def test_a_todo_task_passes_with_approval(self):
        code, out, err = self.run_cmd("check", "4", "--approved-by", "SakharamS")
        self.assertEqual(code, 0, out + err)
        self.assertIn("problems: none", out)
        self.assertRegex(out, r"approval: Marked ready on the board by @SakharamS at \d{4}-\d\d-\d\d \d\d:\d\d UTC\.")
        code, out, _ = self.run_cmd("check", "4")
        self.assertEqual(code, 1)
        self.assertIn("only status: todo with ready: true runs", out)

    def test_a_draft_feature_and_what_is_closed(self):
        code, out, err = self.run_cmd("check", "21", "--approved-by", "SakharamS")
        self.assertIn("problems: none", out, out + err)
        code, out, _ = self.run_cmd("check", "11", "--approved-by", "SakharamS")
        self.assertEqual(code, 1)
        self.assertIn("status 'done': marked ready on the board, only status: todo runs", out)
        code, out, _ = self.run_cmd("check", "22", "--approved-by", "SakharamS")
        self.assertIn("only 'draft' or 'ready' runs", out)

    def test_bad_login(self):
        code, _, err = self.run_cmd("check", "4", "--approved-by", "-bad login")
        self.assertEqual(code, 1)
        self.assertIn("is not a GitHub login", err)


class Carried(BoardRepo):
    """The approval in the PR body push_and_pr opens and in the task's factory comment."""

    def make_job(self, *opts):
        self.assertEqual(self.run_cmd("create", "4", *opts)[0], 0)
        d = self.repo / ".factory/jobs/004-side-panel"
        (d / "intake.md").write_text("ACCEPT\n\n## Scope\nThe side panel.\n")
        return self.job("004-side-panel")

    def pr_body(self, data):
        calls = []

        def sh(*args, **kw):
            calls.append(args)
            return "https://github.com/o/demo/pull/7" if args[:3] == ("gh", "pr", "create") else ""

        with mock.patch.object(factory, "sh", sh):
            factory.push_and_pr(data)
        create = next(c for c in calls if c[:3] == ("gh", "pr", "create"))
        self.assertEqual(data["pr"], 7)
        return create[create.index("--body") + 1]

    def test_pr_body(self):
        body = self.pr_body(self.make_job(*APPROVE))
        self.assertIn("004-side-panel.md).\n\nMarked ready on the board by @SakharamS at 2026-11-28 10:15 UTC.\n\n"
                      "## Scope\nThe side panel.", body)

    def test_pr_body_of_a_file_approval(self):
        data = self.make_job(*APPROVE)
        data["approval"] = {"source": "file"}
        self.assertNotIn("Marked ready", self.pr_body(data))
        data.pop("approval")  # a job.json from before 0.16.0
        data["pr"] = None
        self.assertNotIn("Marked ready", self.pr_body(data))

    def test_factory_comment(self):
        data = {**self.make_job(*APPROVE), "round": 1, "pr": 7}
        text = factory.factory_comment(data, "recommended", "RECOMMEND\n\n## Summary\n- Panel\n")
        self.assertTrue(text.startswith("Recommended for merge after round 1: PR #7.\n"
                                        "Marked ready on the board by @SakharamS at 2026-11-28 10:15 UTC.\n"), text)
        data["approval"] = {"source": "file"}
        self.assertNotIn("Marked ready", factory.factory_comment(data, "recommended", ""))

    def test_close_writes_it_in_the_task(self):
        data = self.make_job(*APPROVE)
        wt = Path(self.tmp.name) / "wt4"
        base.git(self.repo, "worktree", "add", "-q", "-b", data["branch"], str(wt), "origin/main")
        data.update({"worktree": str(wt), "round": 1, "pr": 7, "subtasks_done": [1]})
        with mock.patch.object(factory, "push_and_pr"), mock.patch.object(factory, "scan_before_push"):
            self.assertEqual(factory.task_comment(data, self.cfg, "recommended", "RECOMMEND\n", close=True),
                             "pushed")
        text = (wt / data["feature_path"]).read_text()
        self.assertEqual(factory.frontmatter(text)["status"], "done")
        self.assertIn("Marked ready on the board by @SakharamS at 2026-11-28 10:15 UTC.", text)
        self.assertEqual(factory.comment_problems(text), [])


class Adopted(BoardRepo):
    def test_published_and_restored(self):
        self.assertEqual(self.run_cmd("create", "4", *APPROVE)[0], 0)
        data = self.job("004-side-panel")
        payload = factory.status_payload({**data, "stage": "review"}, 3, [], "now", None)
        self.assertEqual(payload["approval"], {"by": "SakharamS", "at": "2026-11-28T10:15:00Z"})
        self.assertNotIn("approval", factory.status_payload({**data, "approval": {"source": "file"}}, 3, [], "n", None))
        self.assertEqual(factory.adopted_approval(payload, ""),
                         {"by": "SakharamS", "at": "2026-11-28T10:15:00Z", "source": "board"})
        body = "Built by the software factory from x.\n\nMarked ready on the board by @a-b at 2026-11-28 10:15 UTC.\n"
        self.assertEqual(factory.adopted_approval({}, body),
                         {"by": "a-b", "at": "2026-11-28T10:15:00Z", "source": "board"})
        self.assertEqual(factory.adopted_approval({"approval": {"by": "--", "at": "x"}}, "nothing"),
                         {"source": "file"})


class Helpers(unittest.TestCase):
    def test_approval_line(self):
        self.assertEqual(factory.approval_line({"by": "a-b", "at": "2026-11-28T09:05:59Z", "source": "board"}),
                         "Marked ready on the board by @a-b at 2026-11-28 09:05 UTC.")
        self.assertEqual(factory.approval_line({"source": "file"}), "")
        self.assertEqual(factory.approval_line(None), "")

    def test_approval_at(self):
        self.assertEqual(factory.approval_at("2026-11-28T10:15:00.123Z"), "2026-11-28T10:15:00Z")
        self.assertEqual(factory.approval_at("2026-11-28T10:15:00z"), "2026-11-28T10:15:00Z")
        for bad in ("2026-11-28T10:15:00", "2026-11-30", "", "2026-13-01T00:00:00Z"):
            with self.assertRaises(factory.Refused):
                factory.approval_at(bad)
        self.assertTrue(re.match(factory.APPROVER, "SakharamS"))


if __name__ == "__main__":
    unittest.main()
