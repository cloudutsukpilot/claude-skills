"""Tests for scripts/epic.py: python3 -m unittest discover -s plugins/project-manager/tests"""

from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import epic  # noqa: E402

PROJECT = """schema: portfolio/v2
name: demo
type: app
summary: A demo repo
components:
  - id: api
    name: API
  - id: ui
    name: UI
relations: []
"""

EPIC = """---
schema: portfolio-epic/v1
title: demo
summary: A demo repo tracked in epic/.
status: in-progress
owner: octo
reporter: octo
created: 2026-11-01
updated: 2026-11-29
---

## Description
The demo.

## Progress

## Comments
"""

PHASE = """---
title: Foundations
summary: The first phase.
status: todo
reporter: octo
prs: [demo#1]
created: 2026-11-01
updated: 2026-11-01
---

## Description
- The API

## Done when
- [ ] It runs
"""

TASK = """---
title: "API skeleton"
status: done
component: api
reporter: octo
created: 2026-11-01
updated: 2026-11-02
---

## What
An API.

## Why
To serve.

## Done when
- [x] GET /jobs answers
"""

V1_FEATURE = """---
title: "Old feature"
status: ready
component: ui
priority: 2
phase: plan/3
subtasks:
  - First step
  - Second step
---

## What
Something.

## Why
Because.

## Done when
- It works
- It is fast

## Work log

### 2026-11-20 session one
Did a thing.
"""


def run(*args: str) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            code = epic.main(list(args))
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
            buf.write(str(exc.code))
    return code, buf.getvalue()


class EpicTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "project.yaml").write_text(PROJECT)
        (self.repo / "epic" / "00-foundations").mkdir(parents=True)
        (self.repo / "epic" / "EPIC.md").write_text(EPIC)
        (self.repo / "epic" / "00-foundations" / "PHASE.md").write_text(PHASE)
        (self.repo / "epic" / "00-foundations" / "001-api-skeleton.md").write_text(TASK)
        self.r = ["--repo", str(self.repo)]

    def tearDown(self):
        self.tmp.cleanup()

    def test_render_then_check_is_clean(self):
        code, out = run(*self.r, "check")
        self.assertEqual(code, 1)
        self.assertIn("Progress has no", out)
        self.assertEqual(run(*self.r, "render")[0], 0)
        code, out = run(*self.r, "check")
        self.assertEqual(code, 0, out)
        text = (self.repo / "epic" / "EPIC.md").read_text()
        # all tasks done -> the phase shows Done, with its PRs
        self.assertIn("| [00. Foundations](00-foundations/PHASE.md) | Done | demo#1 | — |", text)
        self.assertEqual(run(*self.r, "render", "--check")[0], 0)

    def test_new_task_numbers_and_backlog(self):
        run(*self.r, "render")
        code, out = run(*self.r, "new-task", "--phase", "backlog", "--title", "Export as CSV", "--component", "ui",
                        "--no-remote")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.strip(), "epic/backlog/002-export-as-csv.md")
        self.assertTrue((self.repo / "epic" / "backlog" / "PHASE.md").is_file())
        meta = epic.split((self.repo / out.strip()).read_text())[0]
        self.assertEqual(meta["reporter"], "octo")
        self.assertEqual(meta["status"], "todo")
        self.assertEqual(run(*self.r, "next", "--no-remote")[1].strip(), "003")
        self.assertEqual(run(*self.r, "check")[0], 0)

    def test_bad_component_and_ready_rules(self):
        run(*self.r, "render")
        p = self.repo / "epic" / "00-foundations" / "002-bad.md"
        p.write_text(TASK.replace("component: api", "component: nope").replace("status: done", "status: done\nready: true"))
        code, out = run(*self.r, "check")
        self.assertEqual(code, 1)
        self.assertIn("component 'nope' is not in docs/project.yaml", out)
        self.assertIn("ready: true only with status: todo", out)

    def test_duplicate_numbers(self):
        (self.repo / "epic" / "10-next").mkdir()
        (self.repo / "epic" / "10-next" / "PHASE.md").write_text(PHASE)
        (self.repo / "epic" / "10-next" / "001-again.md").write_text(TASK)
        self.assertIn("task number 001 is also", run(*self.r, "check")[1])

    def test_set_and_comment(self):
        f = "epic/00-foundations/001-api-skeleton.md"
        self.assertEqual(run(*self.r, "set", f, "status=in-progress", "labels=[api, v2]")[0], 0)
        meta = epic.split((self.repo / f).read_text())[0]
        self.assertEqual(meta["status"], "in-progress")
        self.assertEqual(meta["labels"], ["api", "v2"])
        self.assertEqual(meta["title"], "API skeleton")
        code, h1 = run(*self.r, "comment", f, "--login", "octo", "--source", "terminal", "--ref", "s1", "--body", "Hi")
        self.assertEqual(code, 0)
        _, h2 = run(*self.r, "comment", f, "--login", "octo", "--source", "terminal", "--ref", "s1", "--body", "Again")
        self.assertRegex(h1.strip(), epic.COMMENT_HEADING_RE)
        self.assertTrue(h2.strip().endswith("· s1 · 2"))
        self.assertEqual(run(*self.r, "comment", f, "--login", "octo", "--source", "bot", "--body", "x")[0], 1)
        run(*self.r, "render")
        self.assertEqual(run(*self.r, "check")[0], 0)

    def test_migrate_feature(self):
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        (self.repo / "docs" / "features").mkdir()
        src = self.repo / "docs" / "features" / "005-old-feature.md"
        src.write_text(V1_FEATURE)
        env = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(["git", "-C", str(self.repo), *env, "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), *env, "commit", "-qm", "init"], check=True)
        code, out = run(*self.r, "migrate-feature", "docs/features/005-old-feature.md", "--to", "epic/00-foundations")
        self.assertEqual(code, 0, out)
        dest = self.repo / "epic" / "00-foundations" / "005-old-feature.md"
        self.assertFalse(src.exists())
        meta, body, _ = epic.split(dest.read_text())
        self.assertEqual(meta["status"], "todo")
        self.assertIs(meta["ready"], True)
        self.assertEqual(meta["priority"], "high")
        self.assertNotIn("phase", meta)
        self.assertNotIn("subtasks", meta)
        self.assertEqual(meta["reporter"], "octo")
        self.assertIn("- [ ] First step", body)
        self.assertIn("- [ ] It works", body)
        self.assertNotIn("## Work log", body)
        self.assertIn("· migration · work log: 2026-11-20 session one", body)
        status = subprocess.run(["git", "-C", str(self.repo), "status", "--short"], capture_output=True, text=True).stdout
        self.assertIn("docs/features/005-old-feature.md -> epic/00-foundations/005-old-feature.md", status)
        run(*self.r, "render")
        code, out = run(*self.r, "check")
        self.assertEqual(code, 0, out)

    def test_migrate_needs_the_phase(self):
        (self.repo / "docs" / "features").mkdir()
        (self.repo / "docs" / "features" / "006-x.md").write_text(V1_FEATURE)
        code, out = run(*self.r, "migrate-feature", "docs/features/006-x.md", "--to", "epic/20-later", "--no-git")
        self.assertEqual(code, 1)
        self.assertIn("PHASE.md does not exist", out)

    def test_links_must_resolve(self):
        run(*self.r, "render")
        p = self.repo / "epic" / "00-foundations" / "001-api-skeleton.md"
        p.write_text(p.read_text() + "\nSee [the plan](../plans/x.md) and `[code](nowhere.md)`.\n")
        out = run(*self.r, "check")[1]
        self.assertIn("link '../plans/x.md' does not resolve", out)
        self.assertNotIn("nowhere.md", out)

    def test_v1_manifest_refused(self):
        (self.repo / "docs" / "project.yaml").write_text(PROJECT.replace("portfolio/v2", "portfolio/v1") + "plan: docs/plan.md\n")
        run(*self.r, "render")
        out = run(*self.r, "check")[1]
        self.assertIn("schema must be portfolio/v2", out)
        self.assertIn("plan is refused", out)

    def test_areas_catalogue_is_consistent(self):
        cat = epic.load_areas()
        ids = [a["id"] for a in cat["areas"]] + [s["id"] for a in cat["areas"] for s in a["sub"]]
        self.assertEqual(len(ids), len(set(ids)), "area and sub-area ids are unique")
        for i in ids:
            self.assertRegex(i, r"^[a-z0-9][a-z0-9-]*$")
        areas = {a["id"] for a in cat["areas"]}
        for t in cat["types"].values():
            self.assertLessEqual(set(t["areas"]) | set(t.get("optional", [])), areas)
        self.assertLessEqual({s["area"] for s in cat["feature_template"]}, areas)
        for a in cat["areas"]:
            for s in a["sub"]:
                self.assertTrue(s["id"].startswith(("obs-" if a["id"] == "observability" else a["id"] + "-")), s["id"])
                self.assertTrue(s.get("signals"), s["id"])

    def test_areas_match(self):
        hits = [h[1] for h in epic.match_areas("Add a collapsible sidebar with filters", self.repo)]
        self.assertEqual(hits[0], "ui-sidebar")
        hits = [h[1] for h in epic.match_areas("add an index for the slow query on jobs", self.repo)]
        self.assertEqual(hits[0], "data-indexing")
        hits = [h[1] for h in epic.match_areas("rotate the GitHub App secret used by CI", self.repo)]
        self.assertIn("cicd-secrets", hits[:2])
        code, out = run(*self.r, "areas")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"\[x\] ui\s+UI")
        self.assertRegex(out, r"\[ \] ui-sidebar")


if __name__ == "__main__":
    unittest.main()
