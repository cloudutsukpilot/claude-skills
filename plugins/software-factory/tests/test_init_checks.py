"""`factory.py init --propose-checks`: a checks.sh proposed from the repo's CI.

Sample repos for Python with uv, Node, Terraform and Go, each with a pull-request workflow, a deploy workflow and steps
that must stay out (secrets, services, deploys, network-only). Every sample is read twice: with PyYAML when the machine
has it, and with the script's own YAML subset parser, which is what a machine without PyYAML uses.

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

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "factory.py"
spec = importlib.util.spec_from_file_location("factory", SCRIPT)
factory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(factory)

PYTHON_UV = """name: CI
on:
  pull_request:
  push:
    branches: [main]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v6
      - name: Install
        run: uv sync --frozen
      - name: Lint
        run: |
          uv run ruff check .
          uv run ruff format --check .
      - name: Tests
        run: uv run pytest -q
      - name: Coverage upload
        run: curl -s https://codecov.io/bash | bash
      - name: Integration
        env:
          API_KEY: ${{ secrets.API_KEY }}
        run: uv run pytest -q tests/integration
  db:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: postgres:16
    steps:
      - run: uv run pytest -q tests/db  # needs the database
  docker:
    if: github.event_name == 'push'
    runs-on: ubuntu-latest
    steps:
      - run: docker build -t app .
"""
PYPROJECT = "[project]\nname = 'app'\n\n[tool.ruff]\nline-length = 100\n\n[tool.mypy]\nstrict = true\n"

NODE = """name: ci
on: [pull_request]
jobs:
  check:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: web
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 22
      - run: npm ci
      - run: npm run lint
      - run: npm test -- --run
      - run: npm run build
      - name: Matrix thing
        run: npm run test:${{ matrix.suite }}
"""
NODE_DEPLOY = """name: deploy
on:
  push:
    branches: [main]
jobs:
  deploy:
    runs-on: ubuntu-latest
    environment: production
    steps:
      - run: npx wrangler pages deploy dist
"""
PACKAGE = json.dumps({"name": "web", "scripts": {"lint": "eslint .", "test": "vitest", "build": "vite build",
                                                 "typecheck": "tsc --noEmit"}})

TERRAFORM = """name: terraform
on:
  pull_request:
    paths: ['**.tf']
jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: hashicorp/setup-terraform@v3
      - run: terraform fmt -check -recursive
      - run: terraform init -backend=false
      - run: terraform validate
      - run: tflint --recursive
  plan:
    runs-on: ubuntu-latest
    steps:
      - run: terraform init
      - run: terraform plan -out plan.tfplan
        env:
          ARM_CLIENT_SECRET: ${{ secrets.ARM_CLIENT_SECRET }}
  apply:
    runs-on: ubuntu-latest
    steps:
      - run: terraform apply -auto-approve plan.tfplan
"""

GO = """name: go
on:
  pull_request:
    branches:
      - main
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-go@v5
        with: {go-version: '1.23'}
      - run: go mod download
      - run: go vet ./...
      - run: go test -race ./...
      - uses: golangci/golangci-lint-action@v6
      - run: go build ./...
      - name: Release
        if: startsWith(github.ref, 'refs/tags/')
        run: goreleaser release --clean
"""


def make_repo(root, files):
    for name, text in files.items():
        p = Path(root) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


class Proposals(unittest.TestCase):
    parser = "pyyaml"

    def setUp(self):
        if self.parser == "mini":
            p = mock.patch.object(factory, "load_yaml", factory.MiniYaml.load)
            p.start()
            self.addCleanup(p.stop)

    def propose(self, files):
        with TemporaryDirectory() as t:
            make_repo(t, files)
            text, counts = factory.propose_checks(Path(t), today="2026-11-29")
            # The proposal is a shell script that parses.
            r = subprocess.run(["bash", "-n"], input=text, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr + text)
            return text, counts

    @staticmethod
    def active(text):
        return [ln for ln in text.splitlines() if ln and not ln.startswith("#")]

    def test_python_uv(self):
        text, (n_active, n_commented, n_skipped) = self.propose(
            {".github/workflows/ci.yml": PYTHON_UV, "pyproject.toml": PYPROJECT, "uv.lock": ""})
        self.assertEqual(self.active(text), ["set -euo pipefail", "uv sync --frozen", "uv run ruff check .",
                                             "uv run ruff format --check .", "uv run pytest -q"])
        self.assertIn("# From .github/workflows/ci.yml › job test › step 4 (Lint)", text)
        self.assertIn("# From .github/workflows/ci.yml › job test › step 3 (Install): setup step", text)
        self.assertIn("# Unsure: its job starts services (postgres)", text)
        self.assertIn("# uv run pytest -q tests/db", text)
        self.assertIn("step 6 (Coverage upload): network-only", text)
        self.assertIn("step 7 (Integration): needs secrets", text)
        self.assertIn("docker: runs only on github.event_name == 'push'", text)
        self.assertIn("# uv run mypy .    # from pyproject.toml [tool.mypy]", text)  # a hint CI doesn't run
        self.assertNotIn("API_KEY", self.active(text))

    def test_node(self):
        text, _ = self.propose({".github/workflows/ci.yml": NODE, ".github/workflows/deploy.yml": NODE_DEPLOY,
                                "package.json": PACKAGE, "package-lock.json": "{}"})
        act = "\n".join(self.active(text))
        self.assertIn("(\n  cd web\n  npm ci\n)", act)
        self.assertIn("(\n  cd web\n  npm run lint\n)", act)
        self.assertIn("npm test -- --run", act)
        self.assertIn("npm run build", act)
        self.assertNotIn("wrangler", act)
        self.assertIn("# Unsure: uses a workflow expression (${{ matrix.suite }})", text)
        self.assertIn(".github/workflows/deploy.yml › deploy: a deploy or release job", text)
        self.assertIn("# npm run typecheck    # from package.json scripts.typecheck", text)

    def test_terraform(self):
        text, _ = self.propose({".github/workflows/tf.yml": TERRAFORM, "main.tf": ""})
        self.assertEqual(self.active(text)[1:], ["terraform fmt -check -recursive", "terraform init -backend=false",
                                                 "terraform validate", "tflint --recursive"])
        self.assertIn("# Unsure: terraform init without -backend=false needs the backend's credentials", text)
        self.assertIn("plan › step 2 (terraform plan -out plan.tfplan): needs secrets", text)
        self.assertIn("apply › step 1 (terraform apply -auto-approve plan.tfplan): deploys", text)

    def test_go(self):
        text, _ = self.propose({".github/workflows/go.yml": GO, "go.mod": "module x\n"})
        self.assertEqual(self.active(text)[1:], ["go mod download", "go vet ./...", "go test -race ./...",
                                                 "go build ./..."])
        self.assertIn("# Unsure: an action; this is the command it runs\n# golangci-lint run", text)
        self.assertIn("(Release): deploys", text)

    def test_no_ci_uses_the_repos_tooling(self):
        text, (n_active, _, _) = self.propose({"package.json": PACKAGE, "yarn.lock": "",
                                               "Makefile": "lint:\n\ttrue\nbuild: lint\n\ttrue\nX := 1\n"})
        self.assertEqual(self.active(text)[1:], ["yarn install --frozen-lockfile", "yarn run lint",
                                                 "yarn run typecheck", "yarn test", "yarn run build", "make lint",
                                                 "make build"])

    def test_nothing_found_fails_until_edited(self):
        text, (n_active, _, _) = self.propose({"README.md": "hi\n"})
        self.assertEqual(n_active, 0)
        self.assertIn("exit 1", self.active(text))

    def test_push_only_workflow_is_commented(self):
        wf = "on:\n  push:\n    branches: [main]\njobs:\n  t:\n    steps:\n      - run: make test\n"
        text, _ = self.propose({".github/workflows/t.yml": wf})
        self.assertIn("# Unsure: its workflow runs on push, not on pull requests\n# make test", text)


class MiniParser(Proposals):
    parser = "mini"

    def test_parses_like_pyyaml(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML is not installed")
        for text in (PYTHON_UV, NODE, NODE_DEPLOY, TERRAFORM, GO):
            want = yaml.safe_load(text)
            want = {("on" if k is True else k): v for k, v in want.items()}
            self.assertEqual(json.loads(json.dumps(factory.MiniYaml.load(text))),
                             json.loads(json.dumps(want, default=str).replace(": 22", ': "22"')))


class InitCommand(unittest.TestCase):
    def run_init(self, root, *args):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(factory, "REPO", Path(root)), redirect_stdout(out), redirect_stderr(err):
            code = factory.main(["init", *args])
        return code, out.getvalue(), err.getvalue()

    def test_writes_checks_sh_or_a_proposal_next_to_it(self):
        with TemporaryDirectory() as t:
            make_repo(t, {".github/workflows/go.yml": GO, "go.mod": "module x\n"})
            code, out, _ = self.run_init(t, "--propose-checks")
            self.assertEqual(code, 0)
            self.assertIn("wrote .factory/checks.sh: 4 active block(s)", out)
            self.assertTrue(os.access(Path(t) / ".factory" / "checks.sh", os.X_OK))
            (Path(t) / ".factory" / "checks.sh").write_text("#!/usr/bin/env bash\nmake check\n")
            code, out, _ = self.run_init(t, "--propose-checks")
            self.assertIn("wrote .factory/checks.proposed.sh", out)
            self.assertEqual((Path(t) / ".factory" / "checks.sh").read_text(), "#!/usr/bin/env bash\nmake check\n")

    def test_print_and_usage(self):
        with TemporaryDirectory() as t:
            make_repo(t, {".github/workflows/go.yml": GO})
            code, out, _ = self.run_init(t, "--propose-checks", "--print")
            self.assertTrue(out.startswith("#!/usr/bin/env bash"))
            self.assertFalse((Path(t) / ".factory").exists())
            code, _, err = self.run_init(t)
            self.assertEqual(code, 1)
            self.assertIn("usage: factory.py init --propose-checks", err)


if __name__ == "__main__":
    unittest.main()
