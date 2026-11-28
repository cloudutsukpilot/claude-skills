"""Stubs the tests share.

CLEAN_GITLEAKS stands in for gitleaks in the tests that aren't about the secret scan: it writes an empty report, so
the gate and the push see a clean branch. tests/test_secret_scan.py uses the real gitleaks when it is installed.
"""

from pathlib import Path

CLEAN_GITLEAKS = """#!/usr/bin/env bash
# A clean gitleaks: no findings (tests/stubs.py).
while [ $# -gt 0 ]; do
  if [ "$1" = --report-path ]; then echo '[]' > "$2"; fi
  shift
done
exit 0
"""


def install_clean_gitleaks(bin_dir):
    path = Path(bin_dir) / "gitleaks"
    path.write_text(CLEAN_GITLEAKS)
    path.chmod(0o755)
    return path
