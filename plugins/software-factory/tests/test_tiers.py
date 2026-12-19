"""Complexity tiers (quick / standard / complex), the spec critic, and referenced files and images in factory.py.

The flows run on real git repos in a temporary folder (a bare `origin`, the main checkout, the job's worktree) with
a stub `gh` first on PATH, nothing published (FACTORY_PUBLISH_DRY_RUN=1) and nothing pushed beyond the bare origin.
The Claude Code path is played the way SKILL.md section 3 drives it (each agent's file written, then the factory
command); the copilot path is `factory.py drive` with a stub `copilot`.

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


def feature(complexity=None, refs=None, extra=""):
    head = "---\ntitle: Theme switch\nstatus: ready\n"
    if complexity:
        head += f"complexity: {complexity}\n"
    if refs is not None:
        head += "references:\n" + "".join(f"  - {r}\n" for r in refs)
    return head + ("---\n\n## What\nA theme switch.\n\n## Why\nEyes.\n\n## Done when\n"
                   "- `cat app.txt` prints `theme: dark`\n- The README names the theme\n" + extra)


INTAKE = "DECISION: ACCEPT\nRISK: {risk}\nSURFACES: {surfaces}\nRESCOPED: no\n{tier}\n## Summary\n- a switch\n\n" \
         "## Scope\n- switch the theme to dark\n\n## Tier\n{reason}\n\n{criteria}## Assumptions\nNone.\n"


def intake(tier="", risk="low", surfaces="none", reason="", criteria=""):
    return INTAKE.format(risk=risk, surfaces=surfaces, tier=f"TIER: {tier}\n" if tier else "", reason=reason,
                         criteria=criteria)


SPEC = "# Theme\n\n## Requirements\n1. Dark theme.\n\n## Acceptance criteria\n1. [R1] `cat app.txt` prints theme: dark\n\n" \
       "## Coverage\n- D1: criteria 1\n- D2: out of scope: the README changes later\n\n## Spec changes\nNone.\n\n" \
       "## Assumptions\nNone.\n"
CRITIQUE_REVISE = """CRITIQUE: REVISE

## Summary
- two gaps

## Findings
- S-1 [edge-case] Criterion 1 misses a missing app.txt. Fix: add a criterion for it.
- S-2 [untestable] Requirement 1 has no check. Fix: name the command.

## Notes
None.
"""
CRITIQUE_OK = "CRITIQUE: OK\n\n## Summary\n- fine\n\n## Findings\n- None.\n"
SPEC_REVISED = SPEC + "\n## Critique\n- S-1 addressed: criterion 2 added\n- S-2 not taken: criterion 1 is the check\n"


class Tiers(unittest.TestCase):
    def test_config_defaults_and_merge(self):
        tc = factory.tier_cfg(CFG)
        self.assertEqual(tc, {"enabled": True, "default": "standard", "quick": {"reviewers": ["code"]},
                              "complex": {"critic_rounds": 1, "reviewers": []}})
        self.assertEqual(CFG["models"]["spec-critic"], "opus")
        tc = factory.tier_cfg({"tiers": {"complex": {"critic_rounds": 2}, "default": "bogus"}})
        self.assertEqual(tc["complex"], {"critic_rounds": 2, "reviewers": []})
        self.assertEqual(tc["quick"], {"reviewers": ["code"]})
        self.assertEqual(tc["default"], "standard")

    def test_hint(self):
        self.assertEqual(factory.tier_hint({"complexity": "Quick"}), "quick")
        self.assertIsNone(factory.tier_hint({"complexity": "huge"}))
        self.assertIsNone(factory.tier_hint({}))

    def test_decide(self):
        d = lambda hint, text, risk="low", surfaces=(), cfg=CFG: factory.decide_tier(hint, text, risk, surfaces, cfg)
        self.assertEqual(d(None, intake())[:2], ("standard", "default"))
        self.assertEqual(d("complex", intake())[:2], ("complex", "hint"))
        self.assertEqual(d(None, intake("quick")), ("quick", "intake", None))
        self.assertEqual(d("quick", intake("quick"))[:2], ("quick", "intake"))
        # Intake may override the hint, with a reason.
        tier, source, reason = d("quick", intake("complex", reason="It changes the data shape."))
        self.assertEqual((tier, source, reason), ("complex", "intake", "It changes the data shape."))
        with self.assertRaisesRegex(factory.Refused, "say why under `## Tier`"):
            d("quick", intake("standard"))
        with self.assertRaisesRegex(factory.Refused, "the tiers are"):
            d(None, intake("huge"))
        # Quick needs low risk and no security surface: refused when intake chose it, downgraded from a hint.
        with self.assertRaisesRegex(factory.Refused, "RISK is medium"):
            d(None, intake("quick"), risk="medium")
        with self.assertRaisesRegex(factory.Refused, "security"):
            d(None, intake("quick"), surfaces=["security"])
        tier, source, reason = d("quick", intake(), risk="high")
        self.assertEqual((tier, source), ("standard", "hint"))
        self.assertIn("RISK is high", reason)
        # Tiers off: always standard.
        self.assertEqual(d("complex", intake("complex"), cfg={"tiers": {"enabled": False}})[:2],
                         ("standard", "config"))

    def test_quick_criteria(self):
        crit = "## Acceptance criteria\n1. `make test` passes\n2. The page shows dark\n\n"
        self.assertEqual(factory.quick_criteria(intake("quick", criteria=crit), feature()),
                         (["`make test` passes", "The page shows dark"], "intake.md's acceptance criteria"))
        items, origin = factory.quick_criteria(intake("quick"), feature())
        self.assertEqual(origin, "the feature's Done when")
        self.assertEqual(items, ["`cat app.txt` prints `theme: dark`", "The README names the theme"])
        self.assertEqual(factory.quick_criteria(intake(), "---\ntitle: x\n---\n\n## What\nx\n"), ([], None))

    def test_quick_spec_reads_as_a_spec(self):
        data = {"id": "001-theme", "title": "Theme switch", "feature_path": "docs/features/001-theme.md"}
        text = factory.quick_spec(data, intake("quick"), feature(), ["one", "two"], "the feature's Done when")
        self.assertEqual(factory.numbered(text, "Acceptance criteria"), ["one", "two"])
        self.assertIn("status: done", text)
        self.assertIn("switch the theme to dark", text)
        self.assertIn("no spec writer ran", text)

    def test_route_by_tier(self):
        cfg = {**CFG, "always_reviewers": ["docs"], "tiers": {"complex": {"reviewers": ["security"]}}}
        job = lambda tier: {"risk": "low", "surfaces": ["ui", "docs"], "tier": tier}
        for tier, want in (("quick", {"code", "docs"}), ("standard", {"code", "ui", "docs"}),
                           ("complex", {"code", "ui", "docs", "security"}), (None, {"code", "ui", "docs"})):
            data = job(tier)
            factory.route(data, cfg)
            self.assertEqual(set(data["reviewers"]), want, tier)
        data = job("quick")
        factory.route(data, {**CFG, "tiers": {"quick": {"reviewers": ["code", "ui"]}}})
        self.assertEqual(set(data["reviewers"]), {"code", "ui"})

    def test_critique_format(self):
        verdict, findings, problems = factory.critique_problems(CRITIQUE_REVISE)
        self.assertEqual((verdict, problems), ("REVISE", []))
        self.assertEqual([(i, k) for i, k, _ in findings], [("S-1", "edge-case"), ("S-2", "untestable")])
        self.assertEqual(factory.critique_problems(CRITIQUE_OK)[2], [])
        bad = {
            "no verdict": CRITIQUE_REVISE.replace("CRITIQUE: REVISE", "Looks risky"),
            "no findings section": "CRITIQUE: OK\n\n## Summary\n- x\n",
            "unknown kind": CRITIQUE_REVISE.replace("[edge-case]", "[style]"),
            "not a finding line": CRITIQUE_REVISE.replace("- S-2 [untestable]", "- S-2 untestable"),
            "out of order": CRITIQUE_REVISE.replace("S-2", "S-3"),
            "revise with none": CRITIQUE_OK.replace("OK", "REVISE"),
            "ok with findings": CRITIQUE_REVISE.replace("REVISE", "OK"),
        }
        for name, text in bad.items():
            self.assertTrue(factory.critique_problems(text)[2], name)

    def test_critique_answers(self):
        self.assertEqual(factory.critique_unanswered(SPEC, ["S-1", "S-2"]), ["S-1", "S-2"])
        self.assertEqual(factory.critique_unanswered(SPEC_REVISED, ["S-1", "S-2"]), [])
        half = SPEC + "\n## Critique\n- S-1 addressed: yes\n- S-2 thought about it\n"
        self.assertEqual(factory.critique_unanswered(half, ["S-1", "S-2"]), ["S-2"])

    def test_transitions_and_status(self):
        self.assertIn("build", factory.TRANSITIONS["intake"])
        self.assertIn("critique", factory.TRANSITIONS["spec"])
        self.assertEqual(factory.TRANSITIONS["critique"], {"spec", "build", "needs-human", "rejected"})
        self.assertEqual(factory.STEPS["critique"], "spec-critic")
        data = {"id": "001-theme", "stage": "critique", "round": 0, "round_start": 0, "tier": "complex"}
        payload = factory.status_payload(data, 3, None, "2026-11-29T10:00:00Z", None)
        self.assertEqual((payload["stage"], payload["tier"], payload["schema"]), ("spec", "complex",
                                                                                  "factory-status/v1"))
        self.assertTrue(factory.status_description(payload, internal="critique").startswith("spec · critique"))
        self.assertNotIn("tier", factory.status_payload({**data, "tier": None}, 3, None, "x", None))

    def test_feature_field_shape(self):
        problems = factory.plan_fields_problems
        self.assertEqual(problems(feature("complex"), factory.frontmatter(feature("complex"))), [])
        self.assertTrue(problems(feature("huge"), factory.frontmatter(feature("huge"))))


class References(unittest.TestCase):
    FILES = ["src/app.py", "src/lib/util.py", "docs/adr/0001.md", "docs/features/001-theme.md",
             "docs/features/assets/001-sketch.png", "docs/features/assets/001-notes.txt",
             "docs/features/assets/002-other.png", "README.md"]

    def test_matches(self):
        m = factory.reference_matches
        self.assertEqual(m("README.md", self.FILES), ["README.md"])
        self.assertEqual(m("./README.md", self.FILES), ["README.md"])
        self.assertEqual(m("src/", self.FILES), ["src/app.py", "src/lib/util.py"])
        self.assertEqual(m("docs/adr", self.FILES), ["docs/adr/0001.md"])
        self.assertEqual(m("src/*.py", self.FILES), ["src/app.py", "src/lib/util.py"])  # * crosses /
        self.assertEqual(m("nope/*.go", self.FILES), [])
        self.assertEqual(m("src/ap", self.FILES), [])

    def test_bad_entries(self):
        for ref in ("/etc/passwd", "~/x", "https://example.com/a.png", "../other/x", "src/../../x"):
            self.assertTrue(factory.bad_reference(ref), ref)
        self.assertIsNone(factory.bad_reference("src/**/*.py"))

    def test_images(self):
        text = feature(extra="\n## Notes\nSee ![sketch](assets/001-sketch.png) and ![web](https://x.test/a.png).\n")
        images, problems = factory.feature_images("001-theme", text, "docs/features/001-theme.md", self.FILES)
        self.assertEqual(images, ["docs/features/assets/001-sketch.png"])
        self.assertEqual(len(problems), 1)
        self.assertIn("001-notes.txt", problems[0])
        text = feature(extra="\n## Notes\n![gone](assets/001-gone.png)\n")
        _, problems = factory.feature_images("001-theme", text, "docs/features/001-theme.md", self.FILES[:5])
        self.assertTrue(any("001-gone.png" in p and "not in the repo" in p for p in problems), problems)

    def test_reference_problems(self):
        ok = feature(refs=["src/app.py", "docs/adr/"])
        self.assertEqual(factory.reference_problems(ok, "001-theme", "docs/features/001-theme.md", self.FILES[:5]), [])
        bad = feature(refs=["src/missing.py", "/abs/path", "lib/*.rs"])
        problems = factory.reference_problems(bad, "001-theme", "docs/features/001-theme.md", self.FILES[:5])
        self.assertEqual(len(problems), 3, problems)
        empty = "---\ntitle: x\nstatus: ready\nreferences: []\n---\n"
        self.assertTrue(factory.reference_problems(empty, "001-x", "docs/features/001-x.md", self.FILES))


GH_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$GH_LOG"
case "$1 $2" in
  "repo view") echo "o/r" ;;
  "pr list") echo "" ;;
  "pr create") echo "https://github.com/o/r/pull/7" ;;
esac
exit 0
"""

# A stand-in for GitHub Copilot CLI that plays each role for the tier flows. The intake's tier comes from STUB_TIER;
# the spec critic asks for one revision; the spec writer answers it when its step line says to revise.
COPILOT_STUB = r'''#!/usr/bin/env python3
import json, os, re, subprocess, sys
from pathlib import Path
argv = sys.argv[1:]
if argv == ["--version"]:
    print("0.0.0-stub"); sys.exit(0)
prompt = argv[argv.index("-p") + 1]
role = argv[argv.index("--agent") + 1].removeprefix("software-factory-")
with Path(os.environ["STUB_LOG"]).open("a") as f:
    f.write(json.dumps({"role": role, "prompt": prompt}) + "\n")
job = Path(re.search(r"Job folder: (\S+)/\. ", prompt).group(1))
rnd = re.search(r"Round: (\d+)", prompt)
rnd = int(rnd.group(1)) if rnd else 0
tier = os.environ.get("STUB_TIER", "standard")
crit = "## Acceptance criteria\n1. `cat app.txt` prints theme: dark\n\n" if tier == "quick" else ""
if role == "intake":
    (job / "intake.md").write_text(f"DECISION: ACCEPT\nRISK: low\nSURFACES: ui\nRESCOPED: no\nTIER: {tier}\n\n"
                                   f"## Summary\n- x\n\n## Scope\n- dark theme\n\n## Tier\nStub.\n\n{crit}"
                                   "## Assumptions\nNone.\n")
elif role == "spec-writer":
    text = ("# Theme\n\n## Requirements\n1. Dark theme.\n\n## Acceptance criteria\n1. [R1] `cat app.txt` prints "
            "theme: dark\n\n## Coverage\n- D1: criteria 1\n- D2: out of scope: later\n\n## Spec changes\nNone.\n")
    if "Revise the spec" in prompt:
        text += "\n## Critique\n- S-1 addressed: kept criterion 1 as the check\n"
    (job / "spec.md").write_text(text)
elif role == "planner":
    (job / "plan.md").write_text("# Plan\n\n## Approach\nEdit app.txt.\n\n## Files to change\n- app.txt\n\n"
                                 "## Data and contracts\nNone.\n\n## Risks and rollback\nRevert.\n\n"
                                 "## How it is tested\n- Criterion 1: `cat app.txt`\n"
                                 + ("\n## Critique\n- S-1: plan unchanged\n" if "Revise the plan" in prompt else ""))
elif role == "spec-critic":
    (job / "critique.md").write_text("CRITIQUE: REVISE\n\n## Summary\n- one gap\n\n## Findings\n"
                                     "- S-1 [gap] Requirement 1 is missing. Fix: add it.\n")
elif role == "builder":
    Path("app.txt").write_text("theme: dark\n")
    subprocess.run(["git", "add", "app.txt"], check=True)
    subprocess.run(["git", "commit", "-q", "-m", "Dark theme"], check=True)
    (job / "build.md").write_text("STATUS: READY\n\n## Summary\n- dark\n\n## Acceptance criteria\n1. [x] dark\n\n"
                                  "## Plan deviations\nNone.\n")
elif role == "qa":
    d = job / f"round-{rnd}"; d.mkdir(exist_ok=True)
    feature = (job / "feature.md").read_text()
    subs = "".join(f"{i}. [x] sub-task — criteria 1\n" for i in range(1, 3)) if "## Done when" in feature else ""
    (d / "qa.md").write_text("QA: PASS\n\n## Summary\n- ok\n\n## Acceptance criteria\n"
                             "1. [x] `cat app.txt` prints theme: dark — `cat app.txt`: theme: dark\n\n"
                             + (f"## Feature sub-tasks\n{subs}\n" if subs else "") + "## Failures\nNone.\n")
elif role == "reviewer":
    lens = re.search(r"Lens: (\w+)", prompt).group(1)
    d = job / f"round-{rnd}"; d.mkdir(exist_ok=True)
    (d / f"review-{lens}.md").write_text("VERDICT: PASS\n\n## Summary\n- fine\n")
elif role == "insights":
    (job / "insights.md").write_text("INSIGHTS: NONE\n\n## Summary\n- nothing\n")
elif role == "approver":
    (job / "decision.md").write_text("RECOMMEND\n\n## Summary\n- ok\n")
print(json.dumps({"type": "result"}))
'''


def run(cwd, *args):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(f"{' '.join(args)}: {r.stderr or r.stdout}")
    return r.stdout.strip()


class Repo(unittest.TestCase):
    """A repo set up for the factory, with feature 001 (and its image) ready on origin/main."""

    FEATURE_EXTRA = "\n## Notes\nThe sketch: ![sketch](assets/001-sketch.png)\n"

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        bin_dir = t / "bin"
        bin_dir.mkdir()
        for name, text in (("gh", GH_STUB), ("copilot", COPILOT_STUB)):
            (bin_dir / name).write_text(text)
            (bin_dir / name).chmod(0o755)
        install_clean_gitleaks(bin_dir)
        self.gh_log, self.stub_log = t / "gh.log", t / "copilot.log"
        self.gh_log.write_text("")
        home = t / "copilot-home"
        home.mkdir()
        (home / "settings.json").write_text('{"includeCoAuthoredBy": false}')
        env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "GH_LOG": str(self.gh_log), "STUB_LOG": str(self.stub_log),
               "FACTORY_COPILOT": str(bin_dir / "copilot"), "COPILOT_HOME": str(home),
               "COPILOT_GITHUB_TOKEN": "test-token", "XDG_CACHE_HOME": str(t / "cache"),
               "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "FACTORY_PUBLISH_DRY_RUN": "1",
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
                 ".factory/config.json": json.dumps({"recovery": {"backoff_minutes": [0]}}),
                 "docs/features/001-theme.md": feature(refs=["src/app.py", "docs/adr/"], extra=self.FEATURE_EXTRA),
                 "docs/features/assets/001-sketch.png": "png", "docs/adr/0001-x.md": "# x\n",
                 "src/app.py": "print('hi')\n", "app.txt": "theme: light\n", "AGENTS.md": "# Agents\n"}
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

    def job(self):
        return json.loads((self.d / "job.json").read_text())

    def set_feature(self, text):
        (self.repo / "docs/features/001-theme.md").write_text(text)
        run(self.repo, "git", "commit", "-q", "-am", "Feature")
        run(self.repo, "git", "push", "-q", "origin", "main")

    # The Claude Code path: what the agents would write, then the commands SKILL.md section 3 runs.
    def build_and_review(self):
        wt = Path(self.job()["worktree"])
        (wt / "app.txt").write_text("theme: dark\n")
        run(wt, "git", "commit", "-q", "-am", "Dark theme")
        (self.d / "build.md").write_text("STATUS: READY\n\n## Summary\n- dark\n")
        self.ok("advance", "1", "gate")
        self.assertIn("→ qa", self.ok("gate", "1"))
        crits = factory.numbered((self.d / "spec.md").read_text(), "Acceptance criteria")
        subs = factory.feature_subtasks((self.d / "feature.md").read_text())
        (self.d / "round-1" / "qa.md").write_text(
            "QA: PASS\n\n## Summary\n- ok\n\n## Acceptance criteria\n"
            + "".join(f"{i}. [x] {c} — checked: ok\n" for i, c in enumerate(crits, start=1))
            + "\n## Feature sub-tasks\n" + "".join(f"{i}. [x] {s} — criteria 1\n" for i, s in enumerate(subs, start=1))
            + "\n## Failures\nNone.\n")
        self.assertIn("→ review", self.ok("qa-done", "1"))
        for lens in self.job()["reviewers"]:
            (self.d / "round-1" / f"review-{lens}.md").write_text("VERDICT: PASS\n\n## Summary\n- ok\n")
        self.ok("review-done", "1")


class ClaudePath(Repo):
    def test_create_records_hint_references_and_images(self):
        self.set_feature(feature("quick", refs=["src/app.py", "docs/adr/"], extra=self.FEATURE_EXTRA))
        self.ok("create", "1")
        data = self.job()
        self.assertEqual((data["tier_hint"], data["tier"]), ("quick", None))
        self.assertEqual(data["references"], ["src/app.py", "docs/adr/"])
        self.assertEqual(data["images"], ["docs/features/assets/001-sketch.png"])
        prompt = self.ok("prompt", "1", "intake")
        self.assertIn("Complexity hint: quick.", prompt)
        self.assertIn("References: src/app.py, docs/adr/.", prompt)
        self.assertIn("Images: docs/features/assets/001-sketch.png.", prompt)
        self.assertNotIn("Tier:", prompt.splitlines()[0])

    def test_quick_skips_the_spec_writer(self):
        self.set_feature(feature("quick", refs=["src/app.py"], extra=self.FEATURE_EXTRA))
        self.ok("create", "1")
        (self.d / "intake.md").write_text(intake("quick", surfaces="ui, docs"))
        out = self.ok("advance", "1", "spec")
        self.assertIn("build (tier quick: spec.md from the feature's Done when, no spec-writer)", out)
        data = self.job()
        self.assertEqual((data["stage"], data["tier"], data["tier_source"]), ("build", "quick", "intake"))
        self.assertEqual(set(data["reviewers"]), {"code"})  # ui and docs were flagged; quick keeps code only
        spec_text = (self.d / "spec.md").read_text()
        self.assertEqual(factory.numbered(spec_text, "Acceptance criteria"),
                         ["`cat app.txt` prints `theme: dark`", "The README names the theme"])
        self.assertNotIn("spec", [h["stage"] for h in data["history"]])
        builder = self.ok("prompt", "1", "builder")
        self.assertIn("Tier: quick.", builder)
        self.assertIn("References: src/app.py.", builder)
        self.build_and_review()
        self.assertEqual(self.job()["stage"], "insights")
        self.assertEqual(sorted(p.name for p in (self.d / "round-1").glob("review-*.md")), ["review-code.md"])

    def test_quick_with_intake_criteria_and_downgrades(self):
        self.ok("create", "1")
        crit = "## Acceptance criteria\n1. `cat app.txt` prints theme: dark\n\n"
        (self.d / "intake.md").write_text(intake("quick", criteria=crit))
        self.ok("advance", "1", "spec")
        self.assertEqual(factory.numbered((self.d / "spec.md").read_text(), "Acceptance criteria"),
                         ["`cat app.txt` prints theme: dark"])

    def test_quick_refused_when_intake_cannot_justify_it(self):
        self.ok("create", "1")
        (self.d / "intake.md").write_text(intake("quick", risk="high"))
        code, _, err = self.cmd("advance", "1", "spec")
        self.assertEqual(code, 1)
        self.assertIn("RISK is high", err)
        self.assertEqual(self.job()["stage"], "intake")

    def test_hint_quick_without_criteria_runs_standard(self):
        self.set_feature("---\ntitle: Theme switch\nstatus: ready\ncomplexity: quick\n---\n\n## What\nx\n")
        self.ok("create", "1")
        (self.d / "intake.md").write_text(intake())
        self.assertIn("spec", self.ok("advance", "1", "spec"))
        data = self.job()
        self.assertEqual((data["stage"], data["tier"], data["tier_source"]), ("spec", "standard", "hint"))
        self.assertIn("acceptance criteria", data["tier_reason"])

    def test_standard_is_unchanged(self):
        self.ok("create", "1")
        (self.d / "intake.md").write_text(intake(surfaces="ui"))
        self.ok("advance", "1", "spec")
        self.assertEqual((self.job()["stage"], self.job()["tier"]), ("spec", "standard"))
        (self.d / "spec.md").write_text(SPEC)
        self.assertEqual(self.ok("advance", "1", "build").strip(), "001-theme: build")
        self.assertEqual(set(self.job()["reviewers"]), {"code", "ui"})

    def test_complex_gets_a_critique_round(self):
        # The critique round alone (no planner): plan.complex off. tests/test_specs_design.py covers the plan step.
        (self.repo / ".factory" / "config.json").write_text(json.dumps({"plan": {"complex": False}}))
        self.set_feature(feature("quick", extra=self.FEATURE_EXTRA))
        self.ok("create", "1")
        (self.d / "intake.md").write_text(intake("complex", reason="Several components change."))
        self.ok("advance", "1", "spec")
        data = self.job()
        self.assertEqual((data["stage"], data["tier"], data["tier_reason"]),
                         ("spec", "complex", "Several components change."))
        self.assertIn("Tier: complex.", self.ok("prompt", "1", "spec-writer"))
        (self.d / "spec.md").write_text(SPEC)
        self.assertIn("critique (pass 1 of 1", self.ok("advance", "1", "build"))
        self.assertEqual(self.job()["stage"], "critique")
        critic = self.ok("prompt", "1", "spec-critic")
        self.assertIn("Tier: complex.", critic)
        self.assertIn("Images: docs/features/assets/001-sketch.png.", critic)
        self.assertNotIn("Round:", critic)
        self.assertEqual(factory.step_line(self.job(), "spec-critic"), "Critique the spec (pass 1).")
        # A bad critique is refused; a REVISE sends the spec back once.
        (self.d / "critique.md").write_text("Looks fine to me.\n")
        self.assertEqual(self.cmd("critique-done", "1")[0], 1)
        (self.d / "critique.md").write_text(CRITIQUE_REVISE)
        self.assertIn("REVISE, 2 finding(s) → spec", self.ok("critique-done", "1"))
        data = self.job()
        self.assertEqual(data["critique"]["open"], ["S-1", "S-2"])
        self.assertEqual(factory.step_line(data, "spec-writer"), "Revise the spec. Reason: critique.md.")
        # The revision must answer each finding.
        code, _, err = self.cmd("advance", "1", "build")
        self.assertEqual(code, 1)
        self.assertIn("S-1, S-2", err)
        (self.d / "spec.md").write_text(SPEC_REVISED)
        self.assertEqual(self.ok("advance", "1", "build").strip(), "001-theme: build")  # bounded: one round
        data = self.job()
        self.assertEqual((data["critique"]["passes"], data["critique"]["open"]), (1, []))
        self.assertTrue((self.d / "critique.md").exists())
        self.assertIn("Tier: complex.", self.ok("prompt", "1", "builder"))
        self.build_and_review()
        self.assertEqual(self.job()["stage"], "insights")

    def test_complex_ok_and_two_rounds(self):
        (self.repo / ".factory" / "config.json").write_text(json.dumps({"tiers": {"complex": {"critic_rounds": 2}},
                                                                     "plan": {"complex": False}}))
        self.ok("create", "1")
        (self.d / "intake.md").write_text(intake("complex"))
        self.ok("advance", "1", "spec")
        (self.d / "spec.md").write_text(SPEC)
        self.ok("advance", "1", "build")
        (self.d / "critique.md").write_text(CRITIQUE_REVISE)
        self.ok("critique-done", "1")
        (self.d / "spec.md").write_text(SPEC_REVISED)
        self.assertIn("critique (pass 2 of 2", self.ok("advance", "1", "build"))
        self.assertTrue((self.d / "critique-1.md").exists())  # the first pass kept, numbered
        self.assertFalse((self.d / "critique.md").exists())
        (self.d / "critique.md").write_text(CRITIQUE_OK)
        self.assertIn("OK, 0 finding(s) → build", self.ok("critique-done", "1"))
        self.assertEqual(self.job()["critique"]["verdicts"], ["REVISE", "OK"])

    def test_check_validates_references_and_images(self):
        out = self.ok("check", "1")
        self.assertIn("complexity: none (intake decides; default standard)", out)
        self.assertIn("references: 2, images: 1", out)
        self.assertIn("References: src/app.py, docs/adr/.", out)
        # A feature file on a branch: checked against the checkout, so a missing image and path are problems.
        path = self.repo / "docs/features/002-more.md"
        path.write_text(feature("complex", refs=["src/gone.py"], extra="\n## Notes\n![x](assets/002-x.png)\n")
                        .replace("Theme switch", "More"))
        code, out, err = self.cmd("check", str(path))
        self.assertEqual(code, 1, out)
        self.assertIn("'src/gone.py' matches no file", out)
        self.assertIn("assets/002-x.png", out)
        self.assertIn("complexity: complex (hint", out)
        (self.repo / "docs/features/assets/002-x.png").write_text("png")  # added in the same PR: not committed yet
        (self.repo / "src/gone.py").write_text("")
        code, out, _ = self.cmd("check", str(path))
        self.assertEqual(code, 0, out)
        self.assertIn("references: 1, images: 1", out)


class CopilotPath(Repo):
    def drive(self, tier):
        self.set_feature(feature(refs=["src/app.py", "docs/adr/"], extra=self.FEATURE_EXTRA)
                         .replace("status: ready\n", "status: ready\nagent: copilot\n"))
        self.ok("create", "1")
        with mock.patch.dict(os.environ, {"STUB_TIER": tier}):
            code, out, err = self.cmd("drive", "1")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.job()["stage"], "recommended", out)
        calls = [json.loads(x) for x in self.stub_log.read_text().splitlines()]
        return [c["role"] for c in calls], calls

    def test_quick(self):
        roles, calls = self.drive("quick")
        self.assertEqual(roles, ["intake", "builder", "qa", "reviewer", "insights", "approver"])
        self.assertEqual(self.job()["tier"], "quick")
        builder = next(c["prompt"] for c in calls if c["role"] == "builder")
        self.assertIn("Tier: quick.", builder)
        self.assertIn("References: src/app.py, docs/adr/.", builder)
        self.assertIn("Images: docs/features/assets/001-sketch.png.", builder)

    def test_standard(self):
        roles, _ = self.drive("standard")
        self.assertEqual(roles, ["intake", "spec-writer", "builder", "qa", "reviewer", "reviewer", "insights",
                                 "approver"])

    def test_complex(self):
        roles, calls = self.drive("complex")
        self.assertEqual(roles, ["intake", "spec-writer", "planner", "spec-critic", "spec-writer", "planner", "builder",
                                 "qa", "reviewer", "reviewer", "insights", "approver"])
        planners = [c["prompt"] for c in calls if c["role"] == "planner"]
        self.assertTrue(planners[0].endswith("Write the plan."))
        self.assertTrue(planners[1].endswith("Revise the plan. Reason: critique.md."))
        self.assertIn("Plan: plan.md.", next(c["prompt"] for c in calls if c["role"] == "builder"))
        writers = [c["prompt"] for c in calls if c["role"] == "spec-writer"]
        self.assertTrue(writers[0].endswith("Write the spec."))
        self.assertTrue(writers[1].endswith("Revise the spec. Reason: critique.md."))
        self.assertTrue((self.d / "critique.md").read_text().startswith("CRITIQUE: REVISE"))
        self.assertTrue((Path(os.environ["COPILOT_HOME"]) / "agents" / "software-factory-spec-critic.agent.md").exists())
        self.assertEqual(self.job()["critique"]["passes"], 1)
        stages = [h["stage"] for h in self.job()["history"] if "event" not in h]
        self.assertEqual(stages[:7], ["intake", "spec", "plan", "critique", "spec", "plan", "build"])
        self.assertEqual(self.job()["plan"], {"wanted": True, "stale": False, "passes": 2})


if __name__ == "__main__":
    unittest.main()
