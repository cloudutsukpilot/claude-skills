"""Tests for scripts/epic.py: python3 -m unittest discover -s plugins/project-manager/tests"""

from __future__ import annotations

import contextlib
import io
import os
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
        self.assertIn(
            "| # | Phase | Status | PRs | What is left |\n|---|---|---|---|---|\n"
            "| 1 | [Foundations](00-foundations/PHASE.md) | Done | demo#1 | — |\n",
            text,
        )
        self.assertEqual(run(*self.r, "render", "--check")[0], 0)

    def test_new_task_numbers_and_backlog(self):
        run(*self.r, "render")
        code, out = run(
            *self.r, "new-task", "--phase", "backlog", "--title", "Export as CSV", "--component", "ui", "--no-remote"
        )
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
        p.write_text(
            TASK.replace("component: api", "component: nope").replace("status: done", "status: done\nready: true")
        )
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
        code, out = run(
            *self.r,
            "migrate-feature",
            "docs/features/005-old-feature.md",
            "--to",
            "epic/00-foundations",
            "--keep-ready",
        )
        self.assertEqual(code, 0, out)
        dest = self.repo / "epic" / "00-foundations" / "005-old-feature.md"
        self.assertFalse(src.exists())
        meta, body, _ = epic.split(dest.read_text())
        self.assertEqual(meta["status"], "todo")
        self.assertIs(meta["ready"], True)  # only with --keep-ready
        self.assertEqual(meta["priority"], "high")
        self.assertNotIn("phase", meta)
        self.assertNotIn("subtasks", meta)
        self.assertEqual(meta["reporter"], "octo")
        self.assertIn("- [ ] First step", body)
        self.assertIn("- [ ] It works", body)
        self.assertNotIn("## Work log", body)
        self.assertIn("· migration · work log: 2026-11-20 session one", body)
        status = subprocess.run(
            ["git", "-C", str(self.repo), "status", "--short"], capture_output=True, text=True
        ).stdout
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
        (self.repo / "docs" / "project.yaml").write_text(
            PROJECT.replace("portfolio/v2", "portfolio/v1") + "plan: docs/plan.md\n"
        )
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

    def git(self, *args: str) -> str:
        env = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        return subprocess.run(
            ["git", "-C", str(self.repo), *env, *args], check=True, capture_output=True, text=True
        ).stdout

    def test_area_titles(self):
        (self.repo / "docs" / "project.yaml").write_text(
            PROJECT.replace(
                "  - id: ui\n    name: UI\n",
                "  - id: ui\n    name: UI\n  - id: ui-sidebar\n    name: UI - sidebar\n    parent: ui\n"
                "  - id: backend\n    name: Backend\n  - id: sources\n    name: Job sources\n    parent: backend\n"
                "  - id: bapi\n    name: Backend API\n    parent: backend\n",
            )
        )
        r = self.repo
        self.assertEqual(epic.component_label(r, "ui-sidebar"), "UI - sidebar")
        self.assertEqual(epic.component_label(r, "sources"), "Backend - Job sources")
        self.assertEqual(epic.component_label(r, "bapi"), "Backend - API")
        self.assertEqual(epic.component_label(r, "data-schema"), "Database - schema")  # from the catalogue
        self.assertEqual(
            epic.area_title(r, "ui-sidebar", "failed syncs with Retry"), "UI - sidebar: Failed syncs with Retry"
        )
        self.assertEqual(epic.area_title(r, "ui-sidebar", "UI - sidebar: x"), "UI - sidebar: x")
        code, out = run(
            *self.r, "new-task", "--phase", "00", "--title", "Filter list", "--component", "ui-sidebar", "--no-remote"
        )
        self.assertEqual(epic.split((r / out.strip()).read_text())[0]["title"], "UI - sidebar: Filter list")
        run(*self.r, "render")
        out = run(*self.r, "check")[1]
        self.assertIn("001-api-skeleton.md: title does not start with its area (API: …)", out)
        (r / "epic" / "00-foundations" / "PHASE.md").write_text(PHASE.replace("title: Foundations", "title: plan/11"))
        self.assertIn("reads like an id", run(*self.r, "check")[1])

    def test_evidence_and_history(self):
        self.git("init", "-q")
        (self.repo / "docs" / "features").mkdir()
        (self.repo / "app.py").write_text("x = 1\n")
        feat = V1_FEATURE.replace("## Notes", "") + "\n## Notes\n`app.py`\n"
        (self.repo / "docs" / "features" / "005-old-feature.md").write_text(feat)
        (self.repo / "epic" / "00-foundations" / "001-api-skeleton.md").unlink()
        self.git("add", "-A")
        self.git("commit", "-qm", "Plan the old feature")
        (self.repo / "app.py").write_text("x = 2\n")
        self.git("commit", "-qam", "Build the old feature (task 005)")
        run(*self.r, "migrate-feature", "docs/features/005-old-feature.md", "--to", "epic/00-foundations")
        evs = epic.evidence(self.repo, [], remote=False)
        self.assertEqual(len(evs), 1)
        ev = evs[0]
        self.assertEqual(ev["planned"]["path"], "docs/features/005-old-feature.md")  # found through the staged rename
        self.assertEqual(ev["planned"]["status"], "ready")
        self.assertEqual(ev["planned"]["phase"], "plan/3")
        self.assertTrue(any("task 005" in c for c in ev["commits"]))
        self.assertEqual(ev["paths"][0]["path"], "app.py")
        self.assertTrue(ev["paths"][0]["exists"])
        self.assertEqual(ev["suggested_status"], "check")
        # a merged PR with code that names the task, every check ticked -> done
        pr = epic.pr_tasks(
            {
                "number": 9,
                "title": "Old feature",
                "headRefName": "factory/005-old-feature",
                "mergedAt": "2026-11-21T00:00:00Z",
                "files": [{"path": "app.py"}],
            }
        )
        bulk = epic.pr_tasks(
            {
                "number": 1,
                "title": "Scaffold",
                "headRefName": "feat/scaffold",
                "mergedAt": "x",
                "files": [{"path": f"docs/features/00{i}-a.md"} for i in range(3, 7)] + [{"path": "a.py"}],
            }
        )
        t = epic.load(self.repo)["tasks"][0]
        t["secs"]["Done when"] = "- [x] a\n"
        ev = epic.task_evidence(self.repo, t, [pr, bulk], [])
        self.assertEqual([b["number"] for b in ev["merged_prs"]], [9])  # the bulk PR doesn't count
        self.assertEqual(ev["suggested_status"], "done")
        self.assertTrue(ev["differs"])
        body = epic.history_body(ev, None, "demo")
        self.assertIn("Planned: ", body)
        self.assertIn('in docs/features/005-old-feature.md as "Old feature" (status ready, phase plan/3).', body)
        self.assertIn("Built: demo#9 merged 2026-11-21 (app.py).", body)
        self.assertIn("Now: done, merged with code changes in #9.", body)
        f = "epic/00-foundations/005-old-feature.md"
        code, out = run(
            *self.r, "history", f, "--no-remote", "--now", "done: app.py has it", "--write", "--login", "octo"
        )
        self.assertEqual(code, 0, out)
        self.assertIn("· migration · history", (self.repo / f).read_text())
        self.assertIn("Now: done: app.py has it.", out)

    def test_open_filters(self):
        p = self.repo / "epic" / "00-foundations" / "002-open-one.md"
        p.write_text(
            TASK.replace("status: done", "status: todo").replace("- [x]", "- [ ]").replace("## Why\nTo serve.\n", "")
        )
        out = run(*self.r, "status", "--open")[1]
        self.assertIn("TASK 002", out)
        self.assertNotIn("TASK 001", out)
        out = run(*self.r, "gaps", "--open")[1]
        self.assertIn("002-open-one.md", out)
        self.assertNotIn("001-api-skeleton.md", out)
        self.assertIn("## Why is missing or empty", out)
        self.assertIn("no summary", out)
        self.assertEqual([e["number"] for e in epic.evidence(self.repo, [], remote=False, only_open=True)], ["002"])

    def test_level3_label_and_new_phase_without_epic(self):
        (self.repo / "docs" / "project.yaml").write_text(
            PROJECT.replace(
                "  - id: ui\n    name: UI\n",
                "  - id: ui\n    name: UI\n  - id: docs\n    name: Docs\n  - id: docs-api\n    name: Docs - API reference\n"
                "    parent: docs\n  - id: manifest\n    name: Manifest schema\n    parent: docs-api\n"
                "  - id: refs\n    name: References\n    parent: docs-api\n",
            )
        )
        self.assertEqual(epic.component_label(self.repo, "manifest"), "Docs - Manifest schema")
        self.assertEqual(epic.component_label(self.repo, "refs"), "Docs - References")
        import shutil

        shutil.rmtree(self.repo / "epic")
        code, out = run(
            *self.r, "new-phase", "--num", "0", "--title", "Foundations", "--summary", "x", "--reporter", "octo"
        )
        self.assertEqual(code, 0, out)
        meta = epic.split((self.repo / out.strip()).read_text())[0]
        self.assertEqual((meta["priority"], meta["assignee"]), ("medium", "octo"))

    def test_migrate_live_checks_ready_links_and_move_only(self):
        self.git("init", "-q")
        feats = self.repo / "docs" / "features"
        feats.mkdir()
        (self.repo / "docs" / "plans").mkdir()
        (self.repo / "docs" / "guide.md").write_text("guide\n")
        done = (
            V1_FEATURE.replace("status: ready", "status: done")
            .replace("- It is fast", "- It is fast\n- A live check on the real site passes")
            .replace(
                "Something.",
                "Something, see [guide](../guide.md), [sibling](006-other.md) and [plan](../plans/gone.md).",
            )
        )
        (feats / "005-old-feature.md").write_text(done)
        (feats / "006-other.md").write_text(V1_FEATURE)
        self.git("add", "-A")
        self.git("commit", "-qm", "plan")
        to = "epic/00-foundations"
        for f in ("005-old-feature.md", "006-other.md"):
            self.assertEqual(run(*self.r, "migrate-feature", f"docs/features/{f}", "--to", to, "--move-only")[0], 0)
        self.git("commit", "-qm", "move")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            for f in ("005-old-feature.md", "006-other.md"):
                code, out = run(*self.r, "migrate-feature", f"{to}/{f}", "--to", to)
                self.assertEqual(code, 0, out)
        body = (self.repo / to / "005-old-feature.md").read_text()
        self.assertIn("- [x] It works", body)
        self.assertIn("- [ ] A live check on the real site passes", body)  # live checks stay open
        self.assertIn("[guide](../../docs/guide.md)", body)
        self.assertIn("[sibling](006-other.md)", body)
        self.assertIn("doesn't resolve", err.getvalue())
        self.assertIn("ready: true not carried over", err.getvalue())
        self.assertNotIn("ready", epic.split((self.repo / to / "006-other.md").read_text())[0])
        renames = self.git("log", "-1", "--name-status", "--format=", "HEAD")
        self.assertIn("R100", renames)  # the move commit is renames only
        self.assertEqual(
            epic.first_plan(self.repo, epic.path_history(self.repo, f"{to}/005-old-feature.md"))["path"],
            "docs/features/005-old-feature.md",
        )

    def test_evidence_cited_prs_blocked_and_created(self):
        t = epic.load(self.repo)["tasks"][0]
        t["body"] += "\n## Notes\nBuilt in demo#57 and #58.\n"
        t["meta"]["status"] = "blocked"
        t["meta"]["created"] = "2026-11-29"
        cited = epic.pr_tasks(
            {
                "number": 57,
                "title": "Something",
                "headRefName": "feat/x",
                "mergedAt": "2026-11-20T00:00:00Z",
                "files": [{"path": "api.py"}],
            }
        )
        other = epic.pr_tasks(
            {"number": 99, "title": "Else", "headRefName": "feat/y", "mergedAt": "2026-11-20", "files": []}
        )
        ev = epic.task_evidence(self.repo, t, [cited, other], [])
        self.assertEqual([b["number"] for b in ev["merged_prs"]], [57])
        self.assertEqual(ev["created_fix"], "2026-11-20")
        t["secs"]["Done when"] = "- [ ] live check\n"
        ev = epic.task_evidence(self.repo, t, [cited], [])
        self.assertEqual(ev["suggested_status"], "blocked")
        self.assertFalse(ev["differs"])

    def test_adr_new_index_check_and_gaps(self):
        run(*self.r, "render")
        f = "epic/00-foundations/PHASE.md"
        code, out = run(
            *self.r,
            "adr",
            "new",
            "--title",
            "Jobs are pulled, not pushed",
            "--status",
            "accepted",
            "--node",
            f,
            "--date",
            "2026-11-02",
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(out.strip(), "docs/adr/0001-jobs-are-pulled-not-pushed.md")
        adr = (self.repo / out.strip()).read_text()
        self.assertIn('id: "0001"', adr)
        self.assertIn("# 0001. Jobs are pulled, not pushed", adr)
        self.assertIn("](../../epic/00-foundations/PHASE.md)", adr)
        phase = (self.repo / f).read_text()
        self.assertIn(
            "## Decisions\n- [ADR 0001: Jobs are pulled, not pushed](../../docs/adr/0001-jobs-are-pulled-not-pushed.md)",
            phase,
        )
        self.assertIn(
            "| [0001](0001-jobs-are-pulled-not-pushed.md) | Jobs are pulled, not pushed | accepted | 2026-11-02 |",
            (self.repo / "docs" / "adr" / "README.md").read_text(),
        )
        self.assertTrue((self.repo / "docs" / "adr" / "template.md").is_file())
        code, out = run(*self.r, "adr", "check")
        self.assertEqual(code, 0, out)
        self.assertEqual(run(*self.r, "check")[0], 0)
        run(*self.r, "adr", "new", "--title", "Second", "--node", f)
        (self.repo / "docs" / "adr" / "README.md").write_text("# x\n")
        self.assertIn("listed 0 times", run(*self.r, "adr", "check")[1])
        p = self.repo / f
        p.write_text(
            p.read_text().replace("## Done when", "## Decided\n| Choice | Why |\n|---|---|\n| a | b |\n\n## Done when")
        )
        self.assertIn("## Decided holds decisions", run(*self.r, "gaps")[1])

    def test_adr_migrate_from_docs_decisions(self):
        self.git("init", "-q")
        d = self.repo / "docs" / "decisions"
        d.mkdir()
        (d / "0001-autonomy.md").write_text(
            "# 0001. Autonomy: tiered\n\n- **Status:** Superseded by [0002](0002-levels.md)\n- **Date:** 2026-10-08\n"
            "- **Plan:** [p](../plans/x.md)\n\n## Context\nWhy.\n\n## Decision\nTiered.\n\n## Consequences\nSome.\n\n"
            "## Options considered\nA, B.\n"
        )
        (d / "0002-levels.md").write_text(
            "# 0002 Levels\n\n**Status:** Accepted (2026-10-12)\n\n## Context\nc\n\n## Decision\nd\n"
        )
        (self.repo / "README.md").write_text("See [0001](docs/decisions/0001-autonomy.md).\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "init")
        rep = epic.adr_migrate(self.repo, "octo")
        self.assertFalse(d.exists())
        a1 = (self.repo / "docs" / "adr" / "0001-autonomy.md").read_text()
        self.assertIn("status: superseded by 0002", a1)
        self.assertIn("date: 2026-10-08", a1)
        self.assertIn("deciders: [octo]", a1)
        self.assertIn("Plan: [p](../plans/x.md)", a1)
        self.assertLess(a1.index("## Considered options"), a1.index("## Consequences"))
        a2 = (self.repo / "docs" / "adr" / "0002-levels.md").read_text()
        self.assertIn("# 0002. Levels", a2)
        self.assertIn("status: accepted", a2)
        self.assertIn("date: 2026-10-12", a2)
        self.assertIn("## Considered options", a2)
        self.assertIn("## Consequences", a2)
        self.assertIn("docs/adr/0001-autonomy.md", (self.repo / "README.md").read_text())
        self.assertIn("README.md", rep["links_fixed"])
        code, out = run(*self.r, "adr", "check")
        self.assertEqual(code, 0, out)

    # Part A: phase ordinals ---------------------------------------------------------------
    def add_phase(self, d: str, title: str, tasks: dict[str, str] | None = None):
        (self.repo / "epic" / d).mkdir()
        (self.repo / "epic" / d / "PHASE.md").write_text(
            PHASE.replace("Foundations", title).replace("prs: [demo#1]\n", "")
        )
        for name, text in (tasks or {}).items():
            (self.repo / "epic" / d / name).write_text(text)

    def test_ordinals_skip_backlog_and_gaps(self):
        self.add_phase("15-inserted", "Inserted later")
        self.add_phase("20-later", "Later | with a pipe")
        run(*self.r, "new-task", "--phase", "backlog", "--title", "Someday", "--component", "ui", "--no-remote")
        self.assertEqual(run(*self.r, "render")[0], 0)
        table = epic.between((self.repo / "epic" / "EPIC.md").read_text())
        self.assertEqual(
            table,
            "<!-- epic:progress begin -->\n| # | Phase | Status | PRs | What is left |\n|---|---|---|---|---|\n"
            "| 1 | [Foundations](00-foundations/PHASE.md) | Done | demo#1 | — |\n"
            "| 2 | [Inserted later](15-inserted/PHASE.md) | To do | — | — |\n"
            "| 3 | [Later \\| with a pipe](20-later/PHASE.md) | To do | — | — |\n<!-- epic:progress end -->",
        )
        self.assertNotIn("backlog", table)
        self.assertEqual(run(*self.r, "check")[0], 0)
        out = run(*self.r, "status")[1]
        self.assertRegex(out, r"PHASE\s+2 \(15\)\s+To do\s+Inserted later")
        self.assertRegex(out, r"PHASE\s+backlog")
        import json

        phases = json.loads(run(*self.r, "status", "--json")[1])["phases"]
        self.assertEqual([p["ordinal"] for p in phases], [1, 2, 3, None])

    def test_legacy_table_accepted_and_stale_either_format(self):
        self.add_phase("10-next", "Next")
        phases = epic.load(self.repo)["phases"]
        legacy = epic.progress(phases, legacy=True)
        self.assertIn("| Phase | Status | PRs | What is left |\n|---|---|---|---|\n", legacy)
        self.assertIn("| [10. Next](10-next/PHASE.md) | To do | — | — |", legacy)
        epic_md = self.repo / "epic" / "EPIC.md"
        epic_md.write_text(EPIC.replace("## Progress\n", "## Progress\n\n" + legacy + "\n"))
        code, out = run(*self.r, "check")
        self.assertEqual(code, 0, out)  # legacy accept
        self.assertEqual(run(*self.r, "render", "--check")[0], 0)
        # stale in the legacy format
        (self.repo / "epic" / "10-next" / "PHASE.md").write_text(PHASE.replace("Foundations", "Renamed"))
        self.assertIn("Progress is stale", run(*self.r, "check")[1])
        self.assertEqual(run(*self.r, "render", "--check")[0], 1)
        # render writes the new format; then stale in the new format
        run(*self.r, "render")
        self.assertIn("| 2 | [Renamed](10-next/PHASE.md) |", epic_md.read_text())
        self.assertEqual(run(*self.r, "check")[0], 0)
        (self.repo / "epic" / "10-next" / "PHASE.md").write_text(PHASE.replace("Foundations", "Again"))
        self.assertIn("Progress is stale", run(*self.r, "check")[1])
        self.assertEqual(run(*self.r, "render", "--check")[0], 1)

    # Part B --------------------------------------------------------------------------------
    def test_b01_set_refuses_a_pair_without_equals(self):
        f = self.repo / "epic" / "00-foundations" / "001-api-skeleton.md"
        before = f.read_text()
        code, out = run(*self.r, "set", "epic/00-foundations/001-api-skeleton.md", "status", "todo")
        self.assertEqual(code, 1)
        self.assertIn("'status' is not key=value", out)
        self.assertEqual(f.read_text(), before)
        self.assertEqual(run(*self.r, "set", "epic/00-foundations/001-api-skeleton.md", "labels=")[0], 0)

    def test_b02_move_only_makes_the_phase_folder(self):
        self.git("init", "-q")
        (self.repo / "docs" / "features").mkdir()
        (self.repo / "docs" / "features" / "006-x.md").write_text(V1_FEATURE)
        self.git("add", "-A")
        self.git("commit", "-qm", "init")
        code, out = run(*self.r, "migrate-feature", "docs/features/006-x.md", "--to", "epic/20-later", "--move-only")
        self.assertEqual(code, 0, out)
        self.assertTrue((self.repo / "epic" / "20-later" / "006-x.md").is_file())
        self.assertFalse((self.repo / "epic" / "20-later" / "PHASE.md").exists())
        self.assertIn("R  docs/features/006-x.md -> epic/20-later/006-x.md", self.git("status", "--short"))
        # converting still needs the PHASE.md
        code, out = run(*self.r, "migrate-feature", "epic/20-later/006-x.md", "--to", "epic/20-later")
        self.assertEqual(code, 1)
        self.assertIn("PHASE.md does not exist", out)

    def pr(self, number, branch, files=(), title="Something", merged="2026-11-20T00:00:00Z", **kw):
        return epic.pr_tasks(
            {
                "number": number,
                "title": title,
                "headRefName": branch,
                "mergedAt": merged,
                "files": [f if isinstance(f, dict) else {"path": f, "additions": 3, "deletions": 0} for f in files],
                **kw,
            }
        )

    def test_b03_branch_numbers_need_the_tasks_own_branch(self):
        t = epic.load(self.repo)["tasks"][0]  # 001-api-skeleton
        prs = [
            self.pr(1, "feature/001-followups", ["a.py"]),  # another repo's feature 001, deployed here
            self.pr(2, "factory/001-anything", ["b.py"]),  # this repo's factory job
            self.pr(3, "feat/001-api-skeleton-v2", ["c.py"]),  # */NNN-slug with the task's slug
            self.pr(4, "fix/001", ["d.py"]),  # a bare number
            self.pr(5, "factory/001-fork", ["e.py"], isCrossRepository=True),  # a fork's branch
        ]
        ev = epic.task_evidence(self.repo, t, prs, [])
        self.assertEqual([b["number"] for b in ev["merged_prs"]], [2, 3])

    def test_b04_other_repos_prs_with_a_space(self):
        own, known = {"demo"}, {"infra-local", "flashy"}
        body = "Built in #5 and demo #6.\nDeployed by infra-local #129, seen on #62.\nAlso flashy #7 and x#9.\nPR #8 here.\n"
        self.assertEqual(epic.cited_prs(body, own, known), {5, 6, 8})
        self.assertEqual(epic.cited_prs("A follow-up #12 here", own, set()), {12})
        self.assertEqual(epic.cited_prs("home-ops #3", own, set()), set())

    def test_b05_merged_prs_paginate_and_cited_prs_fetched(self):
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            if cmd[:3] == ["gh", "pr", "list"]:
                return subprocess.CompletedProcess(cmd, 0, "[]", "")
            if cmd[:3] == ["gh", "pr", "view"]:
                n = int(cmd[3])
                pr = {
                    "number": n,
                    "title": "t",
                    "headRefName": "x/y",
                    "mergedAt": "2026-01-02T00:00:00Z",
                    "files": [{"path": "api.py", "additions": 1, "deletions": 0}],
                    "state": "MERGED",
                }
                return subprocess.CompletedProcess(cmd, 0, __import__("json").dumps(pr), "")
            return real(cmd, **kw)

        real = subprocess.run
        p = self.repo / "epic" / "00-foundations" / "001-api-skeleton.md"
        p.write_text(p.read_text() + "\n## Notes\nBuilt in #3.\n")
        from unittest import mock

        with mock.patch.object(epic.subprocess, "run", fake_run):
            evs = epic.evidence(self.repo, [], remote=True)
        lst = next(c for c in calls if c[:3] == ["gh", "pr", "list"])
        self.assertGreaterEqual(int(lst[lst.index("--limit") + 1]), 5000)
        self.assertIn(["gh", "pr", "view", "3"], [c[:4] for c in calls])
        self.assertEqual([b["number"] for b in evs[0]["merged_prs"]], [3])

    def test_b06_built_before_prs_suggests_check(self):
        (self.repo / "api.py").write_text("x\n")
        t = epic.load(self.repo)["tasks"][0]
        t["body"] += "\n## Notes\n`api.py`\n"
        ev = epic.task_evidence(self.repo, t, [], [])
        self.assertEqual(ev["suggested_status"], "check")
        self.assertIn("read the code", ev["why"])
        self.assertFalse(ev["differs"])
        t["body"] += "`gone.py`\n"
        self.assertEqual(epic.task_evidence(self.repo, t, [], [])["suggested_status"], "in-progress")

    def test_b07_removal_only_pr_does_not_build(self):
        t = epic.load(self.repo)["tasks"][0]
        t["body"] += "\n## Notes\nThe resource group in `stacks/rg/resources.yaml`, removed in #29.\n"
        rm = self.pr(29, "chore/drop-rg", [{"path": "stacks/rg/resources.yaml", "additions": 0, "deletions": 40}])
        ev = epic.task_evidence(self.repo, t, [rm], [])
        self.assertEqual(ev["merged_prs"][0]["removal_only"], True)
        self.assertNotEqual(ev["suggested_status"], "done")
        self.assertIn("cited, removal only: #29", ev["why"])
        self.assertIn("demo#29 merged 2026-11-20 (cited, removal only:", epic.history_body(ev, None, "demo"))
        titled = self.pr(
            31, "fix/rg", [{"path": "stacks/rg/resources.yaml", "additions": 1, "deletions": 3}], title="Remove the rg"
        )
        self.assertTrue(epic.removal_only(titled, [{"path": "stacks/rg/resources.yaml"}]))
        built = self.pr(30, "feat/x", [{"path": "stacks/rg/resources.yaml", "additions": 5, "deletions": 1}])
        t["body"] += "Rebuilt in #30.\n"
        self.assertEqual(epic.task_evidence(self.repo, t, [rm, built], [])["suggested_status"], "done")

    def test_b08_future_checks_stay_unticked(self):
        text = TASK.replace(
            "- [x] GET /jobs answers",
            "- GET /jobs answers\n- The alerts are re-applied before the provider's one-year schedule end\n"
            "- The certificate is renewed by 2027-01\n- A report runs every week\n- The next release keeps it",
        )
        out = epic.checkboxes_in_done_when(text)
        self.assertIn("- [x] GET /jobs answers", out)
        self.assertIn("- [ ] The alerts are re-applied", out)
        self.assertIn("- [ ] The certificate is renewed", out)
        self.assertIn("- [ ] A report runs every week", out)
        self.assertIn("- [ ] The next release keeps it", out)
        self.assertFalse(epic.stays_open("The token is checked before the request is sent"))

    def test_b09_history_path_relative_to_cwd(self):
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-qm", "init")
        cwd = os.getcwd()
        try:
            os.chdir(self.repo / "epic" / "00-foundations")
            code, out = run(*self.r, "history", "001-api-skeleton.md", "--no-remote")
        finally:
            os.chdir(cwd)
        self.assertEqual(code, 0, out)
        self.assertIn("Planned: ", out)

    def test_b10_updated_is_utc(self):
        self.assertEqual(epic.today(), epic.dt.datetime.now(epic.dt.UTC).date().isoformat())
        f = "epic/00-foundations/001-api-skeleton.md"
        run(*self.r, "set", f, "status=done")
        self.assertEqual(epic.split((self.repo / f).read_text())[0]["updated"], epic.today())

    def test_b11_comment_placeholders_and_real_html(self):
        f = "epic/00-foundations/001-api-skeleton.md"
        args = ["comment", f, "--login", "octo", "--source", "terminal", "--body"]
        code, out = run(*self.r, *args, "Run it per <n> and per <sub-plan>, or <one line>.")
        self.assertEqual(code, 0, out)
        text = (self.repo / f).read_text()
        self.assertIn("per `<n>` and per `<sub-plan>`, or `<one line>`.", text)  # inert for portfolio-map's check
        for bad in ("a <b>bold</b> word", 'a <x href="y">link</x>', "<!-- note -->", "line<br>break"):
            code, out = run(*self.r, *args, bad)
            self.assertEqual(code, 1, bad)
            self.assertIn("no HTML in a comment", out)
        self.assertEqual(run(*self.r, *args, "keep `<br>` in code")[0], 0)
        # the CLI prints the refusal on stderr and exits 1
        script = Path(epic.__file__)
        r = subprocess.run([sys.executable, str(script), *self.r, *args, "<b>x</b>"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("error: ", r.stderr)
        self.assertIn("no HTML in a comment", r.stderr)

    def test_b12_adr_slug_cut_at_a_word_without_stop_words(self):
        self.assertEqual(
            epic.slugify("Renovate gets the private wardens wheel the Nexus way", 7),
            "renovate-gets-the-private-wardens-wheel",
        )
        self.assertEqual(epic.slugify("Move to the", 5), "move")

    def test_b13_adr_new_adds_only_its_row(self):
        run(*self.r, "adr", "new", "--title", "First", "--date", "2026-11-01")
        idx = self.repo / "docs" / "adr" / "README.md"
        drifted = idx.read_text().replace("| proposed |", "| accepted |")  # a status that drifted, by hand
        idx.write_text(drifted)
        run(*self.r, "adr", "new", "--title", "Second", "--date", "2026-11-02")
        text = idx.read_text()
        self.assertIn("| [0001](0001-first.md) | First | accepted | 2026-11-01 |", text)  # left alone
        self.assertIn("| [0002](0002-second.md) | Second | proposed | 2026-11-02 |", text)
        self.assertLess(text.index("0001-first"), text.index("0002-second"))
        run(*self.r, "adr", "index")  # the full rewrite
        self.assertIn("| [0001](0001-first.md) | First | proposed | 2026-11-01 |", idx.read_text())

    def test_b14_b15_adr_fix_status_paragraph_and_options_not_chosen(self):
        d = self.repo / "docs" / "adr"
        d.mkdir(parents=True)
        (d / "0001-x.md").write_text(
            "# 0001. X\n\n**Status:** Accepted 2026-11-03, after the review\nwith the owner on the call.\n\n"
            "## Context\nc\n\n## Decision\nd\n\n## Consequences\ne\n\n## Options not chosen\n- B\n"
        )
        rep = epic.adr_fix(self.repo, "octo")
        self.assertEqual(rep["fixed"], ["0001-x.md"])
        text = (d / "0001-x.md").read_text()
        self.assertNotIn("with the owner on the call", text.split("## Context")[0].split("---", 2)[2])
        self.assertIn("status: accepted", text)
        self.assertNotIn("Not recorded when this decision was written", text)
        self.assertNotIn("Options not chosen", text)
        self.assertLess(text.index("## Considered options"), text.index("## Consequences"))
        self.assertEqual(run(*self.r, "adr", "check")[0], 0)

    def test_c1_adr_fix_bare_superseded_takes_the_successor_from_the_body(self):
        d = self.repo / "docs" / "adr"
        d.mkdir(parents=True)
        body = (
            "\n# 0013. Guest pages\n\nAmends [ADR 0005](0005-x.md). Superseded by\n"
            "[ADR 0023](0023-y.md): only as a fallback.\n\n"
        )
        (d / "0013-guest.md").write_text(
            '---\nid: "0013"\ntitle: Guest pages\nstatus: superseded\ndate: 2026-10-28\n---\n'
            + body
            + "## Context\nc\n"
        )
        (d / "0014-gone.md").write_text("# 0014. Gone\n\n**Status:** Superseded\n\n## Context\nc\n\n## Decision\nd\n")
        rep = epic.adr_fix(self.repo, "octo")
        self.assertIn("status: superseded by 0023", (d / "0013-guest.md").read_text())
        self.assertIn("status: deprecated", (d / "0014-gone.md").read_text())
        self.assertIn("no successor named", " ".join(rep["notes"]["0014-gone.md"]))

    def test_c3_gaps_finds_decisions_subsections_and_bold_lines(self):
        p = self.repo / "epic" / "00-foundations" / "PHASE.md"
        p.write_text(
            p.read_text().replace(
                "## Done when",
                "## Notes\nText.\n\n### Decisions\n- Use a queue.\n\n**Decisions (2026-10-28):**\n\n"
                "| Choice | Why |\n|---|---|\n| a | b |\n\n## Done when",
            )
        )
        out = run(*self.r, "gaps")[1]
        self.assertIn("has a ### Decisions subsection", out)
        self.assertIn('has a bold "Decisions (2026-10-28)" line', out)
        linked = (
            p.read_text()
            .replace("- Use a queue.", "- [ADR 0001](../../docs/adr/0001-q.md)")
            .replace("| a | b |", "| a | [ADR 0002](../../docs/adr/0002-b.md) |")
        )
        p.write_text(linked)
        out = run(*self.r, "gaps")[1]
        self.assertNotIn("### Decisions subsection", out)
        self.assertNotIn("bold", out)

    def test_c4_adr_slug_ends_at_a_clause_break(self):
        self.assertEqual(
            epic.slugify("Questions with no approved answer: the model drafts them for review", 7),
            "questions-with-no-approved-answer",
        )
        self.assertEqual(
            epic.slugify("Deployed on the homelab platform cluster behind Keycloak", 7),
            "deployed-on-the-homelab-platform-cluster",
        )
        self.assertEqual(epic.slugify("Jobs are pulled, not pushed", 7), "jobs-are-pulled-not-pushed")  # no cut needed

    def test_c5_adr_index_keeps_hand_notes_while_the_value_holds(self):
        run(*self.r, "adr", "new", "--title", "First", "--date", "2026-11-01")
        run(*self.r, "adr", "new", "--title", "Second", "--date", "2026-11-02")
        idx = self.repo / "docs" / "adr" / "README.md"
        idx.write_text(
            idx.read_text()
            .replace("| First | proposed |", "| First (amends 0005) | proposed (in part) |")
            .replace("| Second | proposed |", "| Second (note) | accepted (since 2026-11-03) |")
        )
        run(*self.r, "adr", "index")
        text = idx.read_text()
        self.assertIn("| [0001](0001-first.md) | First (amends 0005) | proposed (in part) | 2026-11-01 |", text)
        # the status changed (the file says proposed): its note goes, the title's stays
        self.assertIn("| [0002](0002-second.md) | Second (note) | proposed | 2026-11-02 |", text)

    def test_b16_inventory_phase(self):
        (self.repo / "docs" / "features").mkdir()
        (self.repo / "docs" / "features" / "005-old-feature.md").write_text(V1_FEATURE)  # phase: plan/3
        (self.repo / "docs" / "features" / "007-linked.md").write_text(V1_FEATURE.replace("phase: plan/3\n", ""))
        (self.repo / "docs" / "features" / "008-loose.md").write_text(V1_FEATURE.replace("phase: plan/3\n", ""))
        (self.repo / "docs" / "plan.md").write_text(
            "## Progress\n\n| Phase | Status | What is left |\n|---|---|---|\n"
            "| 2. Linked | Done | [feature 007](features/007-linked.md) |\n"
        )
        p = self.repo / "epic" / "00-foundations" / "PHASE.md"
        p.write_text(PHASE.replace("prs: [demo#1]", "prs: [demo#1]\nlegacy_ids: [plan/2]"))
        phases = {Path(f["file"]).name: f["phase"] for f in epic.inventory(self.repo)["features"]}
        self.assertEqual(phases["005-old-feature.md"], "plan/3")
        self.assertEqual(phases["007-linked.md"], "plan/2 -> epic/00-foundations")
        self.assertEqual(phases["008-loose.md"], "unplaced")
        self.assertIn("phase=unplaced", run(*self.r, "inventory")[1])

    def test_b17_planned_is_the_plan_rows_date(self):
        self.git("init", "-q")
        (self.repo / "epic" / "00-foundations" / "001-api-skeleton.md").unlink()
        (self.repo / "docs" / "plan.md").write_text("| 1. Things | Planned | Retry the sync once |\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "plan", "--date", "2026-10-01T12:00:00Z")
        (self.repo / "docs" / "features").mkdir()
        (self.repo / "docs" / "features" / "009-retry.md").write_text(
            TASK.replace('"API skeleton"', '"Retry the sync once"')
        )
        self.git("add", "-A")
        env = {**os.environ, "GIT_COMMITTER_DATE": "2026-11-10T12:00:00Z"}
        subprocess.run(
            [
                "git",
                "-C",
                str(self.repo),
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@example.invalid",
                "commit",
                "-qm",
                "onboard",
                "--date",
                "2026-11-10T12:00:00Z",
            ],
            check=True,
            env=env,
        )
        run(*self.r, "migrate-feature", "docs/features/009-retry.md", "--to", "epic/00-foundations", "--move-only")
        ev = epic.evidence(self.repo, [], remote=False)[0]
        self.assertEqual(ev["planned"]["date"], "2026-10-01")
        self.assertEqual(ev["planned"]["path"], "docs/plan.md")
        self.assertEqual(ev["planned"]["status"], "done")


    # Front matter quoting ---------------------------------------------------------------------
    def test_set_quotes_values_yaml_would_misread(self):
        f = "epic/00-foundations/001-api-skeleton.md"
        values = {
            "title": "Fix: retry #12",
            "summary": "#1 first, then: the rest",
            "owner_note": 'a "quoted" word and a \\ backslash',
            "word": "yes",
            "code": "012",
            "pad": "  padded ",
            "ind": "- not a list",
            "star": "*bold*",
            "time": "10:30",
        }
        code, out = run(*self.r, "set", f, *[f"{k}={v}" for k, v in values.items()])
        self.assertEqual(code, 0, out)
        text = (self.repo / f).read_text()
        meta, _, err = epic.split(text)
        self.assertIsNone(err)
        for k, v in values.items():
            self.assertEqual(meta[k], v, k)
        self.assertIn('title: "Fix: retry #12"\n', text)
        run(*self.r, "render")
        self.assertEqual(run(*self.r, "check")[0], 0)
        # set again: the reader takes the quoted value back and writing it does not change it
        self.assertEqual(run(*self.r, "set", f, "status=in-progress")[0], 0)
        self.assertEqual(epic.split((self.repo / f).read_text())[0]["title"], "Fix: retry #12")

    def test_set_typed_values_and_safe_text_stays_plain(self):
        f = "epic/00-foundations/001-api-skeleton.md"
        args = ["ready=false", "n=12", "ratio=1.5", "prs=[#12, repo#13]", "labels=[api, \"a, b\"]", 'q="x: y"']
        args += ["summary=A plain summary, with a comma", "url=https://example.com/a?b=c"]
        self.assertEqual(run(*self.r, "set", f, *args)[0], 0)
        text = (self.repo / f).read_text()
        meta = epic.split(text)[0]
        self.assertIs(meta["ready"], False)
        self.assertEqual((meta["n"], meta["ratio"]), (12, 1.5))
        self.assertEqual(meta["prs"], ["#12", "repo#13"])
        self.assertEqual(meta["labels"], ["api", "a, b"])
        self.assertEqual(meta["q"], "x: y")
        self.assertIn("summary: A plain summary, with a comma\n", text)
        self.assertIn("url: https://example.com/a?b=c\n", text)
        self.assertRegex(text, r"\nupdated: \d{4}-\d{2}-\d{2}\n")

    def test_new_task_and_phase_quote_titles(self):
        run(*self.r, "render")
        code, out = run(
            *self.r, "new-task", "--phase", "00", "--title", "Fix: retry #12", "--plain-title",
            "--summary", "Retry: on #5xx", "--component", "api", "--no-remote",
        )
        self.assertEqual(code, 0, out)
        meta, _, err = epic.split((self.repo / out.strip()).read_text())
        self.assertIsNone(err)
        self.assertEqual((meta["title"], meta["summary"]), ("Fix: retry #12", "Retry: on #5xx"))
        code, out = run(
            *self.r, "new-phase", "--num", "20", "--title", "Ops: on-call #2", "--summary", "yes", "--reporter", "octo"
        )
        self.assertEqual(code, 0, out)
        meta = epic.split((self.repo / out.strip()).read_text())[0]
        self.assertEqual((meta["title"], meta["summary"]), ("Ops: on-call #2", "yes"))

    def test_dump_round_trips(self):
        import yaml

        for s in ["plain", "Fix: retry #12", "#x", "x #y", "a: b", "end:", "true", "No", "~", "null", "1", "0x1f",
                  "1.0", ".inf", "", " pad", "pad ", "-x", "?x", "[x]", "{x}", "&a", "*a", "!t", "|", ">", "'q",
                  '"q', "%p", "@a", "`c", 'a\\b"c', "line\nbreak", "tab\there", "a, b", "x]"]:
            self.assertEqual(yaml.safe_load(f"k: {epic.dump(s)}"), {"k": s}, s)
            self.assertEqual(yaml.safe_load(f"k: {epic.dump([s, 'z'])}"), {"k": [s, "z"]}, s)
        for s in ["plain text", "a, b", "http://x.y/z", "2026-12-10", "API: skeleton"[:3]]:
            self.assertFalse(epic.dump(s).startswith('"'), s)

if __name__ == "__main__":
    unittest.main()
