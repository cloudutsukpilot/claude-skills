"""Specs and design (0.19.0, plan phase 18): living specs in docs/specs/, the spec-done consistency check, the planner
step, bug mode (the red-green gate rule), docs/principles.md, and `specs-check`.

The flows run on real git repos in a temporary folder (a bare `origin`, the main checkout, the job's worktree) with
a stub `gh` first on PATH, nothing published (FACTORY_PUBLISH_DRY_RUN=1). The agents are played the way SKILL.md
section 3 drives them: each agent's file written, then the factory command.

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
spec = importlib.util.spec_from_file_location("factory", SCRIPT)
factory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(factory)

CFG = json.loads((SCRIPT.parents[1] / "templates" / "config.json").read_text())

FEATURE = """---
title: Theme switch
status: ready
component: ui
{extra}---

## What
A theme switch.

## Why
Eyes.

## Done when
- `cat app.txt` prints `theme: dark`
- The README names the theme
"""

SPEC = """# Theme

## Requirements
1. The app's theme is dark.
2. The README names the theme.
3. Close the feature file.

## Acceptance criteria
1. [R1] `cat app.txt` prints theme: dark
2. [R2] README.md contains "dark"

## Coverage
- D1: criteria 1
- D2: criteria 2
- R3: no criterion: factory.py closes it

## Spec changes
{changes}
"""

ADDED = """### ADDED R-ui-001 Dark theme
The app SHALL show the dark theme.
- Scenario: given the app starts, when it reads app.txt, then the theme is dark
- Check: `cat app.txt`
- Criteria: 1
"""

LIVING = """# ui: specs

## Summary
- What ui does.

## Requirements

### R-ui-001 Light theme
The app SHALL show the light theme.
- Scenario: given the app starts, then it is light
- Check: `cat app.txt`
- Source: job 000-start, 2026-12-01

### R-ui-002 Font
The app SHALL use one font.
- Scenario: given any page, then one font shows
- Check: tests/test_font.py
- Source: job 000-start, 2026-12-01
"""

PLAN = """# Plan

## Approach
Edit app.txt.

## Files to change
- app.txt

## Data and contracts
None.

## Risks and rollback
Revert the commit.

## How it is tested
- Criterion 1: `cat app.txt`
- Criterion 2: `grep dark README.md`
"""

INTAKE = "DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n{head}\n## Summary\n- ok\n\n## Scope\n- dark\n"


def run(cwd, *args):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(f"{' '.join(args)}: {r.stderr or r.stdout}")
    return r.stdout.strip()


class Consistency(unittest.TestCase):
    def problems(self, spec_text, feature=None, cfg=CFG, root=None):
        return factory.spec_done_problems(spec_text, FEATURE.format(extra="") if feature is None else feature, cfg, root)

    def test_good_spec(self):
        self.assertEqual(self.problems(SPEC.format(changes="None.")), [])
        self.assertEqual(self.problems(SPEC.format(changes=ADDED)), [])

    def test_criterion_without_requirement(self):
        bad = SPEC.format(changes="None.").replace("1. [R1] `cat", "1. `cat")
        out = " ".join(self.problems(bad))
        self.assertIn("criterion 1 cites no requirement", out)
        self.assertIn("requirement 1 has no criterion", out)

    def test_unknown_requirement_and_criterion(self):
        bad = SPEC.format(changes="None.").replace("[R2]", "[R7]").replace("- D2: criteria 2", "- D2: criteria 9")
        out = " ".join(self.problems(bad))
        self.assertIn("cites R7", out)
        self.assertIn("D2 names criterion 9", out)

    def test_done_when_not_covered(self):
        bad = SPEC.format(changes="None.").replace("- D2: criteria 2\n", "")
        self.assertIn("Done when check 2", " ".join(self.problems(bad)))
        ok = SPEC.format(changes="None.").replace("- D2: criteria 2", "- D2: out of scope: the README is another job")
        self.assertEqual(self.problems(ok), [])
        empty_reason = SPEC.format(changes="None.").replace("- D2: criteria 2", "- D2: out of scope:")
        self.assertIn("without a reason", " ".join(self.problems(empty_reason)))

    def test_subtasks_are_the_checks(self):
        feature = FEATURE.format(extra="subtasks: [one]\n")
        self.assertIn("names D2, but the feature has 1", " ".join(self.problems(SPEC.format(changes="None."),
                                                                                 feature)))

    def test_spec_changes_required_when_specs_on(self):
        no_section = SPEC.format(changes="None.").replace("## Spec changes\nNone.\n", "")
        self.assertIn("no `## Spec changes`", " ".join(self.problems(no_section)))
        off = {**CFG, "specs": {"enabled": False}}
        self.assertEqual(self.problems(no_section, cfg=off), [])

    def test_spec_change_shape(self):
        bad = ADDED.replace("SHALL", "will").replace("- Check: `cat app.txt`\n", "").replace("- Criteria: 1\n", "")
        out = " ".join(self.problems(SPEC.format(changes=bad)))
        self.assertIn("no statement with SHALL", out)
        self.assertIn("no `- Check:", out)
        self.assertIn("no `- Criteria:", out)
        removed = "### REMOVED R-ui-002 Font\n"
        self.assertIn("no `- Reason:", " ".join(self.problems(SPEC.format(changes=removed))))
        self.assertIn("not a requirement id", " ".join(self.problems(SPEC.format(changes="### ADDED ui-1 X\n"))))
        self.assertIn("names criterion 5", " ".join(self.problems(SPEC.format(changes=ADDED.replace(
            "Criteria: 1", "Criteria: 5")))))

    def test_spec_changes_against_the_living_specs(self):
        with TemporaryDirectory() as tmp:
            (Path(tmp) / "docs" / "specs").mkdir(parents=True)
            (Path(tmp) / "docs" / "specs" / "ui.md").write_text(LIVING)
            out = " ".join(self.problems(SPEC.format(changes=ADDED), root=tmp))
            self.assertIn("ADDED R-ui-001, but docs/specs/ui.md has it", out)
            modified = ADDED.replace("ADDED R-ui-001", "MODIFIED R-ui-001")
            self.assertEqual(self.problems(SPEC.format(changes=modified), root=tmp), [])
            gone = ADDED.replace("ADDED R-ui-001", "MODIFIED R-ui-009")
            self.assertIn("no live requirement", " ".join(self.problems(SPEC.format(changes=gone), root=tmp)))


class LivingSpecs(unittest.TestCase):
    def test_parse_spec_file(self):
        reqs, order, problems = factory.parse_spec_file(LIVING, "ui")
        self.assertEqual(order, ["R-ui-001", "R-ui-002"])
        self.assertEqual(problems, [])
        _, _, problems = factory.parse_spec_file(LIVING.replace("R-ui-002", "R-ui-001"), "ui")
        self.assertIn("there twice", " ".join(problems))
        _, _, problems = factory.parse_spec_file(LIVING, "api")
        self.assertIn("belongs to component ui", " ".join(problems))
        self.assertEqual(factory.spec_id_parts("R-portfolio-map-012"), ("portfolio-map", 12))

    def test_apply_added_modified_removed(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            changes, _, problems = factory.parse_spec_changes(SPEC.format(changes=ADDED + "\n" + ADDED.replace(
                "R-api-001", "x").replace("R-ui-001", "R-api-001").replace("Criteria: 1", "Criteria: 2")))
            self.assertEqual(problems, [])
            applied, skipped, touched = factory.apply_spec_changes(root, CFG, changes, {1}, "job 001-theme, PR #7")
            self.assertEqual(applied, ["R-ui-001"])
            self.assertEqual(skipped, [("R-api-001", "criteria 2 not ticked by QA")])
            self.assertEqual(touched, ["docs/specs/ui.md"])
            text = (root / "docs/specs/ui.md").read_text()
            self.assertIn("### R-ui-001 Dark theme\nThe app SHALL show the dark theme.", text)
            self.assertIn("- Source: job 001-theme, PR #7", text)
            self.assertNotIn("Criteria:", text)
            self.assertEqual(factory.parse_spec_file(text, "ui")[2], [])
            # Modified keeps its source and adds a Modified line; removed keeps its heading.
            more = ("### MODIFIED R-ui-001\nThe app SHALL show the dark theme by default.\n- Scenario: given a new "
                    "user, then dark\n- Check: `cat app.txt`\n- Criteria: 1\n")
            changes, _, _ = factory.parse_spec_changes("## Spec changes\n" + more)
            factory.apply_spec_changes(root, CFG, changes, None, "job 002-x")
            text = (root / "docs/specs/ui.md").read_text()
            self.assertIn("### R-ui-001 Dark theme\nThe app SHALL show the dark theme by default.", text)
            self.assertIn("- Source: job 001-theme, PR #7\n- Modified: job 002-x", text)
            changes, _, _ = factory.parse_spec_changes("## Spec changes\n### REMOVED R-ui-001\n- Reason: replaced\n")
            factory.apply_spec_changes(root, CFG, changes, set(), "job 003-y")
            reqs, _, problems = factory.parse_spec_file((root / "docs/specs/ui.md").read_text(), "ui")
            self.assertEqual(problems, [])
            self.assertTrue(reqs["R-ui-001"]["removed"])
            self.assertIn("- Removed: job 003-y: replaced", (root / "docs/specs/ui.md").read_text())

    def test_check_targets(self):
        with TemporaryDirectory() as tmp:
            (Path(tmp) / "tests").mkdir()
            (Path(tmp) / "tests" / "test_font.py").write_text("")
            self.assertTrue(factory.check_target_exists(tmp, "tests/test_font.py::test_one"))
            self.assertFalse(factory.check_target_exists(tmp, "tests/test_gone.py"))
            self.assertTrue(factory.check_target_exists(tmp, "npm test -- theme"))


class PlanAndPrinciples(unittest.TestCase):
    def test_plan_problems(self):
        spec_text = SPEC.format(changes="None.")
        self.assertEqual(factory.plan_problems(PLAN, spec_text), [])
        out = " ".join(factory.plan_problems(PLAN.replace("- Criterion 2: `grep dark README.md`\n", "")
                                             .replace("## Risks and rollback\nRevert the commit.\n", ""), spec_text))
        self.assertIn("doesn't map criteria 2", out)
        self.assertIn("## Risks and rollback", out)

    def test_plan_wanted(self):
        self.assertTrue(factory.plan_wanted("complex", CFG))
        self.assertFalse(factory.plan_wanted("standard", CFG))
        self.assertTrue(factory.plan_wanted("standard", {**CFG, "plan": {"standard": True}}))
        self.assertFalse(factory.plan_wanted("quick", {**CFG, "plan": {"standard": True}}))
        self.assertEqual(factory.TRANSITIONS["plan"], {"build", "critique", "needs-human", "rejected"})
        self.assertEqual(factory.STEPS["plan"], "planner")
        self.assertEqual(factory.PUBLIC_STAGE["plan"], "spec")

    def test_principles(self):
        rules, problems = factory.parse_principles("# P\n\n- P-1 No secrets in the repo.\n- P-2: Merges deploy.\n")
        self.assertEqual((len(rules), problems), (2, []))
        _, problems = factory.parse_principles("- P-1 a\n- P-3 b\n")
        self.assertIn("P-1, P-3", problems[0])
        _, problems = factory.parse_principles("".join(f"- P-{i} r\n" for i in range(1, 18)), 15)
        self.assertIn("at most 15", problems[0])
        decision = "RECOMMEND\n\n## Summary\n- ok\n\n## Principles\n- P-1 kept\n- P-2 broken: deploys on merge\n"
        self.assertEqual(factory.broken_principles(decision), ["- P-2 broken: deploys on merge"])
        self.assertEqual(factory.broken_principles("RECOMMEND\n\n## Principles\nNone broken.\n"), [])

    def test_bug_helpers(self):
        build = "STATUS: READY\n\n## Reproduce test\n- Command: `bash test.sh`\n- Commit: abc1234\n"
        self.assertEqual(factory.reproduce_test(build), ("bash test.sh", "abc1234"))
        self.assertEqual(factory.reproduce_test("STATUS: READY\n"), (None, None))
        self.assertEqual(factory.bug_verdict("QA: PASS\nBUG: verified\n\n## Summary\n"), "verified")
        self.assertIsNone(factory.bug_verdict("QA: PASS\n"))
        self.assertEqual(factory.job_type({"type": "Bug"}), "bug")
        self.assertEqual(factory.job_type({}), "feature")
        self.assertTrue(factory.type_problems({"type": "chore"}))
        self.assertEqual(factory.type_problems({"type": "bug"}), [])


GH_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$GH_LOG"
case "$1 $2" in
  "repo view") echo "o/r" ;;
  "pr list") echo "" ;;
  "pr create") echo "https://github.com/o/r/pull/7" ;;
  "api user") echo "owner" ;;
esac
exit 0
"""


class Repo(unittest.TestCase):
    """A repo set up for the factory: feature 001 (component ui) ready on origin/main, app.txt light, a README."""

    CONFIG = {}
    FILES = {}

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        bin_dir = t / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(GH_STUB)
        (bin_dir / "gh").chmod(0o755)
        install_clean_gitleaks(bin_dir)
        self.gh_log = t / "gh.log"
        self.gh_log.write_text("")
        env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "GH_LOG": str(self.gh_log),
               "XDG_CACHE_HOME": str(t / "cache"), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
               "FACTORY_PUBLISH_DRY_RUN": "1",
               "GIT_AUTHOR_NAME": "Owner", "GIT_AUTHOR_EMAIL": "owner@example.invalid",
               "GIT_COMMITTER_NAME": "Owner", "GIT_COMMITTER_EMAIL": "owner@example.invalid"}
        patch_env = mock.patch.dict(os.environ, env)
        patch_env.start()
        self.addCleanup(patch_env.stop)
        origin = t / "origin.git"
        run(t, "git", "init", "-q", "--bare", "-b", "main", str(origin))
        self.repo = t / "repo"
        run(t, "git", "clone", "-q", str(origin), str(self.repo))
        run(self.repo, "git", "checkout", "-q", "-b", "main")
        files = {".factory/checks.sh": "#!/usr/bin/env bash\nset -e\ntest -f app.txt\n",
                 ".factory/.gitignore": "jobs/\n",
                 ".factory/config.json": json.dumps({"recovery": {"backoff_minutes": [0]}, **self.CONFIG}),
                 "docs/features/001-theme.md": FEATURE.format(extra=""),
                 "app.txt": "theme: light\n", "README.md": "# App\n", "AGENTS.md": "# Agents\n", **self.FILES}
        for path, text in files.items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(text)
        run(self.repo, "git", "add", ".")
        run(self.repo, "git", "commit", "-q", "-m", "Start")
        run(self.repo, "git", "push", "-q", "-u", "origin", "main")
        patch_repo = mock.patch.object(factory, "REPO", self.repo)
        patch_repo.start()
        self.addCleanup(patch_repo.stop)
        self.d = self.repo / ".factory" / "jobs" / "001-theme"

    def tearDown(self):
        self.assertNotRegex(self.gh_log.read_text(), r"(^|\s)pr\s+merge\b")

    def cmd(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(sys, "stdin", io.StringIO(stdin)):
            code = factory.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def ok(self, *argv, stdin=""):
        code, out, err = self.cmd(*argv, stdin=stdin)
        self.assertEqual(code, 0, f"{argv}: {out}{err}")
        return out

    def refused(self, *argv):
        code, out, err = self.cmd(*argv)
        self.assertEqual(code, 1, f"{argv} was not refused: {out}")
        return err

    def job(self):
        return json.loads((self.d / "job.json").read_text())

    def wt(self):
        return Path(self.job()["worktree"])

    def set_feature(self, text):
        (self.repo / "docs/features/001-theme.md").write_text(text)
        run(self.repo, "git", "commit", "-q", "-am", "Feature")
        run(self.repo, "git", "push", "-q", "origin", "main")

    def to_spec(self, tier="standard", head=""):
        self.ok("create", "1")
        (self.d / "intake.md").write_text(INTAKE.format(head=f"TIER: {tier}\n{head}"))
        self.ok("advance", "1", "spec")

    def build(self, extra_md=""):
        wt = self.wt()
        (wt / "app.txt").write_text("theme: dark\n")
        (wt / "README.md").write_text("# App\nTheme: dark\n")
        run(wt, "git", "commit", "-q", "-am", "Dark theme")
        (self.d / "build.md").write_text("STATUS: READY\n\n## Summary\n- dark\n" + extra_md)

    def qa(self, bug=None, ticks=("x", "x")):
        n = self.job()["round"]
        crits = factory.numbered((self.d / "spec.md").read_text(), "Acceptance criteria")
        (self.d / f"round-{n}" / "qa.md").write_text(
            f"QA: {'PASS' if all(t == 'x' for t in ticks) else 'FAIL'}\n" + (f"BUG: {bug}\n" if bug else "")
            + "\n## Summary\n- ok\n\n## Acceptance criteria\n"
            + "".join(f"{i}. [{ticks[i - 1]}] {c} — checked: ok\n" for i, c in enumerate(crits, start=1))
            + "\n## Feature sub-tasks\n1. [x] dark — criteria 1\n2. [x] readme — criteria 2\n"
            + "\n## Failures\nNone.\n")

    def review_and_approve(self, decision="RECOMMEND\n\n## Summary\n- ok\n"):
        n = self.job()["round"]
        for lens in self.job()["reviewers"]:
            (self.d / f"round-{n}" / f"review-{lens}.md").write_text("VERDICT: PASS\n\n## Summary\n- ok\n")
        self.ok("review-done", "1")
        if self.job()["stage"] == "insights":
            (self.d / "insights.md").write_text("INSIGHTS: NONE\n\n## Summary\n- nothing\n")
            self.ok("insights-done", "1")
        (self.d / "decision.md").write_text(decision)
        return self.ok("finish", "1")


class SpecsFlow(Repo):
    FILES = {"docs/project.yaml": "components:\n  - id: ui\n    paths: [app.txt]\n"}

    def test_consistency_refuses_then_living_spec_merged_at_finish(self):
        self.to_spec()
        prompt = self.ok("prompt", "1", "spec-writer")
        self.assertIn("Specs: docs/specs/ in the worktree, component ui (docs/specs/ui.md, not written yet).", prompt)
        (self.d / "spec.md").write_text(SPEC.format(changes=ADDED).replace("[R2] README", "README"))
        err = self.refused("advance", "1", "build")
        self.assertIn("consistency check", err)
        self.assertIn("criterion 2 cites no requirement", err)
        self.assertEqual(self.job()["stage"], "spec")
        self.refused("spec-check", "1")
        (self.d / "spec.md").write_text(SPEC.format(changes=ADDED))
        self.assertIn("passes the consistency check", self.ok("spec-check", "1"))
        self.ok("advance", "1", "build")
        self.build()
        self.ok("advance", "1", "gate")
        self.assertIn("→ qa", self.ok("gate", "1"))
        self.qa()
        self.ok("qa-done", "1")
        out = self.review_and_approve()
        self.assertIn("RECOMMEND → recommended", out)
        data = self.job()
        self.assertEqual(data["spec_changes"], {"applied": ["R-ui-001"], "skipped": []})
        spec_file = self.wt() / "docs/specs/ui.md"
        self.assertIn("### R-ui-001 Dark theme", spec_file.read_text())
        self.assertIn("- Source: job 001-theme, PR #7", spec_file.read_text())
        self.assertIn("Specs: R-ui-001", run(self.wt(), "git", "log", "-1", "--format=%s"))
        self.assertEqual(run(self.wt(), "git", "status", "--porcelain"), "")
        origin_head = run(self.repo, "git", "ls-remote", "origin", data["branch"]).split()[0]
        self.assertEqual(origin_head, run(self.wt(), "git", "rev-parse", "HEAD"))  # pushed
        self.assertIn("Specs updated in `docs/specs/`: R-ui-001.", factory.spec_lines(data, CFG))  # the PR comment
        payload = factory.status_payload(data, 3, None, "now", None)
        self.assertEqual(payload["spec_changes"], ["R-ui-001"])
        # The living spec now passes specs-check in the job's checkout.
        with mock.patch.object(factory, "REPO", self.wt()):
            self.assertIn("1 live requirement(s)", self.ok("specs-check"))

    def test_unticked_change_left_out(self):
        self.to_spec()
        two = ADDED + "\n" + ADDED.replace("R-ui-001 Dark theme", "R-ui-002 README").replace("Criteria: 1",
                                                                                             "Criteria: 2")
        (self.d / "spec.md").write_text(SPEC.format(changes=two))
        self.ok("advance", "1", "build")
        self.build()
        self.ok("advance", "1", "gate")
        self.ok("gate", "1")
        self.qa()
        self.ok("qa-done", "1")
        # QA's last report ticks only criterion 1 (as if criterion 2 had been dropped from the round's report).
        n = self.job()["round"]
        qa = (self.d / f"round-{n}" / "qa.md").read_text().replace("2. [x]", "2. [ ]")
        (self.d / f"round-{n}" / "qa.md").write_text(qa)
        self.review_and_approve()
        self.assertEqual(self.job()["spec_changes"]["applied"], ["R-ui-001"])
        self.assertIn("R-ui-002: criteria 2 not ticked by QA", self.job()["spec_changes"]["skipped"][0])
        self.assertNotIn("R-ui-002", (self.wt() / "docs/specs/ui.md").read_text())

    def test_specs_check_and_drift_warning(self):
        (self.repo / "docs/specs").mkdir(parents=True)
        (self.repo / "docs/specs/ui.md").write_text(LIVING)
        err = self.refused("specs-check")
        self.assertIn("R-ui-002's check `tests/test_font.py` names a file that doesn't exist", err)
        (self.repo / "tests").mkdir()
        (self.repo / "tests/test_font.py").write_text("")
        self.assertIn("2 live requirement(s), 0 removed, no problems", self.ok("specs-check"))
        run(self.repo, "git", "add", ".")
        run(self.repo, "git", "commit", "-q", "-m", "Specs")
        run(self.repo, "git", "checkout", "-q", "-b", "change")
        (self.repo / "app.txt").write_text("theme: blue\n")
        run(self.repo, "git", "commit", "-q", "-am", "Blue")
        out = self.ok("specs-check", "--base", "main")
        self.assertIn("WARNING: the branch changes ui's code (app.txt) but not docs/specs/ui.md", out)
        self.assertEqual(self.cmd("specs-check", "--nope")[0], 1)

    def test_init_specs(self):
        out = self.ok("init", "--specs")
        self.assertIn("docs/specs/README.md", out)
        self.assertTrue((self.repo / "docs/principles.md").exists())
        self.assertIn("principle(s)", self.ok("principles-check"))
        self.assertIn("already there", self.ok("init", "--specs"))


class PlanFlow(Repo):
    def test_complex_goes_through_the_planner(self):
        self.to_spec("complex", "\n## Tier\nTwo files.\n")
        self.assertEqual(self.job()["plan"], {"wanted": True, "stale": True, "passes": 0})
        (self.d / "spec.md").write_text(SPEC.format(changes="None."))
        self.assertIn("plan (start the planner)", self.ok("advance", "1", "build"))
        self.assertEqual(self.job()["stage"], "plan")
        planner = self.ok("prompt", "1", "planner")
        self.assertIn("Tier: complex.", planner)
        self.assertNotIn("Round:", planner)
        self.assertEqual(factory.step_line(self.job(), "planner"), "Write the plan.")
        self.assertIn("plan.md is missing", self.refused("advance", "1", "build"))
        (self.d / "plan.md").write_text(PLAN.replace("- Criterion 2: `grep dark README.md`\n", ""))
        self.assertIn("doesn't map criteria 2", self.refused("advance", "1", "build"))
        (self.d / "plan.md").write_text(PLAN)
        self.assertIn("critique (pass 1 of 1", self.ok("advance", "1", "build"))
        self.assertIn("Plan: plan.md.", self.ok("prompt", "1", "spec-critic"))
        (self.d / "critique.md").write_text("CRITIQUE: REVISE\n\n## Summary\n- x\n\n## Findings\n"
                                            "- S-1 [contradiction] R1 changes R-ui-001. Fix: add MODIFIED.\n")
        self.assertIn("REVISE", self.ok("critique-done", "1"))
        self.assertTrue(self.job()["plan"]["stale"])
        (self.d / "spec.md").write_text(SPEC.format(changes="None.") + "\n## Critique\n- S-1 not taken: no spec yet\n")
        self.assertIn("revise the plan with critique.md", self.ok("advance", "1", "build"))
        self.assertEqual(factory.step_line(self.job(), "planner"), "Revise the plan. Reason: critique.md.")
        self.assertEqual(self.ok("advance", "1", "build").strip(), "001-theme: build")  # one critic pass: done
        self.assertEqual(self.job()["plan"], {"wanted": True, "stale": False, "passes": 2})
        self.assertIn("Plan: plan.md.", self.ok("prompt", "1", "builder"))
        self.build()
        self.assertIn("Plan deviations", self.refused("advance", "1", "gate"))
        (self.d / "build.md").write_text("STATUS: READY\n\n## Summary\n- dark\n\n## Plan deviations\nNone.\n")
        self.ok("advance", "1", "gate")

    def test_standard_with_plan_standard(self):
        (self.repo / ".factory/config.json").write_text(json.dumps({"plan": {"standard": True}}))
        self.to_spec()
        (self.d / "spec.md").write_text(SPEC.format(changes="None."))
        self.ok("advance", "1", "build")
        (self.d / "plan.md").write_text(PLAN)
        self.assertEqual(self.ok("advance", "1", "build").strip(), "001-theme: build")  # no critic on standard

    def test_standard_has_no_plan(self):
        self.to_spec()
        self.assertNotIn("plan", self.job())
        (self.d / "spec.md").write_text(SPEC.format(changes="None."))
        self.assertEqual(self.ok("advance", "1", "build").strip(), "001-theme: build")


class BugFlow(Repo):
    FILES = {"test_dark.sh": "#!/usr/bin/env bash\ngrep -q 'theme: dark' app.txt\n"}

    def bug_job(self):
        self.set_feature(FEATURE.format(extra="type: bug\n"))
        self.to_spec()
        self.assertEqual(self.job()["type"], "bug")
        self.assertIn("Type: bug.", self.ok("prompt", "1", "spec-writer"))
        (self.d / "spec.md").write_text(SPEC.format(changes="None."))
        self.ok("advance", "1", "build")

    def commit(self, message, **files):
        for name, text in files.items():
            (self.wt() / name).write_text(text)
        run(self.wt(), "git", "add", ".")
        run(self.wt(), "git", "commit", "-q", "-m", message)
        return run(self.wt(), "git", "rev-parse", "HEAD")

    def test_red_then_green(self):
        self.bug_job()
        sha = self.commit("test: reproduce theme", **{"repro.sh": "#!/usr/bin/env bash\nbash test_dark.sh\n"})
        self.commit("Fix theme", **{"app.txt": "theme: dark\n", "README.md": "dark\n"})
        (self.d / "build.md").write_text("STATUS: READY\n\n## Summary\n- fixed\n")
        self.assertIn("Reproduce test", self.refused("advance", "1", "gate"))
        (self.d / "build.md").write_text("STATUS: READY\n\n## Summary\n- fixed\n\n## Reproduce test\n"
                                         f"- Command: `bash repro.sh`\n- Commit: {sha[:9]}\n")
        self.ok("advance", "1", "gate")
        out = self.ok("gate", "1")
        self.assertIn("gate PASS → qa", out)
        checks = (self.d / "round-1" / "checks.md").read_text()
        self.assertIn("## Bug: red-green", checks)
        self.assertIn("exit 1 (must fail)", checks)
        self.assertIn("exit 0 (must pass)", checks)
        self.assertEqual(run(self.wt(), "git", "branch", "--show-current"), self.job()["branch"])
        # QA must say BUG:; partial escalates at finish.
        self.qa()
        self.assertIn("BUG: verified|partial|failed", self.refused("qa-done", "1"))
        self.qa(bug="partial")
        self.ok("qa-done", "1")
        self.assertEqual(self.job()["bug"], "partial")
        self.assertIn("ESCALATE → needs-human", self.review_and_approve())
        self.assertIn("BUG: partial", (self.d / "decision.md").read_text())
        self.assertEqual(factory.status_payload(self.job(), 3, None, "now", None)["type"], "bug")

    def test_fix_before_test_fails_the_gate(self):
        self.bug_job()
        self.commit("Fix theme", **{"app.txt": "theme: dark\n"})
        sha = self.commit("test: reproduce theme", **{"repro.sh": "#!/usr/bin/env bash\nbash test_dark.sh\n"})
        (self.d / "build.md").write_text("STATUS: READY\n\n## Summary\n- fixed\n\n## Reproduce test\n"
                                         f"- Command: `bash repro.sh`\n- Commit: {sha}\n")
        self.ok("advance", "1", "gate")
        self.assertIn("gate FAIL → build", self.ok("gate", "1"))
        self.assertIn("passes at", (self.d / "round-1" / "checks.md").read_text())

    def test_commit_must_be_on_the_branch(self):
        self.bug_job()
        self.commit("Fix theme", **{"app.txt": "theme: dark\n"})
        base = run(self.repo, "git", "rev-parse", "main")
        (self.d / "build.md").write_text("STATUS: READY\n\n## Summary\n- fixed\n\n## Reproduce test\n"
                                         f"- Command: `bash test_dark.sh`\n- Commit: {base}\n")
        self.ok("advance", "1", "gate")
        self.ok("gate", "1")
        self.assertIn("is not a commit of this branch", (self.d / "round-1" / "checks.md").read_text())

    def test_intake_can_call_it_a_bug(self):
        self.to_spec(head="TYPE: bug\n")
        self.assertEqual(self.job()["type"], "bug")


class PrinciplesFlow(Repo):
    FILES = {"docs/principles.md": "# Principles\n\n- P-1 No secrets in the repo.\n- P-2 A merge to main deploys.\n"}

    def to_approve(self):
        self.to_spec()
        self.assertIn("Principles: docs/principles.md.", self.ok("prompt", "1", "spec-writer"))
        (self.d / "spec.md").write_text(SPEC.format(changes="None."))
        self.ok("advance", "1", "build")
        self.build()
        self.ok("advance", "1", "gate")
        self.ok("gate", "1")
        self.qa()
        self.ok("qa-done", "1")

    def test_decision_needs_principles_and_broken_escalates(self):
        self.to_approve()
        n = self.job()["round"]
        for lens in self.job()["reviewers"]:
            (self.d / f"round-{n}" / f"review-{lens}.md").write_text("VERDICT: PASS\n\n## Summary\n- ok\n")
        self.ok("review-done", "1")
        (self.d / "insights.md").write_text("INSIGHTS: NONE\n\n## Summary\n- nothing\n")
        self.ok("insights-done", "1")
        (self.d / "decision.md").write_text("RECOMMEND\n\n## Summary\n- ok\n")
        self.assertIn("## Principles", self.refused("finish", "1"))
        (self.d / "decision.md").write_text("RECOMMEND\n\n## Summary\n- ok\n\n## Principles\n"
                                            "- P-2 broken: the change deploys a half feature\n")
        self.assertIn("ESCALATE → needs-human", self.ok("finish", "1"))
        self.assertIn("P-2 broken", (self.d / "decision.md").read_text().splitlines()[2])

    def test_none_broken_recommends(self):
        self.to_approve()
        out = self.review_and_approve("RECOMMEND\n\n## Summary\n- ok\n\n## Principles\nNone broken.\n")
        self.assertIn("RECOMMEND → recommended", out)


if __name__ == "__main__":
    unittest.main()
