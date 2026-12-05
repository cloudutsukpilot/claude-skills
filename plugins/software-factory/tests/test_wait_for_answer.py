"""Waiting for an answer at needs-info (FACTORY_WAIT_FOR_ANSWER), for runs that can be paused (Agent Substrate).

Run: python3 -m unittest discover -s plugins/software-factory/tests
"""

import importlib.util
import io
import json
import os
import sys
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "factory.py"
spec = importlib.util.spec_from_file_location("factory", SCRIPT)
factory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(factory)

INTAKE = """DECISION: NEEDS-INFO
RISK: low
SURFACES: ui
RESCOPED: no
TIER: standard

## Summary
- A dark mode toggle

## Assumptions
None.

## Questions
1. Where does the toggle go?
   - Options: the header; /settings
   - Recommended: /settings. The header has no room on phones.
2. Should the choice follow the system setting
   until the user picks one?
   - Options: yes; no
   - Recommended: yes. It is what the other pages do.
"""


class WaitForAnswer(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.d = self.root / ".factory" / "jobs" / "004-dark-mode"
        self.d.mkdir(parents=True)
        (self.d / "intake.md").write_text(INTAKE)
        for patch in (mock.patch.object(factory, "REPO", self.root),
                      mock.patch.dict(os.environ, {}, clear=False)):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop(factory.WAIT_ENV, None)
        os.environ.pop(factory.WAIT_TIMEOUT_ENV, None)

    def make(self, **kw):
        data = {"id": "004-dark-mode", "title": "Dark mode", "feature_path": "docs/features/004-dark-mode.md",
                "base": "main", "branch": "factory/004-dark-mode", "worktree": str(self.root / "no-worktree"),
                "port": 5140, "stage": "needs-info", "round": 0, "round_start": 0, "reviewers": {}, "reviews": {},
                "models": {}, "pr": None, "history": []}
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

    def wait_with(self, command, timeout=None):
        os.environ[factory.WAIT_ENV] = command
        if timeout is not None:
            os.environ[factory.WAIT_TIMEOUT_ENV] = timeout

    # ------------------------------------------------------------ the questions

    def test_parse_questions(self):
        qs = factory.parse_questions(INTAKE)
        self.assertEqual([q["n"] for q in qs], [1, 2])
        self.assertEqual(qs[0], {"n": 1, "question": "Where does the toggle go?", "options": ["the header", "/settings"],
                                 "recommended": "/settings. The header has no room on phones."})
        self.assertEqual(qs[1]["question"], "Should the choice follow the system setting until the user picks one?")
        self.assertEqual(qs[1]["options"], ["yes", "no"])
        self.assertEqual(factory.parse_questions("DECISION: ACCEPT\n\n## Scope\nAll of it.\n"), [])

    # ------------------------------------------------------------ without the setting nothing changes

    def test_without_the_setting(self):
        self.make()
        code, _, err = self.run_cmd("await-answer", "4")
        self.assertEqual(code, 1)
        self.assertIn("FACTORY_WAIT_FOR_ANSWER is not set", err)
        self.assertEqual(self.job()["stage"], "needs-info")
        self.assertNotIn("Answers: wait", factory.prompt_text("004-dark-mode", "intake"))

    def test_advance_to_needs_info_says_what_to_run(self):
        self.make(stage="intake")
        _, out, _ = self.run_cmd("advance", "4", "needs-info")
        self.assertEqual(out.strip(), "004-dark-mode: needs-info")
        self.make(stage="intake")
        self.wait_with("true")
        _, out, _ = self.run_cmd("advance", "4", "needs-info")
        self.assertIn("run factory.py await-answer 004-dark-mode", out)

    def test_prompt_line(self):
        self.make()
        self.wait_with("true")
        self.assertIn("Answers: wait.", factory.prompt_text("004-dark-mode", "intake"))
        self.assertNotIn("Answers: wait", factory.prompt_text("004-dark-mode", "builder"))

    # ------------------------------------------------------------ an answer

    def test_answer_goes_back_to_intake(self):
        self.make()
        self.wait_with('cat > got.json; printf "1. /settings\\n2. yes\\n"')
        code, out, err = self.run_cmd("await-answer", "4")
        self.assertEqual(code, 0, err)
        self.assertIn("answered (answer-1.md) → intake", out)
        got = json.loads((self.root / "got.json").read_text())
        self.assertEqual(got["job"], "004-dark-mode")
        self.assertEqual(got["feature"], "docs/features/004-dark-mode.md")
        self.assertEqual([q["n"] for q in got["questions"]], [1, 2])
        self.assertTrue(got["markdown"].startswith("1. Where does the toggle go?"))
        self.assertEqual((self.d / "answer-1.md").read_text(), "1. /settings\n2. yes\n")
        self.assertTrue((self.d / "intake-1.md").exists())  # the asked intake.md, as `advance <job> intake` keeps it
        self.assertFalse((self.d / "intake.md").exists())
        j = self.job()
        self.assertEqual(j["stage"], "intake")
        self.assertIsNone(j["answer_wait"])
        self.assertEqual([h["event"] for h in j["history"] if "event" in h], ["wait-started", "wait-ended"])

    def test_waiting_survives_between_calls(self):
        self.make()
        self.wait_with('cat > /dev/null; while [ ! -f go ]; do sleep 0.1; done; echo "/settings"')
        with mock.patch.object(factory, "WAIT_CHUNK", 0):
            code, out, _ = self.run_cmd("await-answer", "4")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("waiting:"), out)
        first = self.job()["answer_wait"]
        self.assertEqual(first["dir"], "answer-wait-1")
        self.assertEqual(self.job()["stage"], "needs-info")
        (self.root / "go").write_text("")
        code, out, _ = self.run_cmd("await-answer", "4")
        self.assertIn("answered (answer-1.md)", out)
        self.assertEqual((self.d / "answer-1.md").read_text(), "/settings\n")
        starts = [h for h in self.job()["history"] if h.get("event") == "wait-started"]
        self.assertEqual(len(starts), 1)  # the second call waited on the same command, it didn't start another

    def test_answer_by_hand_stops_the_wait(self):
        self.make()
        self.wait_with("cat > /dev/null; sleep 30; echo late")
        with mock.patch.object(factory, "WAIT_CHUNK", 0):
            self.run_cmd("await-answer", "4")
        pid = self.job()["answer_wait"]["pid"]
        self.run_cmd("answer", "4", stdin="/settings")
        code, out, err = self.run_cmd("advance", "4", "intake")
        self.assertEqual(code, 0, err)
        self.assertIsNone(self.job()["answer_wait"])
        for _ in range(50):
            if not factory.process_alive(pid):
                break
            time.sleep(0.1)
        self.assertFalse(factory.process_alive(pid))

    # ------------------------------------------------------------ no answer: today's behaviour

    def assert_no_answer(self, out, why):
        self.assertIn("no answer", out)
        self.assertIn(why, out)
        j = self.job()
        self.assertEqual(j["stage"], "needs-info")
        self.assertIsNone(j["answer_wait"])
        self.assertFalse(list(self.d.glob("answer-*.md")))
        self.assertTrue((self.d / "intake.md").exists())

    def test_non_zero_exit(self):
        self.make()
        self.wait_with('echo "portfolio-map unreachable" >&2; exit 3')
        code, out, _ = self.run_cmd("await-answer", "4")
        self.assertEqual(code, 0)
        self.assert_no_answer(out, "exited 3: portfolio-map unreachable")

    def test_empty_answer(self):
        self.make()
        self.wait_with("cat > /dev/null; echo '  '")
        _, out, _ = self.run_cmd("await-answer", "4")
        self.assert_no_answer(out, "printed no answer")

    def test_timeout_stops_the_command(self):
        self.make()
        self.wait_with("sleep 30; echo late", timeout="0.01")
        _, out, _ = self.run_cmd("await-answer", "4")
        self.assert_no_answer(out, "no answer in 0.01 min")

    def test_bad_timeout(self):
        self.make()
        self.wait_with("true", timeout="soon")
        code, _, err = self.run_cmd("await-answer", "4")
        self.assertEqual(code, 1)
        self.assertIn("must be a number of minutes", err)

    def test_only_at_needs_info(self):
        self.make(stage="build")
        self.wait_with("echo yes")
        code, _, err = self.run_cmd("await-answer", "4")
        self.assertEqual(code, 1)
        self.assertIn("not needs-info", err)

    def test_queue_says_answers_wait(self):
        self.wait_with("true")
        with mock.patch.object(factory, "features_on_base", return_value=[]):
            _, out, _ = self.run_cmd("queue")
        self.assertIn("answers wait", out.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
