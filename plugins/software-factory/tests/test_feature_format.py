"""Tests for the feature format's plan fields: phase:, subtasks: and the reserved agent: (feature_problems).

Run: python3 -m unittest discover -s plugins/software-factory/tests
"""

import importlib.util
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "factory.py"
spec = importlib.util.spec_from_file_location("factory_format", SCRIPT)
factory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(factory)

BODY = """
## What
Parse the plan's phases.

## Why
For the Plan view.

## Done when
- The parser reads the Progress table
- The ids are stable

## Work log
Reserved for terminal session summaries.
"""


def feature(front):
    return f"---\ntitle: Plan as data\nstatus: ready\n{front}---\n{BODY}"


class PlanFields(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        repo = Path(self.tmp.name)
        (repo / "docs").mkdir()
        (repo / "docs" / "project.yaml").write_text(
            "schema: portfolio/v1\nname: x\nplan: docs/plan.md\nplans:\n  - docs/plans/a.md\n"
            "components:\n  - id: backend\n    name: Backend\n"
        )
        patcher = mock.patch.object(factory, "REPO", repo)
        patcher.start()
        self.addCleanup(patcher.stop)

    def problems(self, front):
        return factory.feature_problems(feature(front), {})

    def test_valid_fields(self):
        front = (
            "component: backend\nphase: auto-claude-features/14\nsubtasks:\n  - Parse the tables\n"
            "  - 'Ids: stable'\n  - \"3\"\nagent: claude\n"
        )
        self.assertEqual(self.problems(front), [])
        self.assertEqual(self.problems("phase: plan/2b\nsubtasks: [one, \"two: 2\"]\n"), [])

    def test_absent_fields_and_work_log_are_fine(self):
        self.assertEqual(self.problems(""), [])

    def test_bad_phase(self):
        for value in ("13", "Plan/3", "plan/", "/3", ""):
            with self.subTest(value=value):
                out = self.problems(f"phase: {value}\n")
                self.assertTrue(any("phase" in p for p in out), out)

    def test_bad_subtasks(self):
        cases = {
            "subtasks: one\n": "must be a list",
            "subtasks:\n  - ok\n  - key: value\n": "not a plain string",
            "subtasks:\n  - 3\n": "not a plain string",
            "subtasks:\n  - true\n": "not a plain string",
            "subtasks:\n  -\n": "empty",
            "subtasks: []\n": "subtasks is empty",
            "subtasks: [a, \n": "not closed",
            "subtasks:\n  nested: map\n": "is not a '- item' line",
        }
        for front, needle in cases.items():
            with self.subTest(front=front):
                out = self.problems(front)
                self.assertTrue(any(needle in p for p in out), out)

    def test_agent_is_reserved(self):
        self.assertEqual(self.problems("agent: copilot\n"), [])
        self.assertTrue(any("agent 'vim'" in p for p in self.problems("agent: vim\n")))

    def test_list_reader(self):
        text = feature("plugins: [interactive-diagrams]\nsubtasks:\n  # a comment\n  - a  # trailing\n\n  - b\nnext: x\n")
        self.assertEqual(factory.frontmatter_list(text, "subtasks"), (["a", "b"], None))
        self.assertEqual(factory.frontmatter_list(text, "plugins"), (["interactive-diagrams"], None))
        self.assertEqual(factory.frontmatter_list(text, "missing"), (None, None))


if __name__ == "__main__":
    unittest.main()
