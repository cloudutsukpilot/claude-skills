"""Tests for the job status that factory.py publishes on a PR (contract factory-status/v1).

Run: python3 -m unittest discover -s plugins/software-factory/tests
"""

import importlib.util
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "factory.py"
spec = importlib.util.spec_from_file_location("factory", SCRIPT)
factory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(factory)

SPEC = """# Dark mode

## Requirements
1. Something

## Acceptance criteria
1. `npm test` passes
2. The toggle shows on /settings
3. The choice survives a reload

## Docs
None.
"""

BUILD = """STATUS: READY

## Acceptance criteria
1. [x] `npm test` passes: 12 passed
2. [x] The toggle shows on /settings: seen on port 5140
3. [ ] The choice survives a reload: not yet

## Checks
1. [x] not a criterion
"""


def job(**kw):
    base = {"id": "004-dark-mode", "feature_path": "docs/features/004-dark-mode.md",
            "branch": "factory/004-dark-mode", "stage": "gate", "round": 2, "round_start": 0,
            "pr": 12, "pr_url": "https://github.com/o/r/pull/12"}
    return {**base, **kw}


class Subtasks(unittest.TestCase):
    def test_counts_criteria_and_done(self):
        self.assertEqual(factory.subtasks(SPEC, BUILD), {"done": 2, "total": 3})

    def test_no_build_yet(self):
        self.assertEqual(factory.subtasks(SPEC, ""), {"done": 0, "total": 3})

    def test_no_criteria_is_null(self):
        self.assertIsNone(factory.subtasks("# x\n\n## Requirements\n1. a\n", BUILD))
        self.assertIsNone(factory.subtasks("", ""))


class Payload(unittest.TestCase):
    def test_contract_fields(self):
        p = factory.status_payload(job(), 3, {"done": 3, "total": 5}, "2026-11-29T10:00:00Z", None)
        self.assertEqual(p, {
            "schema": "factory-status/v1", "job": "004-dark-mode", "feature": "004",
            "feature_file": "docs/features/004-dark-mode.md", "branch": "factory/004-dark-mode",
            "stage": "gate", "round": 2, "max_rounds": 3, "subtasks": {"done": 3, "total": 5},
            "outcome": None, "updated": "2026-11-29T10:00:00Z", "trace_url": None,
        })
        json.dumps(p)

    def test_stage_mapping_and_outcome(self):
        cases = {"approve": ("approver", None), "recommended": ("done", "recommend"),
                 "needs-human": ("needs-human", "escalate"), "rejected": ("rejected", "rejected"),
                 "review": ("review", None)}
        for stage, (public, outcome) in cases.items():
            p = factory.status_payload(job(stage=stage), 3, None, "t", None)
            self.assertEqual((p["stage"], p["outcome"]), (public, outcome), stage)

    def test_build_shows_the_round_being_built(self):
        self.assertEqual(factory.status_payload(job(stage="build", round=1), 3, None, "t", None)["round"], 2)

    def test_feedback_extends_the_round_budget(self):
        p = factory.status_payload(job(stage="build", round=3, round_start=3), 3, None, "t", None)
        self.assertEqual((p["round"], p["max_rounds"]), (4, 6))

    def test_trace_url(self):
        env = {"GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "99"}
        self.assertEqual(factory.trace_url(env), "https://github.com/o/r/actions/runs/99")
        self.assertIsNone(factory.trace_url({"GITHUB_RUN_ID": "99"}))


class CommitStatus(unittest.TestCase):
    def test_states(self):
        for stage, state in {"gate": "pending", "build": "pending", "review": "pending", "approve": "pending",
                             "recommended": "success", "needs-human": "failure", "rejected": "failure"}.items():
            self.assertEqual(factory.commit_state(job(stage=stage)), state, stage)
        self.assertEqual(factory.commit_state(job(), crashed=True), "error")

    def test_description(self):
        p = factory.status_payload(job(stage="build", round=1), 3, {"done": 3, "total": 5}, "t", None)
        self.assertEqual(factory.status_description(p), "build · round 2/3 · 3/5 subtasks")
        p = factory.status_payload(job(stage="recommended", round=1), 3, None, "t", None)
        self.assertEqual(factory.status_description(p), "done · round 1/3 · recommend")
        p = factory.status_payload(job(stage="rejected", round=1), 3, None, "t", None)
        self.assertEqual(factory.status_description(p), "rejected · round 1/3")

    def test_description_fits_140(self):
        p = factory.status_payload(job(id="004-" + "x" * 200, stage="x" * 200), 3, None, "t", None)
        self.assertLessEqual(len(factory.status_description(p)), 140)


class Comment(unittest.TestCase):
    def test_body_starts_with_marker_and_holds_the_json(self):
        p = factory.status_payload(job(), 3, None, "2026-11-29T10:00:00Z", "https://x/runs/1")
        body = factory.status_comment_body(p, factory.status_description(p))
        lines = body.splitlines()
        self.assertEqual(lines[0], "<!-- portfolio-factory-status -->")
        self.assertNotIn("```", lines[1])
        block = body.split("```json\n", 1)[1].split("\n```", 1)[0]
        self.assertEqual(json.loads(block), p)

    def test_find_marker_comment(self):
        comments = [{"id": 1, "body": "LGTM"}, {"id": 2, "body": "  <!-- portfolio-factory-status -->\nx"},
                    {"id": 3, "body": "<!-- portfolio-factory-status -->\ny"}, {"id": 4, "body": None}]
        self.assertEqual(factory.find_status_comment(comments), 2)
        self.assertIsNone(factory.find_status_comment([{"id": 1, "body": "quote <!-- portfolio-factory-status -->"}]))


class Publish(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / ".factory" / "jobs" / "004-dark-mode").mkdir(parents=True)
        (root / ".factory" / "jobs" / "004-dark-mode" / "spec.md").write_text(SPEC)
        self.patch = mock.patch.object(factory, "REPO", root)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_no_pr_sends_nothing(self):
        with mock.patch.object(factory, "gh_api") as api:
            factory.publish_status(job(pr=None))
        api.assert_not_called()

    def test_switch_off_sends_nothing(self):
        (Path(self.tmp.name) / ".factory" / "config.json").write_text('{"publish_status": false}')
        with mock.patch.object(factory, "gh_api") as api:
            factory.publish_status(job())
        api.assert_not_called()

    def test_failure_is_a_warning(self):
        err = io.StringIO()
        with mock.patch.object(factory, "gh_repo", side_effect=factory.Refused("no network")), redirect_stderr(err):
            factory.publish_status(job())
        self.assertIn("warning: could not publish", err.getvalue())

    def test_edits_the_existing_comment(self):
        calls = []

        def api(*args, body=None):
            calls.append((args, body))
            if args[0].endswith("/pulls/12"):
                return "abc123\n"
            if "--paginate" in args:
                return json.dumps({"id": 7, "body": factory.STATUS_MARKER + "\nold"}) + "\n"
            return "{}"

        with mock.patch.object(factory, "gh_repo", return_value="o/r"), mock.patch.object(factory, "gh_api", api), \
                mock.patch.dict(os.environ, {"FACTORY_PUBLISH_DRY_RUN": ""}):
            factory.publish_status(job())
        status = next(b for a, b in calls if a[:3] == ("-X", "POST", "repos/o/r/statuses/abc123"))
        self.assertEqual((status["state"], status["context"]), ("pending", "factory"))
        self.assertEqual(status["description"], "gate · round 2/3 · 0/3 subtasks")
        patch = next(b for a, b in calls if a[:2] == ("-X", "PATCH"))
        self.assertTrue(patch["body"].startswith(factory.STATUS_MARKER))
        self.assertIn(("-X", "PATCH", "repos/o/r/issues/comments/7"), [a for a, _ in calls])
        self.assertFalse(any(a[:3] == ("-X", "POST", "repos/o/r/issues/12/comments") for a, _ in calls))


if __name__ == "__main__":
    unittest.main()
