"""Memory and prediction in factory.py: the docs/memory/ parser and validator, the budget pruning, the
"Before you start" checklist, the insights stage, and two features in a row where the second gets the first's
lesson in its builder prompt.

Tests that touch git build their own repos in a temporary folder (a bare `origin`, the main checkout, the job's
worktree) with a stub `gh` first on PATH; nothing reaches a real remote, and FACTORY_PUBLISH_DRY_RUN=1.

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

from stubs import install_clean_gitleaks

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "factory.py"
PLUGIN = SCRIPT.parents[1]
spec = importlib.util.spec_from_file_location("factory", SCRIPT)
factory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(factory)

GOTCHAS = """# Gotchas

Traps a change in this repo ran into.

### G-1 The dev server ignores --port
- date: 2026-11-20
- source: 001-settings-page (PR #3)
- components: settings
- paths: vite.config.ts, src/settings/**
- keywords: port
- used: 2
`npm run dev -- --port N` still binds 5173.
Avoid: pass the port as `PORT=N`.

### G-2 Snapshot tests need the fixed clock
- date: 2026-11-25
- source: 002-clock (PR #5)
- paths: tests/snapshots/**
`TZ` and the clock must be fixed or snapshots drift.
Avoid: run them through `npm run test:snap`.
"""

COCHANGES = """# Co-changes

Files that change together.

### C-1 A route needs its nav entry
- date: 2026-11-21
- source: manual
- paths: src/routes.ts, src/nav.ts
Add the nav entry in the same change as the route.
"""

PATTERNS = """# Patterns

Conventions that worked.

### P-1 Settings read through the store
- date: 2026-11-22
- source: 001-settings-page (PR #3)
- components: settings
Read settings with `useSettings()`, never localStorage directly.
"""

PROJECT = """name: app
components:
  - id: settings
    name: Settings
  - id: billing
    name: Billing
"""


def run(cwd, *args, check=True, env=None):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, env=env)
    if check and r.returncode:
        raise AssertionError(f"{' '.join(args)}: {r.stderr or r.stdout}")
    return r.stdout.strip()


class Parse(unittest.TestCase):
    def test_entries_and_keys(self):
        p = factory.parse_memory(GOTCHAS)
        self.assertEqual(p["title"], "Gotchas")
        self.assertEqual([e["id"] for e in p["entries"]], ["G-1", "G-2"])
        g1 = p["entries"][0]
        self.assertEqual(g1["meta"]["source"], "001-settings-page (PR #3)")
        self.assertEqual(factory.split_list(g1["meta"]["paths"]), ["vite.config.ts", "src/settings/**"])
        self.assertEqual(len(g1["body"]), 2)
        self.assertEqual(factory.entry_used(g1), 2)
        self.assertEqual(p["problems"], [])

    def test_round_trip(self):
        self.assertEqual(factory.render_memory(factory.parse_memory(GOTCHAS)), GOTCHAS)

    def test_stray_heading_and_unknown_key(self):
        p = factory.parse_memory("# Gotchas\n\n## Old\n\n### G-1 X\n- date: 2026-11-20\n- owner: me\nText\n")
        self.assertEqual(len(p["problems"]), 2, p["problems"])


class Validate(unittest.TestCase):
    def files(self, **over):
        files = {"README.md": "# Memory\n", "gotchas.md": GOTCHAS, "co-changes.md": COCHANGES,
                 "patterns.md": PATTERNS}
        files.update(over)
        return files

    def test_valid(self):
        self.assertEqual(factory.memory_problems(self.files(), 120, {"settings", "billing"}), [])

    def test_budget(self):
        problems = factory.memory_problems(self.files(), 10)
        self.assertTrue(any("over its budget of 10" in p for p in problems), problems)

    def test_each_rule(self):
        bad = GOTCHAS.replace("- date: 2026-11-25\n", "- date: 25 Nov\n").replace(
            "Avoid: run them through `npm run test:snap`.", "Be careful.")
        problems = " | ".join(factory.memory_problems(self.files(**{"gotchas.md": bad, "notes.md": "x"}), 120,
                                                      {"billing"}))
        for want in ("notes.md: docs/memory/ holds only", "G-2: no `- date: YYYY-MM-DD` line",
                     "G-2: a gotcha says how to avoid it", "G-1: component(s) settings not in docs/project.yaml"):
            self.assertIn(want, problems)

    def test_ids_prefix_duplicates_and_lengths(self):
        text = PATTERNS + "\n### P-1 Again\n- date: 2026-11-23\n- source: x\nOne\n" + \
            "\n### G-9 " + "x" * 101 + "\n- date: 2026-11-23\n- source: x\n" + "line\n" * 7
        problems = " | ".join(factory.memory_problems(self.files(**{"patterns.md": text}), 500))
        self.assertIn("P-1: the id is used twice", problems)
        self.assertIn("G-9: ids in patterns.md start with P-", problems)
        self.assertIn("title is over 100", problems)
        self.assertIn("7 lines of text, at most 6", problems)

    def test_co_change_needs_two_paths_and_gotcha_an_area(self):
        cc = COCHANGES.replace("- paths: src/routes.ts, src/nav.ts", "- paths: src/routes.ts")
        g = GOTCHAS.replace("- paths: tests/snapshots/**\n", "")
        problems = " | ".join(factory.memory_problems(self.files(**{"co-changes.md": cc, "gotchas.md": g}), 120))
        self.assertIn("C-1: a co-change names at least two", problems)
        self.assertIn("G-2: a gotcha names its area", problems)

    def test_templates_are_valid(self):
        files = factory.memory_from_dir(PLUGIN / "templates" / "memory")
        self.assertEqual(sorted(files), ["README.md", "co-changes.md", "gotchas.md", "patterns.md"])
        self.assertEqual(factory.memory_problems(files, 120), [])

    def test_memory_format_example_is_valid(self):
        ref = (PLUGIN / "reference" / "memory-format.md").read_text()
        example = ref.split("```markdown\n", 1)[1].split("```", 1)[0].replace("### G-2 …\n", "")
        self.assertEqual(factory.memory_problems({"gotchas.md": example}, 120, {"web"}), [])


class Prune(unittest.TestCase):
    def test_least_used_then_oldest(self):
        # G-1 used 2; G-2 used 0: G-2 goes first.
        text, dropped = factory.prune_memory(GOTCHAS, 14)
        self.assertEqual(dropped, ["G-2"])
        self.assertLessEqual(len(text.splitlines()), 14)
        self.assertIn("### G-1", text)

    def test_oldest_among_equals(self):
        text = GOTCHAS.replace("- used: 2\n", "")
        _, dropped = factory.prune_memory(text, 14)
        self.assertEqual(dropped, ["G-1"])  # both unused: 2026-11-20 is older

    def test_new_entries_go_last(self):
        _, dropped = factory.prune_memory(GOTCHAS, 14, keep={"G-2"})
        self.assertEqual(dropped, ["G-1"])

    def test_within_budget_untouched(self):
        self.assertEqual(factory.prune_memory(GOTCHAS, 120), (GOTCHAS, []))

    def test_bump_used(self):
        out = factory.bump_used(GOTCHAS, {"G-1", "G-2"})
        p = factory.parse_memory(out)
        self.assertEqual([factory.entry_used(e) for e in p["entries"]], [3, 1])
        self.assertEqual(factory.memory_problems({"gotchas.md": out}, 120), [])
        self.assertEqual(factory.bump_used(GOTCHAS, {"G-7"}), GOTCHAS)


class Checklist(unittest.TestCase):
    files = {"gotchas.md": GOTCHAS, "co-changes.md": COCHANGES, "patterns.md": PATTERNS}

    def test_named_paths(self):
        text = ("Change `src/settings/theme.ts` and src/nav.ts, see https://x.io/a/b and `--port`; "
                "also README.md and docs/memory/gotchas.md, `npm test`.")
        self.assertEqual(factory.named_paths(text), ["src/settings/theme.ts", "src/nav.ts", "README.md"])

    def test_path_match(self):
        self.assertTrue(factory.path_match("src/settings/theme.ts", "src/settings/**"))
        self.assertTrue(factory.path_match("src/settings", "src/settings/**"))
        self.assertTrue(factory.path_match("src", "src/routes.ts"))  # a folder holding the entry's file
        self.assertFalse(factory.path_match("src/billing/x.ts", "src/settings/**"))
        self.assertFalse(factory.path_match("a/b.ts", "**/*.md"))

    def test_by_component(self):
        items = factory.select_checklist(self.files, "settings", [], "", 8)
        self.assertEqual([e["id"] for _, e, _ in items], ["G-1", "P-1"])  # gotchas before patterns

    def test_by_path_and_keyword(self):
        items = factory.select_checklist(self.files, None, ["src/nav.ts", "tests/snapshots/a.snap"], "", 8)
        self.assertEqual([e["id"] for _, e, _ in items], ["G-2", "C-1"])
        items = factory.select_checklist(self.files, "billing", [], "The PORT the server uses", 8)
        self.assertEqual([e["id"] for _, e, _ in items], ["G-1"])
        self.assertEqual(factory.select_checklist(self.files, "billing", ["src/billing/x.ts"], "report", 8), [])

    def test_limit_and_order(self):
        items = factory.select_checklist(self.files, "settings", ["src/settings/a.ts", "src/nav.ts",
                                                                   "tests/snapshots/x"], "", 2)
        self.assertEqual([e["id"] for _, e, _ in items], ["G-1", "G-2"])  # G-1 matched two ways

    def test_render(self):
        items = factory.select_checklist(self.files, "settings", ["src/settings/a.ts"], "", 8)
        block = factory.render_checklist(items, "settings", ["src/settings/a.ts"])
        self.assertTrue(block.startswith("## Before you start\n"))
        self.assertIn("- [ ] G-1 The dev server ignores --port (gotchas.md; from 001-settings-page (PR #3); "
                      "matched component settings; files src/settings/a.ts)", block)
        self.assertEqual(factory.CHECK_ITEM.findall(block), ["G-1", "P-1"])
        self.assertEqual(factory.render_checklist([], "settings", []), "")


class BuildAnswers(unittest.TestCase):
    def test_answers(self):
        with TemporaryDirectory() as t:
            d = Path(t)
            (d / "checklist.md").write_text("## Before you start\n\n- [ ] G-1 a\n- [ ] P-1 b\n- [ ] C-1 c\n")
            (d / "build.md").write_text("STATUS: READY\n\n## Before you start\n- G-1 applied: used PORT\n"
                                        "- P-1 not relevant: no settings read\n\n## Log\n- C-1 applied\n")
            self.assertEqual(factory.build_answers(d), {"G-1": True, "P-1": False})
            self.assertEqual(factory.checklist_unanswered(d), ["C-1"])


class Transitions(unittest.TestCase):
    def test_insights_between_review_and_approve(self):
        self.assertIn("insights", factory.TRANSITIONS["review"])
        self.assertEqual(factory.TRANSITIONS["insights"], {"approve", "needs-human", "rejected"})
        self.assertEqual(factory.STEPS["insights"], "insights")
        self.assertEqual(factory.PUBLIC_STAGE["insights"], "review")

    def test_defaults(self):
        cfg = json.loads((PLUGIN / "templates" / "config.json").read_text())
        self.assertEqual(factory.memory_cfg(cfg), {"enabled": True, "budget_lines": 120, "checklist_max": 8})
        self.assertEqual(cfg["models"]["insights"], "sonnet")
        self.assertFalse(factory.memory_enabled({"memory": {"enabled": False}}))

    def test_published_as_review(self):
        data = {"id": "004-x", "stage": "insights", "round": 1, "round_start": 0}
        payload = factory.status_payload(data, 3, None, "2026-11-29T10:00:00Z", None)
        self.assertEqual(payload["stage"], "review")
        self.assertEqual(factory.commit_state(data), "pending")
        self.assertTrue(factory.status_description(payload, internal="insights").startswith("review · insights"))
        self.assertTrue(factory.status_description(payload, internal="review").startswith("review · round"))


class Repos(unittest.TestCase):
    """origin (bare) and the main checkout (factory.REPO), with a stub gh; jobs get real worktrees."""

    CHECKS = "#!/usr/bin/env bash\nset -e\ntest ! -e BROKEN\n"
    GH = ("#!/usr/bin/env bash\nprintf '%s\\n' \"$*\" >> \"$GH_LOG\"\ncase \"$1 $2\" in\n"
          "  \"repo view\") echo o/r ;;\n  \"pr list\") echo '' ;;\n"
          "  \"pr create\") n=$(( $(grep -c '^pr create' \"$GH_LOG\") + 10 )); echo https://github.com/o/r/pull/$n ;;\n"
          "esac\nexit 0\n")

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        (t / "bin").mkdir()
        (t / "bin" / "gh").write_text(self.GH)
        (t / "bin" / "gh").chmod(0o755)
        install_clean_gitleaks(t / "bin")
        self.gh_log = t / "gh.log"
        self.gh_log.write_text("")
        env = {"PATH": f"{t / 'bin'}:{os.environ['PATH']}", "GH_LOG": str(self.gh_log),
               "XDG_CACHE_HOME": str(t / "cache"), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
               "FACTORY_PUBLISH_DRY_RUN": "1", "GIT_AUTHOR_NAME": "Owner",
               "GIT_AUTHOR_EMAIL": "owner@example.invalid", "GIT_COMMITTER_NAME": "Owner",
               "GIT_COMMITTER_EMAIL": "owner@example.invalid"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.origin = t / "origin.git"
        run(t, "git", "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.repo = t / "repo"
        run(t, "git", "clone", "-q", str(self.origin), str(self.repo))
        run(self.repo, "git", "checkout", "-q", "-b", "main")
        (self.repo / ".factory").mkdir()
        (self.repo / ".factory" / "checks.sh").write_text(self.CHECKS)
        (self.repo / ".factory" / ".gitignore").write_text("jobs/\n")
        (self.repo / "docs" / "features").mkdir(parents=True)
        (self.repo / "docs" / "project.yaml").write_text(PROJECT)
        (self.repo / "AGENTS.md").write_text("# App\n")
        (self.repo / "src" / "settings").mkdir(parents=True)
        (self.repo / "src" / "settings" / "theme.ts").write_text("export const theme = 'light'\n")
        self.git_commit(self.repo, "Start")
        run(self.repo, "git", "push", "-q", "-u", "origin", "main")
        pr = mock.patch.object(factory, "REPO", self.repo)
        pr.start()
        self.addCleanup(pr.stop)

    def git_commit(self, cwd, msg):
        run(cwd, "git", "add", "-A")
        run(cwd, "git", "commit", "-q", "-m", msg)

    def cmd(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(sys, "stdin", io.StringIO(stdin)):
            code = factory.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def ok(self, *argv, stdin=""):
        code, out, err = self.cmd(*argv, stdin=stdin)
        self.assertEqual(code, 0, f"{argv}: {out}{err}")
        return out, err

    def add_feature(self, num, slug, title, component, notes):
        path = self.repo / "docs" / "features" / f"{num}-{slug}.md"
        path.write_text(f"---\ntitle: {title}\nstatus: ready\ncomponent: {component}\n---\n\n## What\n{title}.\n\n"
                        f"## Why\nUsers ask.\n\n## Done when\n- `npm test` passes\n\n## Notes\n{notes}\n")
        self.git_commit(self.repo, f"Queue {num}")
        run(self.repo, "git", "push", "-q", "origin", "main")
        return f"{num}-{slug}"

    def job(self, job):
        return json.loads((self.repo / ".factory" / "jobs" / job / "job.json").read_text())

    def folder(self, job):
        return self.repo / ".factory" / "jobs" / job

    # Stub agents: each writes what the real agent would.

    def stub_intake(self, job):
        (self.folder(job) / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n"
                                                     "## Summary\n- ok\n\n## Scope\nThe change.\n")

    def stub_spec(self, job, files):
        (self.folder(job) / "spec.md").write_text(f"# Spec\n\n## Context\nFiles: {files}\n\n## Requirements\n"
                                                  "1. The tests pass.\n\n## Acceptance criteria\n"
                                                  "1. [R1] `npm test` passes\n\n## Coverage\n- D1: criteria 1\n\n"
                                                  "## Spec changes\nNone.\n")

    def stub_builder(self, job, filename, text, answers=""):
        wt = Path(self.job(job)["worktree"])
        (wt / filename).parent.mkdir(parents=True, exist_ok=True)
        (wt / filename).write_text(text)
        self.git_commit(wt, f"Build {job}")
        (self.folder(job) / "build.md").write_text(
            "STATUS: READY\n\n## Summary\n- built\n\n## Acceptance criteria\n1. [x] `npm test` passes: ok\n"
            + (f"\n## Before you start\n{answers}\n" if answers else ""))

    def stub_qa_and_review(self, job):
        n = self.job(job)["round"]
        rd = self.folder(job) / f"round-{n}"
        (rd / "qa.md").write_text("QA: PASS\n\n## Summary\n- ok\n\n## Acceptance criteria\n"
                                  "1. [x] `npm test` passes — exit 0\n\n## Feature sub-tasks\n"
                                  "1. [x] `npm test` passes — criterion 1\n")
        self.ok("qa-done", job)
        (rd / "review-code.md").write_text("VERDICT: PASS\n\n## Summary\n- ok\n")

    def stub_insights(self, job, entry=None, file="gotchas.md"):
        wt = Path(self.job(job)["worktree"])
        mem = wt / "docs" / "memory"
        if entry:
            mem.mkdir(parents=True, exist_ok=True)
            for t in (PLUGIN / "templates" / "memory").iterdir():
                if not (mem / t.name).exists():
                    (mem / t.name).write_text(t.read_text())
            (mem / file).write_text((mem / file).read_text().rstrip("\n") + "\n\n" + entry)
            self.git_commit(wt, f"Record lessons from {job} in docs/memory")
        (self.folder(job) / "insights.md").write_text(
            f"INSIGHTS: {'UPDATED' if entry else 'NONE'}\n\n## Summary\n- ok\n")

    def to_review(self, job, files="`src/settings/theme.ts`", answers=""):
        """create → intake → spec → build → gate → qa → review, with stub agents."""
        self.ok("create", job)
        self.ok("prompt", job, "intake")
        self.stub_intake(job)
        self.ok("advance", job, "spec")
        self.stub_spec(job, files)
        self.ok("advance", job, "build")
        out, _ = self.ok("prompt", job, "builder")
        self.stub_builder(job, "src/settings/theme.ts", f"export const theme = 'dark' // {job}\n", answers)
        self.ok("advance", job, "gate")
        self.ok("gate", job)
        self.stub_qa_and_review(job)
        return out


LESSON = """### G-1 Theme tokens are generated
- date: 2026-11-29
- source: {job} (PR #{pr})
- components: settings
- paths: src/settings/**
`src/settings/theme.ts` is rebuilt by `npm run tokens`; a hand edit is lost.
Avoid: change tokens.json and run `npm run tokens`.
"""


class InsightsStage(Repos):
    def setUp(self):
        super().setUp()
        self.j = self.add_feature("001", "dark-theme", "Dark theme", "settings", "See `src/settings/theme.ts`.")
        self.to_review(self.j)

    def test_review_done_goes_to_insights_and_records_head(self):
        out, _ = self.ok("review-done", self.j)
        self.assertIn("→ insights", out)
        data = self.job(self.j)
        self.assertEqual(data["insights"]["head"], run(data["worktree"], "git", "rev-parse", "HEAD"))
        out, _ = self.ok("prompt", self.j, "insights")
        self.assertIn("Memory: docs/memory/ in the worktree, budget 120 lines per file. PR: #11.", out)

    def test_memory_off_goes_to_approve(self):
        (self.repo / ".factory" / "config.json").write_text('{"memory": {"enabled": false}}')
        out, _ = self.ok("review-done", self.j)
        self.assertIn("→ approve", out)

    def test_updated_is_pushed(self):
        self.ok("review-done", self.j)
        self.stub_insights(self.j, LESSON.format(job=self.j, pr=11))
        out, err = self.ok("insights-done", self.j)
        self.assertIn("insights updated; 1 new → approve", out)
        data = self.job(self.j)
        self.assertEqual(data["stage"], "approve")
        self.assertEqual(data["memory"]["new"], ["G-1"])
        remote = run(self.repo, "git", "ls-remote", str(self.origin), f"refs/heads/{data['branch']}").split()[0]
        self.assertEqual(remote, run(data["worktree"], "git", "rev-parse", "HEAD"))
        self.assertIn('"stage": "approver"', err)  # published (dry run) on the move to approve

    def test_published_while_in_insights(self):
        _, err = self.ok("review-done", self.j)
        self.assertIn('"stage": "review"', err)
        self.assertIn("review · insights · round 1/3", err)

    def test_none_moves_on(self):
        self.ok("review-done", self.j)
        self.stub_insights(self.j)
        out, _ = self.ok("insights-done", self.j)
        self.assertIn("insights none → approve", out)

    def test_refusals(self):
        self.ok("review-done", self.j)
        wt = Path(self.job(self.j)["worktree"])
        code, _, err = self.cmd("insights-done", self.j)
        self.assertIn("insights.md is missing", err)
        # A new entry without this job as its source.
        self.stub_insights(self.j, LESSON.format(job="999-other", pr=11))
        code, _, err = self.cmd("insights-done", self.j)
        self.assertEqual(code, 1)
        self.assertIn("a new entry's source is `001-dark-theme (PR #11)`", err)
        # A second commit, and one outside docs/memory/.
        (wt / "src" / "x.ts").write_text("x\n")
        self.git_commit(wt, "Sneak")
        code, _, err = self.cmd("insights-done", self.j)
        self.assertIn("exactly one commit", err)

    def test_outside_memory_refused_and_skip(self):
        self.ok("review-done", self.j)
        wt = Path(self.job(self.j)["worktree"])
        head = self.job(self.j)["insights"]["head"]
        (wt / "src" / "x.ts").write_text("x\n")
        self.git_commit(wt, "Record lessons")
        self.stub_insights(self.j)
        (self.folder(self.j) / "insights.md").write_text("INSIGHTS: UPDATED\n\n## Summary\n- x\n")
        code, _, err = self.cmd("insights-done", self.j)
        self.assertIn("changes files outside docs/memory/: src/x.ts", err)
        out, _ = self.ok("insights-skip", self.j, stdin="refused twice")
        self.assertEqual(self.job(self.j)["stage"], "approve")
        self.assertEqual(run(wt, "git", "rev-parse", "HEAD"), head)

    def test_checks_fail_drop_the_commit(self):
        self.ok("review-done", self.j)
        head = self.job(self.j)["insights"]["head"]
        entry = LESSON.format(job=self.j, pr=11)
        self.stub_insights(self.j, entry)
        (self.repo / ".factory" / "checks.sh").write_text("#!/usr/bin/env bash\n! test -d docs/memory\n")
        out, _ = self.ok("insights-done", self.j)
        self.assertIn("dropped it → approve", out)
        self.assertEqual(run(self.job(self.j)["worktree"], "git", "rev-parse", "HEAD"), head)
        self.assertTrue((self.folder(self.j) / "insights-checks.md").exists())

    def test_budget_prunes_into_the_one_commit(self):
        (self.repo / ".factory" / "config.json").write_text('{"memory": {"budget_lines": 12}}')
        wt = Path(self.job(self.j)["worktree"])
        (wt / "docs" / "memory").mkdir(parents=True)
        (wt / "docs" / "memory" / "gotchas.md").write_text(
            "# Gotchas\n\n### G-1 Old trap\n- date: 2026-01-01\n- source: manual\n- paths: a/b.ts\nText.\nAvoid: it.\n")
        self.git_commit(wt, "Older memory")  # already on the branch when the reviews ran
        self.ok("review-done", self.j)
        self.stub_insights(self.j, LESSON.format(job=self.j, pr=11).replace("G-1", "G-2"))
        out, _ = self.ok("insights-done", self.j)
        self.assertIn("pruned: G-1", out)
        self.assertEqual(len(run(wt, "git", "rev-list", f"{self.job(self.j)['memory']['commit']}~1..HEAD")
                             .splitlines()), 1)
        text = (Path(wt) / "docs" / "memory" / "gotchas.md").read_text()
        self.assertNotIn("Old trap", text)
        self.assertIn("G-2 Theme tokens", text)

    def test_retry_exhausted_skips(self):
        (self.repo / ".factory" / "config.json").write_text('{"recovery": {"retries": 1, "backoff_minutes": [0]}}')
        self.ok("review-done", self.j)
        self.ok("retry", self.j, "insights", stdin="429")
        out, _ = self.ok("retry", self.j, "insights", stdin="429")
        self.assertIn("skipped", out)
        self.assertEqual(self.job(self.j)["stage"], "approve")

    def test_never_merges(self):
        self.ok("review-done", self.j)
        self.stub_insights(self.j, LESSON.format(job=self.j, pr=11))
        self.ok("insights-done", self.j)
        calls = self.gh_log.read_text().splitlines()
        self.assertFalse([c for c in calls if factory.merge_call(c.split())], calls)


class SecondFeatureGetsTheLesson(Repos):
    """The phase's done-when, end to end: feature 001's lesson reaches feature 002 (same component) in its
    intake and builder prompts, the builder must answer it, and insights counts it as used."""

    def test_two_features(self):
        first = self.add_feature("001", "dark-theme", "Dark theme", "settings", "See `src/settings/theme.ts`.")
        out = self.to_review(first)
        self.assertNotIn("Before you start", out)  # no memory yet
        self.ok("review-done", first)
        self.stub_insights(first, LESSON.format(job=first, pr=11))
        self.ok("insights-done", first)
        # The owner merges PR #11 (outside the factory), so the lesson is on the base.
        run(self.repo, "git", "fetch", "-q", "origin")
        run(self.repo, "git", "merge", "-q", "--no-ff", "-m", "Merge pull request #11", f"origin/factory/{first}")
        run(self.repo, "git", "push", "-q", "origin", "main")
        self.ok("memory-check")

        second = self.add_feature("002", "font-size", "Font size setting", "settings", "A new setting.")
        self.ok("create", second)
        intake_prompt, _ = self.ok("prompt", second, "intake")
        self.assertIn("## Before you start", intake_prompt)
        self.assertIn("G-1 Theme tokens are generated", intake_prompt)
        self.assertIn("matched component settings", intake_prompt)
        self.stub_intake(second)
        self.ok("advance", second, "spec")
        self.stub_spec(second, "`src/settings/font.ts`")
        self.ok("advance", second, "build")
        builder_prompt, _ = self.ok("prompt", second, "builder")
        self.assertTrue(builder_prompt.startswith("Plugin: "))
        self.assertIn("- [ ] G-1 Theme tokens are generated", builder_prompt)
        self.assertIn("files src/settings/font.ts", builder_prompt)
        self.assertEqual(factory.checklist_ids(self.folder(second)), ["G-1"])
        # A build.md that doesn't answer the checklist is refused.
        self.stub_builder(second, "src/settings/font.ts", "export const size = 14\n")
        code, _, err = self.cmd("advance", second, "gate")
        self.assertIn("no `## Before you start` line for checklist item(s) G-1", err)
        (self.folder(second) / "build.md").write_text(
            (self.folder(second) / "build.md").read_text()
            + "\n## Before you start\n- G-1 applied: added the size to tokens.json and ran npm run tokens\n")
        self.ok("advance", second, "gate")
        self.ok("gate", second)
        self.stub_qa_and_review(second)
        self.ok("review-done", second)
        self.stub_insights(second)
        out, _ = self.ok("insights-done", second)
        self.assertIn("used: G-1", out)
        wt = self.job(second)["worktree"]
        text = (Path(wt) / "docs" / "memory" / "gotchas.md").read_text()
        self.assertIn("- used: 1", text)
        self.assertIn("Count the docs/memory lessons", run(wt, "git", "log", "-1", "--format=%s"))
        # A billing feature gets nothing from the settings lesson.
        self.assertEqual(factory.checklist_block("---\ntitle: Invoices\ncomponent: billing\n---\n## What\nx\n", "",
                                                 None, factory.load_config()), "")


class CheckPreflight(Repos):
    def test_check_writes_a_checklist(self):
        mem = self.repo / "docs" / "memory"
        mem.mkdir()
        (mem / "gotchas.md").write_text(GOTCHAS)
        self.git_commit(self.repo, "Memory")
        run(self.repo, "git", "push", "-q", "origin", "main")
        f = self.repo / "docs" / "features" / "003-port.md"
        f.write_text("---\ntitle: Port option\nstatus: ready\ncomponent: settings\n---\n\n## What\nx\n\n## Why\ny\n\n"
                     "## Done when\n- `npm test` passes\n")
        out, _ = self.ok("check", str(f))
        self.assertIn("Before you start: ", out)
        folder = out.split("folder: ", 1)[1].split()[0]
        self.assertIn("G-1", (Path(folder) / "checklist.md").read_text())
        out, _ = self.ok("checklist", str(f))
        self.assertIn("G-1", out)


if __name__ == "__main__":
    unittest.main()
