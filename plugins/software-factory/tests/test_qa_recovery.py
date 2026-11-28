"""The QA stage (round-N/qa.md) and recovery (retries with backoff, step timeouts) in factory.py.

Run: python3 -m unittest discover -s plugins/software-factory/tests
"""

import importlib.util
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "factory.py"
spec = importlib.util.spec_from_file_location("factory", SCRIPT)
factory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(factory)

SPEC = """# Dark mode

## Acceptance criteria
1. `npm test` passes
2. The toggle shows on /settings
3. The choice survives a reload

## Docs
None.
"""

QA_PASS = """QA: PASS

## Summary
- 3 of 3 passed

## Acceptance criteria
1. [x] `npm test` passes — `npm test` exit 0: "41 passed"
2. [x] The toggle shows on /settings — Playwright on :5144/settings: round-1/qa-2.png
3. [x] The choice survives a reload — Playwright: dark after reload

## Failures
None.
"""

QA_FAIL = QA_PASS.replace("QA: PASS", "QA: FAIL").replace(
    "3. [x] The choice survives a reload — Playwright: dark after reload",
    "3. [ ] The choice survives a reload — Playwright: expected dark, got light")

T0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
REC = {"retries": 3, "backoff_minutes": [1, 5, 15], "build_timeout_minutes": 60, "qa_timeout_minutes": 30,
       "resolve_timeout_minutes": 30}


class JobDir(unittest.TestCase):
    """A repo folder with one job in it; nothing is published (no PR) and nothing touches git."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.d = self.root / ".factory" / "jobs" / "004-dark-mode"
        self.d.mkdir(parents=True)
        (self.d / "spec.md").write_text(SPEC)
        patch = mock.patch.object(factory, "REPO", self.root)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def make(self, **kw):
        data = {"id": "004-dark-mode", "title": "Dark mode", "feature_path": "docs/features/004-dark-mode.md",
                "base": "main", "branch": "factory/004-dark-mode", "worktree": str(self.root / "no-worktree"),
                "port": 5140, "stage": "qa", "round": 1, "round_start": 0, "reviewers": {"code": "sonnet",
                "ui": "sonnet"}, "reviews": {}, "models": {"builder": "opus"}, "pr": None, "history": []}
        data.update(kw)
        factory.write_job(data)
        return data

    def job(self):
        return json.loads((self.d / "job.json").read_text())

    def run_cmd(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(sys, "stdin", io.StringIO(stdin)):
            code = factory.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def qa(self, text, rnd=1):
        (self.d / f"round-{rnd}").mkdir(exist_ok=True)
        (self.d / f"round-{rnd}" / "qa.md").write_text(text)


class Transitions(unittest.TestCase):
    def test_qa_sits_between_gate_and_review(self):
        self.assertIn("qa", factory.TRANSITIONS["gate"])
        self.assertEqual(factory.TRANSITIONS["qa"], {"review", "build", "needs-human", "rejected"})
        self.assertNotIn("qa", factory.TRANSITIONS["build"])
        self.assertNotIn("approve", factory.TRANSITIONS["qa"])

    def test_agent_stages_can_stall(self):
        for stage in ("intake", "spec", "build", "qa", "review", "approve"):
            self.assertIn("needs-human", factory.TRANSITIONS[stage], stage)

    def test_qa_switch(self):
        self.assertTrue(factory.qa_enabled({}))
        self.assertTrue(factory.qa_enabled({"qa": {"ui": "none"}}))
        self.assertFalse(factory.qa_enabled({"qa": {"enabled": False}}))

    def test_defaults(self):
        cfg = json.loads((SCRIPT.parents[1] / "templates" / "config.json").read_text())
        self.assertTrue(cfg["qa"]["enabled"])
        self.assertEqual(cfg["models"]["qa"], "sonnet")
        self.assertEqual(factory.recovery_cfg(cfg), REC)
        self.assertEqual(factory.recovery_cfg({"recovery": {"retries": 1}})["retries"], 1)


class ParseQa(unittest.TestCase):
    def test_parse(self):
        qa = factory.parse_qa(QA_FAIL)
        self.assertEqual(qa["verdict"], "FAIL")
        self.assertEqual([(n, ok) for n, ok, _ in qa["criteria"]], [(1, True), (2, True), (3, False)])

    def test_good_reports(self):
        self.assertEqual(factory.qa_problems(QA_PASS, SPEC), [])
        self.assertEqual(factory.qa_problems(QA_FAIL, SPEC), [])

    def test_bad_reports(self):
        cases = {
            "no verdict": QA_PASS.replace("QA: PASS", "Looks good"),
            "skips a criterion": QA_PASS.replace(
                "2. [x] The toggle shows on /settings — Playwright on :5144/settings: round-1/qa-2.png\n", ""),
            "no evidence": QA_PASS.replace("1. [x] `npm test` passes — `npm test` exit 0: \"41 passed\"",
                                           "1. [x] `npm test` passes"),
            "no box": QA_PASS.replace("1. [x] `npm test`", "1. `npm test`"),
            "pass with a failure": QA_FAIL.replace("QA: FAIL", "QA: PASS"),
            "fail with none": QA_PASS.replace("QA: PASS", "QA: FAIL"),
        }
        for name, text in cases.items():
            self.assertTrue(factory.qa_problems(text, SPEC), name)


class SubtasksFromQa(unittest.TestCase):
    BUILD = "STATUS: READY\n\n## Acceptance criteria\n1. [x] a\n2. [ ] b\n3. [ ] c\n"

    def test_qa_wins_over_build(self):
        self.assertEqual(factory.subtasks(SPEC, self.BUILD, QA_FAIL), {"done": 2, "total": 3})
        self.assertEqual(factory.subtasks(SPEC, self.BUILD, QA_PASS), {"done": 3, "total": 3})

    def test_build_without_qa(self):
        self.assertEqual(factory.subtasks(SPEC, self.BUILD), {"done": 1, "total": 3})
        self.assertEqual(factory.subtasks(SPEC, self.BUILD, None), {"done": 1, "total": 3})


class QaDone(JobDir):
    def test_pass_goes_to_review(self):
        self.make()
        self.qa(QA_PASS)
        code, out, _ = self.run_cmd("qa-done", "4")
        self.assertEqual(code, 0)
        j = self.job()
        self.assertEqual((j["stage"], j["qa"]), ("review", "PASS"))
        self.assertEqual(j["reviews"], {"code": "pending", "ui": "pending"})
        self.assertIn("qa PASS 3/3 → review", out)

    def test_fail_goes_back_to_the_builder(self):
        self.make()
        self.qa(QA_FAIL)
        self.run_cmd("qa-done", "004-dark-mode")
        j = self.job()
        self.assertEqual(j["stage"], "build")
        self.assertEqual(j["history"][-1]["note"], "qa failed: criteria 3")

    def test_fail_on_the_last_round_needs_you(self):
        self.make(round=3)
        self.qa(QA_FAIL, rnd=3)
        self.run_cmd("qa-done", "4")
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertTrue((self.d / "decision.md").read_text().startswith("ESCALATE"))

    def test_feedback_budget_counts(self):
        self.make(round=4, round_start=3)
        self.qa(QA_FAIL, rnd=4)
        self.run_cmd("qa-done", "4")
        self.assertEqual(self.job()["stage"], "build")

    def test_refusals(self):
        self.make()
        code, _, err = self.run_cmd("qa-done", "4")
        self.assertEqual(code, 1)
        self.assertIn("round-1/qa.md is missing", err)
        self.qa(QA_FAIL.replace("QA: FAIL", "QA: PASS"))
        code, _, err = self.run_cmd("qa-done", "4")
        self.assertEqual((code, self.job()["stage"]), (1, "qa"))
        self.assertIn("not [x]", err)
        self.make(stage="review")
        self.assertEqual(self.run_cmd("qa-done", "4")[0], 1)

    def test_published_subtasks_come_from_the_newest_qa(self):
        self.make(stage="build", round=10, pr=12)
        self.qa(QA_PASS, rnd=9)
        self.qa(QA_FAIL, rnd=10)
        self.assertEqual(factory.latest_qa(self.d).parent.name, "round-10")
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"FACTORY_PUBLISH_DRY_RUN": "1"}), redirect_stderr(err):
            factory.publish_status(self.job())
        self.assertIn('"subtasks": {\n    "done": 2,\n    "total": 3\n  }', err.getvalue())
        self.make(stage="qa", round=10, pr=12)
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"FACTORY_PUBLISH_DRY_RUN": "1"}), redirect_stderr(err):
            factory.publish_status(self.job())
        self.assertIn('"stage": "qa"', err.getvalue())

    def test_prompt_line(self):
        self.make()
        (self.root / ".factory" / "config.json").write_text(json.dumps(
            {"qa": {"ui": "playwright", "commands": ["npm run dev -- --port $PORT"]}}))
        _, out, _ = self.run_cmd("prompt", "4", "qa")
        self.assertIn("Port: 5144.", out)
        self.assertIn("Round: 1.", out)
        self.assertIn("QA UI: playwright.", out)
        self.assertIn('"npm run dev -- --port $PORT"', out)

    def test_status_fills_in_new_roles(self):
        self.make()
        _, out, _ = self.run_cmd("status", "4")
        models = json.loads(out)["models"]
        self.assertEqual((models["builder"], models["qa"]), ("opus", "sonnet"))


class Backoff(unittest.TestCase):
    def test_minutes(self):
        self.assertEqual([factory.backoff_minutes(REC, k) for k in (1, 2, 3, 4, 5)], [1, 5, 15, 15, 15])
        self.assertEqual(factory.backoff_minutes({"backoff_minutes": []}, 2), 0)

    def test_retries_then_needs_human(self):
        data = {"stage": "build", "history": []}
        got = [factory.record_failure(data, "builder", REC, "429 rate limit", T0) for _ in range(4)]
        self.assertEqual(got, [("retry", 1, 1), ("retry", 2, 5), ("retry", 3, 15), ("needs-human", 4, None)])
        events = [h for h in data["history"] if h.get("event")]
        self.assertEqual([e["event"] for e in events], ["retry", "retry", "retry", "failed"])
        self.assertEqual(events[1], {"at": "2026-11-29T10:00:00Z", "stage": "build", "event": "retry",
                                     "step": "builder", "attempt": 2, "of": 3, "wait_minutes": 5,
                                     "note": "429 rate limit"})
        self.assertEqual(data["retry_at"], "2026-11-29T10:15:00Z")

    def test_counts_per_step(self):
        data = {"stage": "review", "history": []}
        factory.record_failure(data, "reviewer:ui", REC, "x", T0)
        self.assertEqual(factory.record_failure(data, "reviewer:code", REC, "x", T0), ("retry", 1, 1))


class Timeouts(unittest.TestCase):
    def test_overdue(self):
        run = {"running": {"step": "builder", "started": "2026-11-29T10:00:00Z"}}
        self.assertEqual(factory.overdue(run, REC, T0 + timedelta(minutes=59))[0], False)
        late, ran, limit = factory.overdue(run, REC, T0 + timedelta(minutes=61))
        self.assertEqual((late, int(ran), limit), (True, 61, 60))
        qa = {"running": {"step": "qa", "started": "2026-11-29T10:00:00Z"}}
        self.assertTrue(factory.overdue(qa, REC, T0 + timedelta(minutes=31))[0])

    def test_steps_without_timeout(self):
        self.assertEqual(factory.overdue({"running": {"step": "approver", "started": "2026-11-29T10:00:00Z"}},
                                         REC, T0 + timedelta(days=1)), (False, 0, None))
        self.assertEqual(factory.overdue({"running": None}, REC, T0), (False, 0, None))


class RecoveryCommands(JobDir):
    def test_step_must_match_the_stage(self):
        self.make(stage="build")
        self.assertEqual(self.run_cmd("started", "4", "qa")[0], 1)
        self.assertEqual(self.run_cmd("started", "4", "builder")[0], 0)
        self.make(stage="review")
        self.assertEqual(self.run_cmd("retry", "4", "reviewer:infra")[0], 1)
        self.assertEqual(self.run_cmd("retry", "4", "reviewer:ui")[0], 0)
        self.make(stage="gate")
        self.assertEqual(self.run_cmd("retry", "4", "builder")[0], 1)

    def test_retry_then_stall_then_recover(self):
        self.make(stage="spec")
        for k in (1, 2, 3):
            code, out, _ = self.run_cmd("retry", "4", "spec-writer", stdin="API Error: 429\n")
            self.assertTrue(out.startswith(f"retry {k}/3"), out)
        self.assertTrue(self.job()["retry_at"])
        _, out, _ = self.run_cmd("retry", "4", "spec-writer", stdin="API Error: 429\n")
        self.assertTrue(out.startswith("needs-human"), out)
        j = self.job()
        self.assertEqual((j["stage"], j["stalled"]["stage"], j["stalled"]["step"]), ("needs-human", "spec",
                                                                                   "spec-writer"))
        self.assertIn("/factory recover 004-dark-mode", (self.d / "decision.md").read_text())
        self.assertIn("API Error: 429", (self.d / "decision.md").read_text())
        # Nothing was built yet, so feedback can't start a build round.
        self.assertEqual(self.run_cmd("feedback", "4", stdin="go")[0], 1)
        code, out, _ = self.run_cmd("recover", "4")
        self.assertEqual(code, 0)
        j = self.job()
        self.assertEqual((j["stage"], j["stalled"], j["attempts"]), ("spec", None, {}))
        self.assertEqual(j["history"][-1]["note"], "recovered: run spec-writer again")
        self.assertEqual(self.run_cmd("recover", "4")[0], 1)

    def test_recover_refuses_a_plain_escalation(self):
        self.make(stage="needs-human")
        code, _, err = self.run_cmd("recover", "4")
        self.assertEqual(code, 1)
        self.assertIn("not stopped by recovery", err)

    def test_wait(self):
        self.make(stage="build", retry_at=None)
        self.assertEqual(self.run_cmd("wait", "4")[1].strip(), "ready")
        self.make(stage="build", retry_at="2000-01-01T00:00:00Z")
        self.assertEqual(self.run_cmd("wait", "4")[1].strip(), "ready")
        due = (datetime.now(timezone.utc) + timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.make(stage="build", retry_at=due)
        with mock.patch.object(factory.time, "sleep") as sleep:
            out = self.run_cmd("wait", "4")[1]
        sleep.assert_called_once_with(factory.WAIT_CHUNK)
        self.assertTrue(out.startswith("waiting"), out)

    def test_timeout_once_then_needs_human(self):
        self.make(stage="build", round=1)
        code, _, err = self.run_cmd("timeout", "4", "builder")
        self.assertEqual(code, 1)
        self.assertIn("not recorded as running", err)
        self.run_cmd("started", "4", "builder")
        code, _, err = self.run_cmd("timeout", "4", "builder")
        self.assertEqual(code, 1)
        self.assertIn("of its 60 minutes", err)
        later = datetime.now(timezone.utc) + timedelta(minutes=61)
        with mock.patch.object(factory, "datetime", wraps=datetime) as dt:
            dt.now.return_value = later
            code, out, _ = self.run_cmd("timeout", "4", "builder")
            self.assertEqual(code, 0)
            self.assertTrue(out.startswith("retry:"), out)
            note = self.d / "round-2" / "timeout-builder-1.md"
            self.assertTrue(note.read_text().startswith("TIMEOUT: builder stopped after"))
            self.assertIn("You were stopped for taking too long", note.read_text())
            j = self.job()
            self.assertEqual((j["stage"], j["running"]), ("build", None))
            self.assertEqual(j["history"][-1]["event"], "timeout")
            self.run_cmd("started", "4", "builder")
        with mock.patch.object(factory, "datetime", wraps=datetime) as dt:
            dt.now.return_value = later + timedelta(minutes=62)
            out = self.run_cmd("timeout", "4", "builder")[1]
        self.assertTrue(out.startswith("needs-human"), out)
        j = self.job()
        self.assertEqual((j["stage"], j["stalled"]["step"]), ("needs-human", "builder"))
        # A stuck build can take feedback (it clears the stall) or be recovered.
        self.assertEqual(self.run_cmd("recover", "4")[0], 0)
        self.assertEqual(self.job()["stage"], "build")

    def test_watch(self):
        self.make(stage="build")
        self.assertTrue(self.run_cmd("watch", "4")[1].startswith("done: no running step"))
        self.run_cmd("started", "4", "builder")
        future = self.job()["running"]["started"]
        # The builder writes build.md after it started: done.
        build = self.d / "build.md"
        build.write_text("STATUS: READY\n")
        start = factory.parse_time(future).timestamp()
        os.utime(build, (start + 5, start + 5))
        self.assertTrue(self.run_cmd("watch", "4")[1].startswith("done: builder finished"))
        # Nothing written and past the limit: timeout.
        os.utime(build, (start - 5, start - 5))
        later = datetime.now(timezone.utc) + timedelta(minutes=61)
        with mock.patch.object(factory, "datetime", wraps=datetime) as dt:
            dt.now.return_value = later
            out = self.run_cmd("watch", "4")[1]
        self.assertTrue(out.startswith("timeout: builder"), out)
        # Still within the limit, and the call's own budget is used up: run it again.
        with mock.patch.object(factory, "WAIT_CHUNK", 0):
            out = self.run_cmd("watch", "4")[1]
        self.assertTrue(out.startswith("running: builder"), out)

    def test_moving_on_clears_the_bookkeeping(self):
        self.make(stage="qa")
        self.run_cmd("started", "4", "qa")
        self.run_cmd("retry", "4", "qa", stdin="overloaded")
        self.qa(QA_PASS)
        self.run_cmd("qa-done", "4")
        j = self.job()
        self.assertEqual((j["stage"], j["attempts"], j["running"], j["retry_at"]), ("review", {}, None, None))
        self.assertEqual([h.get("event") for h in j["history"]], ["started", "retry", None])

    def test_queue_row_shows_the_stall(self):
        self.make(stage="needs-human", stalled={"stage": "build", "step": "builder", "why": "x"})
        with mock.patch.object(factory, "features_on_base", return_value=[]):
            out = self.run_cmd("queue")[1]
        self.assertIn("stalled at builder: recover with factory.py recover 004-dark-mode", out)


if __name__ == "__main__":
    unittest.main()
