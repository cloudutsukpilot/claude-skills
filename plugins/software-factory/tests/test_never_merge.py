"""The factory never merges: factory.py refuses `merge` and every gh call that would merge.

Run: python3 -m unittest discover -s plugins/software-factory/tests
"""

import importlib.util
import io
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "factory.py"
spec = importlib.util.spec_from_file_location("factory", SCRIPT)
factory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(factory)


class NeverMerge(unittest.TestCase):
    MERGES = [
        ("gh", "pr", "merge", "12", "--squash"),
        ("gh", "-R", "o/r", "pr", "merge", "12"),
        ("/usr/bin/gh", "pr", "merge", "--auto", "12"),
        ("gh", "api", "-X", "PUT", "repos/o/r/pulls/12/merge"),
        ("gh", "api", "repos/o/r/merges", "-f", "base=main", "-f", "head=x"),
        ("gh", "api", "graphql", "-f", "query=mutation { mergePullRequest(input: {}) { clientMutationId } }"),
        ("gh", "api", "graphql", "-f", "query=mutation { enablePullRequestAutoMerge(input: {}) { clientMutationId } }"),
    ]
    NOT_MERGES = [
        ("gh", "pr", "create", "--draft", "--title", "merge the two lists"),
        ("gh", "pr", "view", "12", "--json", "mergeable"),
        ("gh", "api", "repos/o/r/pulls/12", "--jq", ".mergeable"),
        ("git", "merge-tree", "--write-tree", "--name-only", "origin/main", "HEAD"),
        ("git", "merge", "origin/main"),
        ("git", "push", "-q", "-u", "origin", "factory/001-x:factory/001-x"),
    ]

    def test_merge_command_is_refused(self):
        for argv in (["merge"], ["merge", "12"], ["merge", "004-dark-mode", "--squash"]):
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(factory.main(argv), 1)
            self.assertIn("never merges", err.getvalue())

    def test_merge_calls_are_refused_before_they_run(self):
        with mock.patch.object(factory.subprocess, "run") as run:
            for args in self.MERGES:
                with self.subTest(args=args), self.assertRaises(factory.Refused) as cm:
                    factory.sh(*args)
                self.assertIn("never merges", str(cm.exception))
            for args in self.MERGES:
                if args[1] == "api":
                    with self.subTest(gh_api=args), self.assertRaises(factory.Refused):
                        factory.gh_api(*args[2:])
            run.assert_not_called()

    def test_other_calls_run(self):
        done = mock.Mock(returncode=0, stdout="ok\n", stderr="")
        with mock.patch.object(factory.subprocess, "run", return_value=done) as run:
            for args in self.NOT_MERGES:
                with self.subTest(args=args):
                    self.assertEqual(factory.sh(*args), "ok")
            self.assertEqual(run.call_count, len(self.NOT_MERGES))

    def test_publishing_never_merges(self):
        # publish_status talks to GitHub only through gh_api: none of its calls is a merge.
        for args in (("repos/o/r/pulls/3", "--jq", ".head.sha"), ("-X", "POST", "repos/o/r/statuses/abc"),
                     ("--paginate", "repos/o/r/issues/3/comments"), ("-X", "PATCH", "repos/o/r/issues/comments/9")):
            self.assertFalse(factory.merge_call(("api", *args)), args)


if __name__ == "__main__":
    unittest.main()
