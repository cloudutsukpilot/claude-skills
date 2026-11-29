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


if __name__ == "__main__":
    unittest.main()
