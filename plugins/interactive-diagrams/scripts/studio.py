#!/usr/bin/env python3
"""Diagram studio: serve one diagram in edit mode and save its hand placement.

  python3 studio.py diagrams/<name>/diagram.yml [--host 127.0.0.1 | --host tailscale | --host 0.0.0.0]
                    [--port 8940] [--keep-running]

It builds the page, then serves it at http://<host>:<port>/ (which opens index.html?edit=1). Arrange the
diagram (drag, resize, Snap, Auto, undo) and press Save: the page POSTs its placement to
/__studio/layout, and the studio

  1. checks it with validate.py (--layout on a temporary copy, so a bad file never replaces a good one),
  2. writes layout.yml next to diagram.yml (or <stem>.layout.yml for <stem>.yml),
  3. rebuilds index.html with build.py,

and answers with a JSON {"message": ...} that the page shows in its toolbar. A failed check answers 422
with the validator's errors and changes nothing.

By default the studio stops after the first good Save (exit code 0), so whoever started it knows the
arrangement is on disk; --keep-running keeps it up for more rounds (stop it with Ctrl+C). It exits 2
if the page could not be built at start.

There is no login: it serves only the built page (never the folder) and accepts a Save only from its
own page (the Origin header must match). Bind it to 127.0.0.1 (the default) or to the machine's
Tailscale address (--host tailscale); bind to the LAN only on a network you trust.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
MAX_BODY = 1 << 20  # a layout.yml is a few KB; refuse anything near a megabyte
SAVE_PATH = "/__studio/layout"


def layout_path(yml: Path) -> Path:
    """layout.yml next to diagram.yml, or <stem>.layout.yml next to <stem>.yml (as build.py reads it)."""
    return yml.with_name("layout.yml") if yml.stem == "diagram" else yml.with_name(f"{yml.stem}.layout.yml")


def run(args):
    p = subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr).strip()


def resolve_host(host: str) -> str:
    if host != "tailscale":
        return host
    try:
        out = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=10).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        out = []
    if not out:
        sys.exit("studio: --host tailscale, but `tailscale ip -4` gave no address (is Tailscale up?)")
    return out[0]


class Studio:
    def __init__(self, yml: Path, out: Path, keep_running: bool):
        self.yml, self.out, self.keep_running = yml, out, keep_running
        self.layout = layout_path(yml)
        self.lock = threading.Lock()
        self.saves = 0

    def build(self):
        return run([HERE / "build.py", self.yml, "-o", self.out])

    def save(self, text: str):
        """Check, write and rebuild. Returns (HTTP status, message, extra fields)."""
        with self.lock:
            fd, tmp = tempfile.mkstemp(prefix=".layout-", suffix=".yml", dir=self.yml.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(text)
                code, log = run([HERE / "validate.py", self.yml, "--layout", tmp])
                if code != 0:
                    log = log.replace(os.path.basename(tmp), self.layout.name)
                    errors = [l.strip() for l in log.splitlines() if l.startswith("ERROR")] or log.splitlines()[-5:]
                    return 422, "the placement has errors: " + "; ".join(e.removeprefix("ERROR").strip() for e in errors[:3]), {"errors": errors}
                os.replace(tmp, self.layout)
                tmp = None
            finally:
                if tmp and os.path.exists(tmp):
                    os.unlink(tmp)
            code, log = self.build()
            if code != 0:
                return 500, f"saved {self.layout.name}, but the rebuild failed: {log.splitlines()[-1] if log else code}", {}
            self.saves += 1
            msg = f"Saved {self.layout.name} and rebuilt {self.out.name}"
            if not self.keep_running:
                msg += "; the studio has stopped (you can close this tab)"
            return 200, msg, {"layout": str(self.layout), "page": str(self.out)}


def handler(studio: Studio):
    class H(BaseHTTPRequestHandler):
        server_version = "diagram-studio"

        def log_message(self, fmt, *a):
            sys.stderr.write("studio: " + (fmt % a) + "\n")

        def send(self, status, body: bytes, ctype: str, extra=None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def json(self, status, message, **fields):
            self.send(status, json.dumps({"message": message, **fields}).encode(), "application/json")

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/":
                return self.send(302, b"", "text/plain", {"Location": f"/{studio.out.name}?edit=1"})
            if path == f"/{studio.out.name}":
                return self.send(200, studio.out.read_bytes(), "text/html; charset=utf-8")
            if path == "/favicon.ico":
                return self.send(204, b"", "text/plain")
            self.json(404, "not found: the studio serves only the diagram page")

        do_HEAD = do_GET

        def do_POST(self):
            if urlsplit(self.path).path != SAVE_PATH:
                return self.json(404, "not found")
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                return self.json(403, "a Save is only accepted from the studio's own page")
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip()
            if ctype not in ("text/yaml", "application/yaml", "text/plain"):
                return self.json(415, "send the placement as text/yaml")
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n <= 0 or n > MAX_BODY:
                return self.json(413 if n > MAX_BODY else 400, "the placement is empty or too large")
            try:
                text = self.rfile.read(n).decode("utf-8")
            except UnicodeDecodeError:
                return self.json(400, "the placement is not UTF-8 text")
            status, message, extra = studio.save(text)
            self.json(status, message, **extra)
            sys.stderr.write(f"studio: {message}\n")
            if status == 200 and not studio.keep_running:
                threading.Thread(target=self.server.shutdown, daemon=True).start()

    return H


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", help="the diagram's YAML file (diagrams/<name>/diagram.yml)")
    ap.add_argument("-o", "--out", help="page to build and serve (default: index.html next to the YAML)")
    ap.add_argument("--host", default="127.0.0.1", help="address to bind: an IP, or `tailscale` for this machine's Tailscale IPv4")
    ap.add_argument("--port", type=int, default=8940)
    ap.add_argument("--keep-running", action="store_true", help="don't stop after the first good Save")
    a = ap.parse_args()

    yml = Path(a.path).resolve()
    if not yml.is_file():
        sys.exit(f"studio: no such file: {a.path}")
    out = Path(a.out).resolve() if a.out else yml.with_name("index.html")
    studio = Studio(yml, out, a.keep_running)

    code, log = studio.build()
    print(log)
    if code != 0:
        print("studio: the page could not be built; fix diagram.yml (or layout.yml) first", file=sys.stderr)
        sys.exit(2)

    host = resolve_host(a.host)
    srv = ThreadingHTTPServer((host, a.port), handler(studio))
    shown = f"[{host}]" if ":" in host else host
    print(f"Diagram studio: http://{shown}:{srv.server_port}/  (edit mode; Save writes {studio.layout})", flush=True)
    print("Stops after the first good Save." if not a.keep_running else "Ctrl+C to stop.", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    print(f"studio: stopped after {studio.saves} save(s)")


if __name__ == "__main__":
    main()
