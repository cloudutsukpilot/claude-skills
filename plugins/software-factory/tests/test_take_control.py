"""Live view and take control (0.20.0): `pause`, the paused-by-owner refusals, `handback` and handover.md, the
driver record, the live registry and the published status.

Each test builds a bare `origin`, the main checkout (factory.REPO) and the job's worktree in a temporary folder, with
a stub `gh` first on PATH; nothing reaches a real remote. The "agent" and its "driver" are `sleep` processes the test
starts, so `pause` stopping them is checked on real processes.

Run: python3 -m unittest discover -s plugins/software-factory/tests
"""

import importlib.util
import io
import json
import os
import socket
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

JOB = "004-dark-mode"
BRANCH = f"factory/{JOB}"
GH_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$GH_LOG"
exit 0
"""
SPEC = "# Dark mode\n\n## Acceptance criteria\n1. The theme is dark\n"


def run(cwd, *args, check=True):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if check and r.returncode:
        raise AssertionError(f"{' '.join(args)}: {r.stderr or r.stdout}")
    return r.stdout.strip()


class Repos(unittest.TestCase):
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
        self.cache = t / "cache"
        env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "GH_LOG": str(self.gh_log),
               "XDG_CACHE_HOME": str(self.cache), "FACTORY_PUBLISH_DRY_RUN": "1",
               "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_AUTHOR_NAME": "Owner", "GIT_AUTHOR_EMAIL": "owner@example.invalid",
               "GIT_COMMITTER_NAME": "Owner", "GIT_COMMITTER_EMAIL": "owner@example.invalid"}
        patch_env = mock.patch.dict(os.environ, env)
        patch_env.start()
        self.addCleanup(patch_env.stop)
        for name, value in (("PAUSE_GRACE", 2.0), ("DRIVING", None)):
            p = mock.patch.object(factory, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.origin = t / "origin.git"
        run(t, "git", "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.repo = t / "repo"
        run(t, "git", "clone", "-q", str(self.origin), str(self.repo))
        run(self.repo, "git", "checkout", "-q", "-b", "main")
        (self.repo / ".factory").mkdir()
        (self.repo / ".factory" / ".gitignore").write_text("jobs/\n")
        (self.repo / "app.txt").write_text("theme: light\n")
        run(self.repo, "git", "add", ".")
        run(self.repo, "git", "commit", "-q", "-m", "Start")
        run(self.repo, "git", "push", "-q", "-u", "origin", "main")
        patch_repo = mock.patch.object(factory, "REPO", self.repo)
        patch_repo.start()
        self.addCleanup(patch_repo.stop)
        self.d = self.repo / ".factory" / "jobs" / JOB
        self.d.mkdir(parents=True)
        (self.d / "spec.md").write_text(SPEC)
        (self.d / "feature.md").write_text("---\ntitle: Dark mode\nstatus: ready\n---\n")
        self.wt = factory.worktree_root() / JOB
        self.procs = []
        self.addCleanup(self._reap)

    def _reap(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait()

    def sleeper(self):
        p = subprocess.Popen(["sleep", "60"])
        self.procs.append(p)
        return p

    def make(self, stage="build", rnd=1, **kw):
        data = {"id": JOB, "title": "Dark mode", "feature_path": "docs/features/004-dark-mode.md", "base": "main",
                "branch": BRANCH, "worktree": str(self.wt), "port": 5140, "stage": stage, "round": rnd,
                "round_start": 0, "reviewers": {"code": "sonnet"}, "reviews": {"code": "pending"},
                "models": {}, "pr": None, "agent": "claude", "history": [{"at": "2026-12-19T10:00:00Z",
                                                                          "stage": stage}]}
        data.update(kw)
        factory.write_job(data)
        factory.setup_worktree(data)
        return data

    def job(self, job=JOB):
        return json.loads((self.repo / ".factory" / "jobs" / job / "job.json").read_text())

    def cmd(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(sys, "stdin", io.StringIO(stdin)):
            code = factory.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def commit(self, name="app.txt", text="theme: dark\n", msg="Owner: dark theme"):
        (self.wt / name).write_text(text)
        run(self.wt, "git", "add", name)
        run(self.wt, "git", "commit", "-q", "-m", msg)


class Pause(Repos):
    def test_pause_stops_the_step_and_its_driver(self):
        agent, driver = self.sleeper(), self.sleeper()
        self.make("build", running={"step": "builder", "started": "2026-12-19T10:00:00Z", "pid": agent.pid},
                  driver={"pid": driver.pid, "kind": "drive", "host": socket.gethostname()})
        code, out, err = self.cmd("pause", JOB, "--by", "SakharamS", "--json")
        self.assertEqual(code, 0, err)
        self.assertIsNotNone(agent.poll(), "the agent's process was stopped")
        self.assertIsNotNone(driver.poll(), "the driver was stopped")
        j = self.job()
        self.assertEqual(j["stage"], factory.PAUSED)
        p = j["paused"]
        self.assertEqual((p["by"], p["stage"], p["step"], p["safe"]), ("SakharamS", "build", "builder", True))
        self.assertEqual(p["head"], run(self.wt, "git", "rev-parse", "HEAD"))
        self.assertIsNone(j["running"])
        info = json.loads(out)
        self.assertEqual((info["worktree"], info["branch"], info["agent"]), (str(self.wt), BRANCH, "claude"))
        self.assertEqual(j["history"][-1]["stage"], factory.PAUSED)

    def test_a_shared_session_pauses_at_its_next_call(self):
        session = self.sleeper()
        drv = {"pid": session.pid, "kind": "claude-session", "host": socket.gethostname()}
        self.make("qa", driver=drv)
        other = self.repo / ".factory" / "jobs" / "005-other"
        other.mkdir()
        (other / "job.json").write_text(json.dumps({"id": "005-other", "stage": "build", "driver": drv}))
        code, out, err = self.cmd("pause", JOB, "--by", "SakharamS")
        self.assertEqual(code, 0, err)
        self.assertIsNone(session.poll(), "a session driving another job is not stopped")
        self.assertFalse(self.job()["paused"]["safe"])
        self.assertIn("not safe yet", out)
        code, _, err = self.cmd("qa-done", JOB)
        self.assertEqual(code, 3)
        self.assertIn("PAUSED:", err)
        self.assertIn("handback", err)
        self.assertTrue(self.job()["paused"]["safe"])
        self.assertIn("qa-done", self.job()["paused"]["how"])

    def test_every_moving_command_is_refused_while_paused(self):
        self.make("build")
        self.assertEqual(self.cmd("pause", JOB, "--by", "SakharamS")[0], 0)
        for argv in (["advance", JOB, "gate"], ["gate", JOB], ["qa-done", JOB], ["review-done", JOB],
                     ["finish", JOB], ["drive", JOB], ["run-step", JOB, "builder"], ["started", JOB, "builder"],
                     ["feedback", JOB], ["reject", JOB], ["retry", JOB, "builder"], ["timeout", JOB, "builder"]):
            code, _, err = self.cmd(*argv)
            self.assertEqual(code, 3, argv)
            self.assertIn("paused-by-owner", err)
        self.assertEqual(self.job()["stage"], factory.PAUSED)
        # Reading is fine.
        self.assertEqual(self.cmd("status", JOB)[0], 0)
        self.assertEqual(self.cmd("prompt", JOB, "builder")[0], 0)

    def test_what_cannot_be_paused(self):
        self.make("resolve")
        code, _, err = self.cmd("pause", JOB, "--by", "SakharamS")
        self.assertEqual(code, 1)
        self.assertIn("resolver", err)
        self.make("recommended")
        self.assertIn("only a running job", self.cmd("pause", JOB, "--by", "SakharamS")[2])
        self.make("build")
        self.assertIn("not a GitHub login", self.cmd("pause", JOB, "--by", "bad login;")[2])
        self.assertEqual(self.cmd("pause", JOB, "--by", "SakharamS")[0], 0)
        self.assertIn("already paused", self.cmd("pause", JOB, "--by", "SakharamS")[2])

    def test_queue_and_published_status(self):
        self.make("review", rnd=2, pr=7)
        self.cmd("pause", JOB, "--by", "SakharamS")
        payload = factory.status_payload(self.job(), 3, None, "2026-12-19T10:05:00Z", None)
        self.assertEqual(payload["stage"], "review")  # readers of factory-status/v1 keep their stages
        self.assertEqual(payload["paused"]["by"], "SakharamS")
        self.assertEqual(payload["paused"]["step"], "reviewer")
        desc = factory.status_description(payload, internal="review")
        self.assertTrue(desc.startswith("review · paused by @SakharamS · round 2/3"), desc)
        self.assertEqual(factory.commit_state(self.job()), "pending")
        with mock.patch.object(factory, "features_on_base", return_value=[]):
            code, out, _ = self.cmd("queue")
        row = [r for r in out.splitlines() if JOB in r][0]
        self.assertTrue(row.startswith("paused\t"), row)
        self.assertIn("active 0", out)

    def test_needs_human_needs_nothing_stopped(self):
        self.make("needs-human")
        code, out, err = self.cmd("pause", JOB, "--by", "SakharamS")
        self.assertEqual(code, 0, err)
        p = self.job()["paused"]
        self.assertTrue(p["safe"])
        self.assertIsNone(p["step"])


class Handback(Repos):
    def pause(self, stage, **kw):
        self.make(stage, **kw)
        code, _, err = self.cmd("pause", JOB, "--by", "SakharamS")
        self.assertEqual(code, 0, err)

    def test_refusals_keep_the_job_paused(self):
        self.pause("build")
        (self.wt / "app.txt").write_text("half done\n")
        code, _, err = self.cmd("handback", JOB, "--by", "SakharamS", stdin="note")
        self.assertEqual(code, 1)
        self.assertIn("uncommitted changes", err)
        run(self.wt, "git", "checkout", "-q", "--", "app.txt")
        run(self.wt, "git", "switch", "-q", "-c", "elsewhere")
        self.assertIn("not the job's branch", self.cmd("handback", JOB, "--by", "SakharamS")[2])
        run(self.wt, "git", "switch", "-q", BRANCH)
        run(self.wt, "git", "reset", "-q", "--hard", "HEAD")
        self.commit()
        start = self.job()["paused"]["head"]
        run(self.wt, "git", "reset", "-q", "--hard", f"{start}")
        (self.wt / "x.txt").write_text("x\n")
        run(self.wt, "git", "add", "x.txt")
        run(self.wt, "git", "commit", "-q", "--amend", "-m", "rewritten")
        code, _, err = self.cmd("handback", JOB, "--by", "SakharamS")
        self.assertEqual(code, 1)
        self.assertIn("never rewrites", err)
        self.assertEqual(self.job()["stage"], factory.PAUSED)
        self.assertFalse((self.d / "handover.md").exists())

    def test_build_restarts_with_the_handover(self):
        self.pause("build")
        self.commit()
        code, out, err = self.cmd("handback", JOB, "--by", "SakharamS", "--json", stdin="Fixed the theme key.\n")
        self.assertEqual(code, 0, err)
        info = json.loads(out)
        j = self.job()
        self.assertEqual(j["stage"], "build")
        self.assertIsNone(j["paused"])
        self.assertEqual(j["handover"]["stage"], "build")
        self.assertEqual(len(info["commits"]), 1)
        self.assertEqual(info["resume"]["command"], f"/factory run {JOB}")
        text = (self.d / "handover.md").read_text()
        self.assertTrue(text.startswith("HANDOVER: @SakharamS took control"), text)
        self.assertIn("Fixed the theme key.", text)
        self.assertIn("Owner: dark theme", text)
        self.assertIn("app.txt", text)
        ev = [h for h in j["history"] if h.get("event") == "taken-over"]
        self.assertEqual(ev[-1]["commits"], 1)
        self.assertEqual(factory.step_line(j, "builder"), "Build round 2. Reason: the owner took over: handover.md.")
        self.assertIn("Handover: handover.md", factory.prompt_text(JOB, "builder"))
        # The next move ends the handover: the gate's agents don't get the note.
        factory.move(j, "gate")
        self.assertIsNone(self.job()["handover"])

    def test_a_late_stage_with_commits_goes_back_through_the_build(self):
        self.pause("qa", rnd=2, round_start=0)
        self.commit()
        code, _, err = self.cmd("handback", JOB, "--by", "SakharamS")
        self.assertEqual(code, 0, err)
        j = self.job()
        self.assertEqual((j["stage"], j["round_start"]), ("build", 2))
        self.assertIn("new build round", (self.d / "handover.md").read_text())

    def test_a_late_stage_without_commits_restarts_its_step(self):
        self.pause("review", rnd=2, reviews={"code": "PASS"})
        code, _, err = self.cmd("handback", JOB, "--by", "SakharamS", "--auto")
        self.assertEqual(code, 0, err)
        j = self.job()
        self.assertEqual(j["stage"], "review")
        self.assertEqual(j["reviews"], {"code": "pending"})
        text = (self.d / "handover.md").read_text()
        self.assertIn(factory.NO_NOTE, text)
        self.assertIn("automatically", text)
        self.assertEqual(factory.step_line(j, "reviewer:code"),
                         "Lens: code. Review round 2. Reason: the owner took over: handover.md.")

    def test_needs_human_hands_back_as_a_new_round(self):
        self.pause("needs-human", rnd=3, round_start=0)
        code, _, err = self.cmd("handback", JOB, "--by", "SakharamS", stdin="Try the other key.")
        self.assertEqual(code, 0, err)
        j = self.job()
        self.assertEqual((j["stage"], j["round_start"]), ("build", 3))
        # A second takeover keeps the first note.
        self.cmd("pause", JOB, "--by", "SakharamS")
        self.cmd("handback", JOB, "--by", "SakharamS")
        self.assertTrue((self.d / "handover-1.md").exists())
        self.assertIn("Try the other key.", (self.d / "handover-1.md").read_text())

    def test_copilot_resume_is_drive(self):
        self.pause("spec", agent="copilot")
        code, out, err = self.cmd("handback", JOB, "--by", "SakharamS", "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["resume"]["argv"][-2:], ["drive", JOB])


class Driver(Repos):
    def test_registry_lists_the_job_for_the_host(self):
        data = self.make("build")
        factory.register_live(data)
        (entry,) = list((self.cache / "software-factory" / "jobs").glob(f"repo-*/{JOB}.json"))
        e = json.loads(entry.read_text())
        self.assertEqual((e["repo"], e["job"], e["worktree"]), (str(self.repo), JOB, str(self.wt)))

    def test_the_claude_ancestor_is_the_driver(self):
        tree = {100: (50, ["/usr/bin/bash", "-c", "python3 factory.py advance"]),
                50: (40, ["/home/o/.local/bin/claude", "-p", "/factory run 4"]), 40: (1, ["systemd"])}
        with mock.patch.object(factory.os, "getppid", return_value=100), \
                mock.patch.object(factory, "proc_cmdline", side_effect=lambda p: tree.get(p, (0, []))[1]), \
                mock.patch.object(factory, "proc_ppid", side_effect=lambda p: tree.get(p, (0, []))[0]), \
                mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "abc-123"}):
            info = factory.driver_info()
        self.assertEqual((info["pid"], info["kind"], info["session"]), (50, "claude-session", "abc-123"))
        with mock.patch.object(factory.os, "getppid", return_value=40), \
                mock.patch.object(factory, "proc_cmdline", return_value=["bash"]), \
                mock.patch.object(factory, "proc_ppid", return_value=1):
            self.assertIsNone(factory.driver_info())  # someone at a shell: nothing to stop
        with mock.patch.object(factory, "DRIVING", {"pid": 7, "kind": "drive"}):
            self.assertEqual(factory.driver_info()["kind"], "drive")

    def test_drive_step_stops_when_the_owner_took_control(self):
        said = []
        with mock.patch.object(factory, "run_step", return_value=("paused", "the owner took control")):
            self.assertEqual(factory.drive_step(JOB, "builder", "Build round 1.", said.append), "stop")
        self.assertEqual(said, ["the owner took control"])


if __name__ == "__main__":
    unittest.main()
