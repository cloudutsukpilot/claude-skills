#!/usr/bin/env python3
"""The project-manager skill's helper: read and write a repo's `epic/` folder (format `portfolio-epic/v1`).

One Epic (`epic/EPIC.md`), one Phase per folder (`epic/NN-slug/PHASE.md`, plus `epic/backlog/`), one Task per file
(`epic/NN-slug/NNN-slug.md`). The path is the id. The full format is reference/epic-format.md next to this script's
folder; portfolio-map's `portfolio-map epic check` is the authoritative check when its clone is on the machine.

Commands (all take --repo DIR, default the current directory):

  status [--json] [--open]             phases (ordinal and folder number) and tasks with their statuses (--open: not
                                       done or rejected)
  check                                the structural rules; exit 1 on errors
  render [--check]                     rewrite (or only compare) EPIC.md's generated Progress table (# = the phase's
                                       ordinal; --check also accepts the pre-0.3.3 table)
  next [--no-remote]                   the next free task number (epic/, docs/features/, open PRs' branches)
  new-phase --num NN --slug S --title T --summary S [--reporter L]
  new-task --phase NN|backlog --title T --component C [--summary S] [--slug S] [--reporter L]
           [--priority P] [--number NNN]
  set FILE key=value ...               set front matter keys (and updated: today, UTC), keeping the rest of the file;
                                       key= removes a key, a pair without = is refused; a value is text as
                                       written (quoted in the file when YAML would misread it) unless it is
                                       true/false, a plain number, a [flow, list] or "quoted"
  comment FILE --login L --source S [--ref R] (--body TEXT | --body-file F | stdin)
  inventory [--json]                   the old portfolio/v1 files a setup has to move, each feature with the phase
                                       its old plan row or legacy id maps it to (or unplaced)
  migrate-feature SRC --to epic/NN-slug [--reporter L] [--no-git] [--move-only] [--keep-ready] [--keep-title]
                                       git mv a docs/features file into a phase folder and convert its front matter
  prs [--since YYYY-MM-DD] [--json]    merged PRs (gh), each with the task numbers it names
  gaps [--open] [--json]               per item, what it lacks against the format: area in the title, summary,
                                       What, Why, Done when checks, an area for its component, template TODOs
  evidence [FILE ...] [--open] [--json] [--no-remote] [--fix-created]
                                       per task: where it was planned, the merged and open PRs and commits that name
                                       it, the files it names, and the status that evidence points to
  history FILE [--now TEXT] [--write --login L] [--no-remote]
                                       draft (or append) the task's 'planned, built, now' migration comment
  adr list|check|index|new|migrate|fix the repo's decisions in docs/adr/ (homelab-gitops's MADR format):
                                       new --title T [--status S] [--node epic/…/PHASE.md] writes the next ADR and
                                       links it from the node's ## Decisions; migrate moves docs/decisions/ there; fix brings
                                       failing docs/adr files into the format
  areas [--match TEXT] [--type T]      the standard areas (templates/areas.yaml): which the repo has, or the
                                       sub-areas and components a request's words point to

Needs Python 3.10+ and PyYAML. `gh` only for `next` (open PRs) and `prs`.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.exit("epic.py needs PyYAML: pip install pyyaml (or uv run --with pyyaml)")

EPIC_SCHEMA = "portfolio-epic/v1"
STATUSES = ("todo", "in-progress", "done", "blocked", "rejected")
STATUS_WORDS = {
    "todo": "To do",
    "in-progress": "In progress",
    "done": "Done",
    "blocked": "Blocked",
    "rejected": "Rejected",
}
PRIORITIES = ("highest", "high", "medium", "low", "lowest")
COMMENT_SOURCES = ("owner", "factory", "terminal", "agent", "migration")
PHASE_DIR_RE = re.compile(r"^(?:(?P<num>\d{2})-(?P<slug>[a-z0-9][a-z0-9-]*)|backlog)$")
TASK_FILE_RE = re.compile(r"^(?P<number>\d{3,})-(?P<slug>[a-z0-9][a-z0-9-]*)\.md$")
LOGIN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
COMMENT_HEADING_RE = re.compile(
    r"^(?P<at>\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC · @(?P<login>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))"
    rf" · (?P<source>{'|'.join(COMMENT_SOURCES)})(?: · (?P<ref>.{{1,80}}))?$"
)
PROGRESS_BEGIN = "<!-- epic:progress begin -->"
PROGRESS_END = "<!-- epic:progress end -->"
PROGRESS_HEADER = "| # | Phase | Status | PRs | What is left |\n|---|---|---|---|---|"
# Legacy accept: the table before 0.3.3 (no # column, link text `NN. title`), still passed by check and render --check
# while repos move to the new one. render always writes PROGRESS_HEADER.
LEGACY_PROGRESS_HEADER = "| Phase | Status | PRs | What is left |\n|---|---|---|---|"
BACKLOG = "backlog"
REQUIRED = {
    "epic": ("schema", "title", "summary", "status", "owner", "created", "updated"),
    "phase": ("title", "summary", "status", "created", "updated"),
    "task": ("title", "status", "component", "created", "updated"),
}
REQUIRED_SECTIONS = {"epic": ("Description", "Progress"), "phase": ("Description", "Done when"), "task": ("What",)}
READY_SECTIONS = ("Why", "Done when")
RETIRED = {
    "phase": "the folder is the phase",
    "plan": "there is one plan, epic/",
    "subtasks": "use ## Done when",
    "id": "the path is the id",
    "order": "the folder number is the order",
}
V1_STATUS = {"draft": "todo", "ready": "todo", "done": "done", "rejected": "rejected"}
V1_PRIORITY = {1: "highest", 2: "high", 3: "medium", 4: "low"}


def today() -> str:
    """Today in UTC: the same clock as the comment headings."""
    return dt.datetime.now(dt.UTC).date().isoformat()


# Markdown --------------------------------------------------------------------------
def split(text: str) -> tuple[dict, str, str | None]:
    """(front matter, body, error)."""
    if not text.startswith("---"):
        return {}, text, "no front matter (--- block)"
    end = re.search(r"^---\s*$", text[3:], re.M)
    if not end:
        return {}, text, "front matter has no closing ---"
    raw, body = text[3 : 3 + end.start()], text[3 + end.end() :]
    try:
        meta = yaml.safe_load(raw) or {}
    except yaml.YAMLError as exc:
        return {}, body, f"front matter is not valid YAML: {exc}"
    if not isinstance(meta, dict):
        return {}, body, "front matter must be a mapping"
    return {k: (v.isoformat() if isinstance(v, dt.date) else v) for k, v in meta.items()}, body.lstrip("\n"), None


def sections(body: str) -> dict[str, str]:
    out: dict[str, list[str]] = {}
    cur = None
    fence = False
    for line in body.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        m = None if fence else re.match(r"^##\s+(.+?)\s*#*\s*$", line)
        if m and not line.startswith("###"):
            name = m.group(1).strip()
            cur = None if name.lower() in {k.lower() for k in out} else out.setdefault(name, [])
            continue
        if cur is not None:
            cur.append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}


def sec(secs: dict[str, str], name: str) -> str | None:
    return next((v for k, v in secs.items() if k.lower() == name.lower()), None)


def checklist(text: str | None) -> tuple[int, int, list[str]]:
    """(checked, total, errors) for the top-level bullets of ## Done when."""
    if not text:
        return 0, 0, []
    done = total = 0
    errors = []
    base = None
    for line in text.splitlines():
        m = re.match(r"^(\s*)(?:[-*+]|\d+[.)])\s+(.*)$", line)
        if not m:
            continue
        indent = len(m.group(1).expandtabs(4))
        if base is None:
            base = indent
        if indent > base:
            continue
        item = m.group(2).strip()
        cm = re.match(r"^\[([ xX])\]\s+", item)
        total += 1
        if cm:
            done += cm.group(1) in "xX"
        else:
            errors.append(f"## Done when: {item[:60]!r} is not a checkbox (- [ ] or - [x])")
    return done, total, errors


# Reading the tree --------------------------------------------------------------------
def read(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    meta, body, err = split(text)
    return {"path": path, "meta": meta, "body": body, "secs": sections(body), "error": err, "text": text}


def phase_status(file_status: str, task_statuses: list[str], backlog: bool) -> str:
    """Files-only status, the same rule as portfolio-map's file_phase_status."""
    if file_status in ("blocked", "rejected") or (file_status == "done" and not backlog):
        return file_status
    active = [s for s in task_statuses if s != "rejected"]
    if active and all(s == "done" for s in active) and not backlog:
        return "done"
    if any(s in ("in-progress", "done") for s in active):
        return "in-progress"
    return "todo" if file_status == "done" else file_status


def load(repo: Path) -> dict:
    """{'epic': node|None, 'phases': [...], 'tasks': [...], 'errors': [...]} for repo/epic."""
    root = repo / "epic"
    out: dict = {"epic": None, "phases": [], "tasks": [], "errors": [], "warnings": []}
    if not root.is_dir():
        out["errors"].append("epic/ does not exist")
        return out
    if (root / "EPIC.md").is_file():
        out["epic"] = {**read(root / "EPIC.md"), "kind": "epic", "file": "epic/EPIC.md"}
    else:
        out["errors"].append("epic/EPIC.md does not exist")
    for entry in sorted(root.iterdir(), key=lambda p: (p.name == BACKLOG, p.name)):
        name = entry.name
        if entry.is_file():
            if name not in ("EPIC.md", "README.md"):
                out["errors"].append(f"epic/{name}: only EPIC.md and README.md may sit in epic/")
            continue
        if name == "assets":
            continue
        m = PHASE_DIR_RE.match(name)
        if not m:
            out["errors"].append(f"epic/{name}/: a phase folder is NN-slug or backlog")
            continue
        backlog = name == BACKLOG
        phase = {
            "dir": name,
            "num": m.group("num"),
            "backlog": backlog,
            "kind": "phase",
            "file": f"epic/{name}/PHASE.md",
            "tasks": [],
        }
        if (entry / "PHASE.md").is_file():
            phase.update(read(entry / "PHASE.md"))
        else:
            phase.update(meta={}, secs={}, body="", error="PHASE.md is missing", text="")
        for f in sorted(entry.iterdir()):
            if f.name in ("PHASE.md", "assets"):
                continue
            tm = TASK_FILE_RE.match(f.name)
            if not tm or not f.is_file():
                out["errors"].append(
                    f"epic/{name}/{f.name}: a phase folder holds only PHASE.md, NNN-slug.md and assets/"
                )
                continue
            task = {
                **read(f),
                "kind": "task",
                "file": f"epic/{name}/{f.name}",
                "number": tm.group("number"),
                "phase_dir": name,
            }
            phase["tasks"].append(task)
            out["tasks"].append(task)
        statuses = [str(t["meta"].get("status") or "todo") for t in phase["tasks"]]
        phase["status_files"] = phase_status(str(phase["meta"].get("status") or "todo"), statuses, backlog)
        out["phases"].append(phase)
    n = 0
    for phase in out["phases"]:  # people see 1, 2, 3…; the folder number is only a sort key with gaps
        if not phase["backlog"]:
            n += 1
            phase["ordinal"] = n
        else:
            phase["ordinal"] = None
    return out


# Check -----------------------------------------------------------------------------
def components(repo: Path) -> set[str] | None:
    try:
        data = yaml.safe_load((repo / "docs" / "project.yaml").read_text())
        return {str(c["id"]) for c in data.get("components") or [] if isinstance(c, dict) and "id" in c}
    except (OSError, yaml.YAMLError, AttributeError):
        return None


def node_errors(n: dict, comps: set[str] | None) -> list[str]:
    errs = []
    if n.get("error"):
        return [n["error"]]
    meta, secs, kind = n["meta"], n["secs"], n["kind"]
    for key in REQUIRED[kind]:
        if meta.get(key) in (None, ""):
            errs.append(f"front matter: {key} is required")
    if kind == "epic" and meta.get("schema") not in (None, EPIC_SCHEMA):
        errs.append(f"front matter: schema must be {EPIC_SCHEMA}")
    for key, why in RETIRED.items():
        if key in meta:
            errs.append(f"front matter: {key} is retired ({why})")
    if meta.get("status") is not None and meta["status"] not in STATUSES:
        errs.append(f"front matter: status {meta['status']!r} is not one of {', '.join(STATUSES)}")
    if "priority" in meta and meta["priority"] not in PRIORITIES:
        errs.append(f"front matter: priority must be one of {', '.join(PRIORITIES)}")
    for key in ("assignee", "reporter", "owner"):
        if key in meta and not LOGIN_RE.match(str(meta[key])):
            errs.append(f"front matter: {key} is not a GitHub login")
    for key in ("created", "updated"):
        if key in meta and not DATE_RE.match(str(meta[key])):
            errs.append(f"front matter: {key} must be YYYY-MM-DD")
    if DATE_RE.match(str(meta.get("created", ""))) and DATE_RE.match(str(meta.get("updated", ""))):
        if str(meta["updated"]) < str(meta["created"]):
            errs.append("front matter: updated is before created")
    if len(str(meta.get("title", ""))) > 120:
        errs.append("front matter: title is longer than 120 characters")
    if len(str(meta.get("summary", ""))) > 200:
        errs.append("front matter: summary is longer than 200 characters")
    labels = meta.get("labels")
    if labels is not None and (
        not isinstance(labels, list) or any(not re.match(r"^[a-z0-9][a-z0-9-]*$", str(x)) for x in labels)
    ):
        errs.append("front matter: labels is a list of kebab-case words")
    for name in REQUIRED_SECTIONS[kind]:
        if kind == "phase" and n.get("backlog") and name == "Done when":
            continue
        if sec(secs, name) is None:
            errs.append(f"## {name} is required")
    if kind == "task":
        if meta.get("ready") is True:
            if meta.get("status") != "todo":
                errs.append("front matter: ready: true only with status: todo")
            errs += [f"## {s} is required on a ready task" for s in READY_SECTIONS if not sec(secs, s)]
        if comps is not None and meta.get("component") and meta["component"] not in comps:
            errs.append(f"front matter: component {meta['component']!r} is not in docs/project.yaml")
    if kind == "phase" and n.get("backlog") and meta.get("status") == "done":
        errs.append("backlog/PHASE.md is never done")
    errs += checklist(sec(secs, "Done when"))[2]
    comments = sec(secs, "Comments")
    if comments:
        seen = set()
        for line in comments.splitlines():
            if line.startswith("### "):
                h = line[4:].strip()
                if not COMMENT_HEADING_RE.match(h):
                    errs.append(
                        f"## Comments: heading {h[:70]!r} is not '<date> <time> UTC · @login · <source>[ · ref]'"
                    )
                if h in seen:
                    errs.append(f"## Comments: heading {h[:70]!r} is repeated")
                seen.add(h)
    return errs


LINK_RE = re.compile(r"!?\[[^\]]*\]\((?P<href>[^)\s]+)(?:\s+\"[^\"]*\")?\)")


def link_errors(repo: Path, n: dict) -> list[str]:
    """Relative links and images that don't resolve inside the repo (code blocks and inline code left out)."""
    body = re.sub(r"```.*?```|~~~.*?~~~", "", n.get("body") or "", flags=re.S)
    body = re.sub(r"`[^`\n]*`", "", body)
    out = []
    base = (repo / n["file"]).parent
    for m in LINK_RE.finditer(body):
        href = m.group("href").split("#", 1)[0]
        if not href or re.match(r"^[a-z][a-z0-9+.-]*:", href, re.I) or href.startswith("/"):
            continue
        target = (base / href).resolve()
        if not str(target).startswith(str(repo.resolve())) or not target.exists():
            out.append(f"link {m.group('href')!r} does not resolve")
    return out


def check(repo: Path) -> tuple[list[str], list[str]]:
    doc = load(repo)
    errors, warnings = list(doc["errors"]), list(doc["warnings"])
    comps = components(repo)
    if comps is None:
        warnings.append("docs/project.yaml has no components (task components not checked)")
    nums: dict[str, str] = {}
    for p in doc["phases"]:
        if p["num"] and p["num"] in nums:
            errors.append(f"epic/{p['dir']}: phase number {p['num']} is also epic/{nums[p['num']]}")
        nums[p["num"] or "backlog"] = p["dir"]
        if p["meta"].get("status") == "done" and any(
            t["meta"].get("status") not in ("done", "rejected") for t in p["tasks"]
        ):
            warnings.append(f"{p['file']}: says done but a task in it isn't")
    seen: dict[str, str] = {}
    for t in doc["tasks"]:
        if t["number"] in seen:
            errors.append(f"{t['file']}: task number {t['number']} is also {seen[t['number']]}")
        seen[t["number"]] = t["file"]
    for n in ([doc["epic"]] if doc["epic"] else []) + doc["phases"] + doc["tasks"]:
        errors += [f"{n['file']}: {e}" for e in node_errors(n, comps) + link_errors(repo, n)]
        if not n.get("error") and not n.get("backlog"):
            warnings += [f"{n['file']}: {w}" for w in title_warnings(repo, n)]
    if doc["epic"] and not doc["epic"].get("error"):
        cur = between(doc["epic"]["text"])
        if cur is None:
            errors.append(f"epic/EPIC.md: ## Progress has no {PROGRESS_BEGIN} … {PROGRESS_END} table (run render)")
        elif not progress_current(cur, doc["phases"]):
            errors.append("epic/EPIC.md: ## Progress is stale (run render)")
    try:
        pj = yaml.safe_load((repo / "docs" / "project.yaml").read_text()) or {}
        if pj.get("schema") != "portfolio/v2":
            errors.append("docs/project.yaml: schema must be portfolio/v2 once epic/ exists")
        for key in ("plan", "plans", "phases"):
            if key in pj:
                errors.append(f"docs/project.yaml: {key} is refused under portfolio/v2")
    except OSError:
        errors.append("docs/project.yaml does not exist")
    except yaml.YAMLError as exc:
        errors.append(f"docs/project.yaml is not valid YAML: {exc}")
    for old in ("docs/plan.md", "docs/features", "docs/worklog"):
        if (repo / old).exists() and not (old == "docs/features" and only_redirect(repo / old)):
            warnings.append(f"{old} still exists: setup moves it into epic/")
    return errors, warnings


def only_redirect(folder: Path) -> bool:
    return [p.name for p in folder.iterdir()] == ["README.md"]


# Progress table ----------------------------------------------------------------------
def cell(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ").strip()


def progress(phases: list[dict], legacy: bool = False) -> str:
    """The generated table, byte for byte what portfolio-map writes: `| # | Phase | …`, the ordinal (1, 2, 3… over
    the non-backlog phases in folder order) first and the title alone as the link text. legacy=True gives the
    pre-0.3.3 table (`[NN. title]`, no # column), only to accept it during the transition."""
    rows = [PROGRESS_BEGIN, LEGACY_PROGRESS_HEADER if legacy else PROGRESS_HEADER]
    n = 0
    for p in phases:
        if p["backlog"]:
            continue
        n += 1
        title = cell(p["meta"].get("title") or p["dir"])
        prs = ", ".join(cell(x) for x in p["meta"].get("prs") or []) or "—"
        left = cell(p["meta"].get("left") or "") or "—"
        status = STATUS_WORDS.get(p["status_files"], "To do")
        if legacy:
            rows.append(f"| [{p['num']}. {title}]({p['dir']}/PHASE.md) | {status} | {prs} | {left} |")
        else:
            rows.append(f"| {n} | [{title}]({p['dir']}/PHASE.md) | {status} | {prs} | {left} |")
    rows.append(PROGRESS_END)
    return "\n".join(rows)


def progress_current(cur: str, phases: list[dict]) -> bool:
    """The table between the markers matches the phases, in the new format or (legacy accept) the old one."""
    have = "\n".join(x.rstrip() for x in cur.strip().splitlines())
    return have in (progress(phases), progress(phases, legacy=True))


def between(text: str) -> str | None:
    b, e = text.find(PROGRESS_BEGIN), text.find(PROGRESS_END)
    return None if b < 0 or e < b else text[b : e + len(PROGRESS_END)]


def render(repo: Path, only_check: bool) -> int:
    path = repo / "epic" / "EPIC.md"
    text = path.read_text()
    phases = load(repo)["phases"]
    table = progress(phases)
    cur = between(text)
    if only_check and cur is not None and progress_current(cur, phases):  # the legacy table is accepted too
        print("epic/EPIC.md: Progress table up to date")
        return 0
    if cur is not None:
        new = text.replace(cur, table, 1)
    elif re.search(r"^##\s+Progress\s*$", text, re.M):
        new = re.sub(r"^(##\s+Progress\s*\n)", lambda m: m.group(1) + "\n" + table + "\n", text, count=1, flags=re.M)
    else:
        new = text.rstrip("\n") + "\n\n## Progress\n\n" + table + "\n"
    if new == text:
        print("epic/EPIC.md: Progress table up to date")
        return 0
    if only_check:
        print("epic/EPIC.md: Progress table is stale")
        return 1
    path.write_text(new)
    print("epic/EPIC.md: Progress table rendered")
    return 0


# Writers -----------------------------------------------------------------------------
def fm_set(text: str, values: dict) -> str:
    """Set front matter keys line by line (scalars and flow lists), keeping order, comments and the body."""
    m = re.match(r"^---\n(.*?)\n---\n?", text, re.S)
    if not m:
        raise SystemExit("file has no front matter")
    lines = m.group(1).split("\n")
    for key, value in values.items():
        rendered = None if value is None else f"{key}: {dump(value)}"
        idx = next((i for i, ln in enumerate(lines) if re.match(rf"^{re.escape(key)}\s*:", ln)), None)
        if idx is not None:
            end = idx + 1
            while end < len(lines) and (
                lines[end].startswith((" ", "\t", "- ")) and not re.match(r"^\S+\s*:", lines[end])
            ):
                end += 1
            lines[idx:end] = [] if rendered is None else [rendered]
        elif rendered is not None:
            lines.append(rendered)
    return "---\n" + "\n".join(lines) + "\n---\n" + text[m.end() :]


# A plain (unquoted) YAML scalar may not start with an indicator character, and may not hold `: ` or ` #` (a
# mapping and a comment) or end in `:`. In a flow list `,[]{}` end the item, so they are quoted there too.
PLAIN_START = "-?:,[]{}#&*!|>'\"%@`"
FLOW_CHARS = ",[]{}"


def plain_ok(s: str, flow: bool = False) -> bool:
    """True when `s` can be written unquoted and still reads back as the same string."""
    if s == "" or s != s.strip() or s[0] in PLAIN_START:
        return False
    if ": " in s or " #" in s or s.endswith(":") or any(c in s for c in "\t\n\r") or not s.isprintable():
        return False
    if flow and any(c in s for c in FLOW_CHARS):
        return False
    if DATE_RE.match(s):  # dates stay unquoted (created, updated, date); every reader takes them as dates or text
        return True
    try:
        back = yaml.safe_load(f"k: [{s}]" if flow else f"k: {s}")
    except yaml.YAMLError:
        return False
    return back == {"k": [s] if flow else s}  # catches true/no/null/~/12/012/1.0/.inf, read as another type


def dump(value, flow: bool = False) -> str:
    """One front matter value as YAML: plain when that reads back the same, else double-quoted (JSON escapes
    `\\` and `"`, and its escapes are valid in a YAML double-quoted scalar)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(dump(v, flow=True) for v in value) + "]"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dt.date):
        return value.isoformat()
    s = str(value)
    return s if plain_ok(s, flow) else json.dumps(s, ensure_ascii=False)


INT_RE = re.compile(r"^-?(?:0|[1-9]\d*)$")
FLOAT_RE = re.compile(r"^-?(?:0|[1-9]\d*)\.\d+$")


def parse_value(raw: str):
    """A value given on the command line (`key=value`). Text is taken as written, so `Fix: retry #12` stays that
    string (YAML would read it as a mapping and drop the `#12` as a comment). Only these are read as YAML: a
    quoted string ("..." or '...'), a flow list [a, b], true/false, a plain integer or decimal. Empty removes."""
    if raw == "":
        return None
    s = raw.strip()
    if s[:1] in "\"'" and len(s) >= 2 and s[-1] == s[0]:
        try:
            v = yaml.safe_load(s)
            if isinstance(v, str):
                return v
        except yaml.YAMLError:
            pass
        return raw
    if s.startswith("[") and s.endswith("]"):
        try:
            v = yaml.safe_load(s)
        except yaml.YAMLError:
            v = None
        if isinstance(v, list) and all(isinstance(x, (str, int, float, bool, dt.date)) for x in v):
            return [x.isoformat() if isinstance(x, dt.date) else x for x in v]
        inner = s[1:-1].strip()  # `[#12, repo#13]`: YAML reads `#` as a comment; take the items as written
        return [parse_value(x.strip()) for x in inner.split(",") if x.strip()] if inner else []
    if s in ("true", "false"):
        return s == "true"
    if INT_RE.match(s):
        return int(s)
    if FLOAT_RE.match(s):
        return float(s)
    return raw


SLUG_STOP_WORDS = frozenset(
    (
        "a an the of to and or for in on at by with from into as is are be its it that this than then via"
        " behind over under through without across after before about per not no nor but so if when where which who"
        " whose while each every all any only own our their your his her my we they he she you"
    ).split()
)
# A clause break in a title: a slug that reaches one stops there rather than mid-phrase (`…answer: the model …`).
SLUG_BREAK_RE = re.compile(r"\s*(?:[:;,()\[\]]|\s[-–—]\s|[–—])\s*")


def slugify(title: str, words: int = 5) -> str:
    """At most `words` whole words. A longer title ends at its first clause break (`:`, `;`, `,`, a dash, a bracket)
    when one comes after two words or more. Without the stop words a cut leaves at the end
    (`…-wheel-the` → `…-wheel`)."""
    clean = re.sub(r"['’]", "", title.lower())
    first = SLUG_BREAK_RE.split(clean, maxsplit=1)[0]
    head = re.sub(r"[^a-z0-9]+", " ", first).split()
    parts = re.sub(r"[^a-z0-9]+", " ", clean).split()
    if len(parts) > words and 2 <= len(head) < len(parts):  # only when the title must be cut anyway
        parts = head
    parts = parts[:words]
    while len(parts) > 1 and parts[-1] in SLUG_STOP_WORDS:
        parts.pop()
    return "-".join(parts) or "task"


def owner_login(repo: Path) -> str | None:
    p = repo / "epic" / "EPIC.md"
    return split(p.read_text())[0].get("owner") if p.is_file() else None


def reporter_for(repo: Path, given: str | None) -> str:
    login = given or owner_login(repo)
    if not login:
        raise SystemExit("no reporter: write epic/EPIC.md (its owner: is the default) or pass --reporter")
    if not LOGIN_RE.match(login):
        raise SystemExit(f"reporter {login!r} is not a GitHub login")
    return login


def numbers_in_repo(repo: Path) -> set[int]:
    nums = set()
    for folder in (repo / "epic", repo / "docs" / "features"):
        if folder.is_dir():
            for f in folder.rglob("*.md"):
                m = TASK_FILE_RE.match(f.name)
                if m:
                    nums.add(int(m.group("number")))
    return nums


def numbers_in_open_prs(repo: Path) -> set[int]:
    try:
        out = subprocess.run(
            ["gh", "pr", "list", "--state", "open", "--limit", "200", "--json", "headRefName,files"],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        print("warning: gh could not list open PRs; numbers from open PRs not counted", file=sys.stderr)
        return set()
    nums = set()
    for pr in json.loads(out or "[]"):
        m = re.match(r"^(?:factory|portfolio)/(\d{3,})-", pr.get("headRefName") or "")
        if m:
            nums.add(int(m.group(1)))
        for f in pr.get("files") or []:
            fm = TASK_FILE_RE.match(Path(f.get("path", "")).name)
            if fm and (f["path"].startswith("epic/") or f["path"].startswith("docs/features/")):
                nums.add(int(fm.group("number")))
    return nums


def next_number(repo: Path, remote: bool) -> str:
    nums = numbers_in_repo(repo) | (numbers_in_open_prs(repo) if remote else set())
    return f"{(max(nums) + 1) if nums else 1:03d}"


def find_phase_dir(repo: Path, ref: str) -> Path:
    root = repo / "epic"
    if ref == BACKLOG:
        d = root / BACKLOG
        if not d.is_dir():
            d.mkdir(parents=True)
            (d / "PHASE.md").write_text(BACKLOG_PHASE.format(reporter=dump(reporter_for(repo, None)), today=today()))
        return d
    for d in root.iterdir():
        m = PHASE_DIR_RE.match(d.name)
        if d.is_dir() and m and (m.group("num") == ref.zfill(2) or d.name == ref):
            return d
    raise SystemExit(f"no phase folder {ref} under epic/")


BACKLOG_PHASE = """---
title: Backlog
summary: Tasks that have no phase yet; move one into a phase folder with git mv when it is planned.
status: todo
reporter: {reporter}
created: {today}
updated: {today}
---

## Description
Drafts from requests, ideation, the roadmap and issues that nobody has placed in a phase yet.
"""


def new_phase(repo: Path, a) -> Path:
    num = f"{int(a.num):02d}"
    (repo / "epic").mkdir(exist_ok=True)
    for d in (repo / "epic").iterdir():
        if d.is_dir() and d.name.startswith(f"{num}-"):
            raise SystemExit(f"phase {num} already exists: epic/{d.name}")
    slug = a.slug or slugify(a.title, 4)
    d = repo / "epic" / f"{num}-{slug}"
    d.mkdir(parents=True)
    reporter = reporter_for(repo, a.reporter)
    meta = {
        "title": a.title,
        "summary": a.summary,
        "status": "todo",
        "priority": a.priority or "medium",
        "assignee": a.assignee or reporter,
        "reporter": reporter,
        "created": today(),
        "updated": today(),
    }
    (d / "PHASE.md").write_text(
        front(meta) + "\n## Description\nTODO: what this phase delivers and why, its sub-topics as bullets.\n\n"
        "## Done when\n- [ ] TODO: one observable exit check per line\n"
    )
    return d / "PHASE.md"


def front(meta: dict) -> str:
    return "---\n" + "".join(f"{k}: {dump(v)}\n" for k, v in meta.items() if v is not None) + "---\n"


def new_task(repo: Path, a) -> Path:
    d = find_phase_dir(repo, a.phase)
    number = a.number or next_number(repo, not a.no_remote)
    if int(number) in numbers_in_repo(repo):
        raise SystemExit(f"task number {number} is taken")
    path = d / f"{number}-{a.slug or slugify(a.title)}.md"
    meta = {
        "title": a.title if a.plain_title else area_title(repo, a.component, a.title),
        "summary": a.summary,
        "status": "todo",
        "priority": a.priority,
        "component": a.component,
        "assignee": a.assignee,
        "reporter": reporter_for(repo, a.reporter),
        "created": today(),
        "updated": today(),
    }
    path.write_text(
        front(meta) + "\n## What\nTODO: what exists when this is done, for whoever uses it.\n\n"
        "## Why\nTODO: the problem it solves.\n\n## Done when\n- [ ] TODO: one observable check per line\n"
    )
    return path


HTML_TAGS = frozenset(
    "a abbr address article aside audio b base bdi bdo blockquote body br button canvas caption center cite code col "
    "colgroup data datalist dd del details dfn dialog div dl dt em embed fieldset figcaption figure font footer form "
    "frame frameset h1 h2 h3 h4 h5 h6 head header hr html i iframe img input ins kbd label legend li link main map "
    "mark marquee menu meta meter nav noscript object ol optgroup option output p param picture pre progress q rp rt "
    "ruby s samp script section select small source span strike strong style sub summary sup svg table tbody td "
    "template textarea tfoot th thead time title tr track tt u ul var video wbr".split()
)
HTML_TAG_RE = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9-]*)(\s[^<>]*)?(/?)>")


def html_in(text: str) -> str | None:
    """The first real HTML in text: a comment, a known tag (`<br>`, `</div>`) or a tag with attributes
    (`<x a="1">`). Angle-bracket placeholders (`<n>`, `<sub-plan>`, `<one line>`) are not HTML. Inline code is skipped."""
    text = re.sub(r"```.*?```|~~~.*?~~~", "", text, flags=re.S)
    text = re.sub(r"`[^`\n]*`", "", text)
    if "<!--" in text:
        return "<!--"
    for m in HTML_TAG_RE.finditer(text):
        attrs = m.group(3) or ""
        if m.group(2).lower() in HTML_TAGS or re.search(r"\s[A-Za-z_:][-A-Za-z0-9_:.]*\s*=\s*[\"'A-Za-z0-9]", attrs):
            return m.group(0)
    return None


def code_placeholders(text: str) -> str:
    """`<n>` outside code becomes `` `<n>` ``: portfolio-map's check reads any `<word>` as HTML, inline code it skips."""
    parts = re.split(r"(```.*?```|~~~.*?~~~|`[^`\n]*`)", text, flags=re.S)
    return "".join(p if i % 2 else HTML_TAG_RE.sub(lambda m: f"`{m.group(0)}`", p) for i, p in enumerate(parts))


def comment(path: Path, login: str, source: str, ref: str | None, body: str) -> str:
    if source not in COMMENT_SOURCES:
        raise SystemExit(f"source must be one of {', '.join(COMMENT_SOURCES)}")
    if not LOGIN_RE.match(login):
        raise SystemExit("login is not a GitHub login")
    body = body.strip()
    if not body or len(body) > 8000:
        raise SystemExit("a comment body is 1 to 8000 characters")
    tag = html_in(body)
    if tag:
        raise SystemExit(
            f"{path}: no HTML in a comment ({tag!r}); a placeholder like <n> is fine, write a tag in backticks"
        )
    body = code_placeholders(body)
    if re.search(r"^#{1,3}\s", body, re.M):
        raise SystemExit("a comment body has no ##/### headings (they end the entry)")
    text = path.read_text()
    now = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M")
    heading = f"{now} UTC · @{login} · {source}" + (f" · {ref[:80]}" if ref else "")
    existing = set(re.findall(r"^### (.+)$", text, re.M))
    n = 2
    base = heading
    while heading in existing:
        heading = f"{base} · {n}"
        n += 1
    entry = f"### {heading}\n{body}\n"
    found = re.search(r"^## Comments\s*$", text, re.M)
    if found:
        if re.search(r"^## ", text[found.end() :], re.M):
            raise SystemExit("## Comments is not the last section; move it to the end first")
        new = text.rstrip("\n") + "\n\n" + entry
    else:
        new = text.rstrip("\n") + "\n\n## Comments\n\n" + entry
    path.write_text(new)
    return heading


# Migration -----------------------------------------------------------------------------
def git(repo: Path, *args: str) -> str:
    """git in the repo, with dates in UTC (`%as` is the author's date in UTC), the clock of `updated:` and comments."""
    if args and args[0] == "log":
        args = ("log", "--date=format-local:%Y-%m-%d", *(a.replace("%as", "%ad") for a in args[1:]))
    env = {**os.environ, "TZ": "UTC"}
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, env=env
    ).stdout.strip()


def inventory(repo: Path) -> dict:
    out: dict = {"project_yaml": None, "plans": [], "features": [], "worklog": [], "other_numbered": []}
    pj = repo / "docs" / "project.yaml"
    if pj.is_file():
        data = yaml.safe_load(pj.read_text()) or {}
        out["project_yaml"] = {k: data.get(k) for k in ("schema", "plan", "plans", "phases") if k in data}
    for cand in [repo / "docs" / "plan.md", repo / "PLAN.md", *sorted((repo / "docs" / "plans").glob("*.md"))]:
        if cand.is_file() and cand.name.lower() != "readme.md":
            out["plans"].append(str(cand.relative_to(repo)))
    fdir = repo / "docs" / "features"
    if fdir.is_dir():
        rows = plan_rows(repo, out["plans"])
        legacy = legacy_phases(repo)
        for f in sorted(fdir.glob("*.md")):
            if f.name.lower() == "readme.md":
                continue
            meta, _, err = split(f.read_text())
            out["features"].append(
                {
                    "file": str(f.relative_to(repo)),
                    "title": meta.get("title"),
                    "status": meta.get("status"),
                    "phase": feature_phase(f.name, meta, rows, legacy),
                    "plan": meta.get("plan"),
                    "component": meta.get("component"),
                    "error": err,
                }
            )
    wdir = repo / "docs" / "worklog"
    if wdir.is_dir():
        out["worklog"] = [str(p.relative_to(repo)) for p in sorted(wdir.rglob("*.md"))]
    return out


def plan_rows(repo: Path, plans: list[str]) -> list[tuple[str, str]]:
    """(legacy id, row text) for each numbered table row of the old plans: `plan/3` for docs/plan.md's row
    `| 3. Actions … |`, `<name>/3` for a docs/plans/<name>.md row."""
    out = []
    for rel in plans:
        stem = "plan" if Path(rel).name.lower() in ("plan.md",) else Path(rel).stem
        try:
            text = (repo / rel).read_text()
        except OSError:
            continue
        for line in text.splitlines():
            m = re.match(r"^\|\s*(?:\[)?(?:Phase |Step )?(\d+[a-z]?)[.:)\s]", line, re.I)
            if m:
                out.append((f"{stem}/{m.group(1)}", line))
    return out


def legacy_phases(repo: Path) -> dict[str, str]:
    """legacy id → epic/NN-slug, from the PHASE.md files' legacy_ids (an epic/ that a setup has begun)."""
    out = {}
    for pf in sorted((repo / "epic").glob("*/PHASE.md")) if (repo / "epic").is_dir() else []:
        for lid in split(pf.read_text())[0].get("legacy_ids") or []:
            out[str(lid)] = f"epic/{pf.parent.name}"
    return out


def feature_phase(name: str, meta: dict, rows: list[tuple[str, str]], legacy: dict[str, str]) -> str:
    """Where a docs/features file goes: its v1 `phase:`/`plan:`, else the old plan row that links it or names its
    number, mapped to the epic/ phase whose legacy_ids hold it when there is one; else `unplaced`."""
    m = TASK_FILE_RE.match(name)
    lid = next((str(meta[k]) for k in ("phase", "plan") if meta.get(k) not in (None, "")), None)
    if not lid and m:
        num = m.group("number")
        pat = re.compile(rf"features/{re.escape(name)}|\bfeatures?\s+{num}\b", re.I)
        lid = next((rid for rid, line in rows if pat.search(line)), None)
    if not lid:
        return "unplaced"
    return f"{lid} -> {legacy[lid]}" if lid in legacy else lid


def file_dates(repo: Path, rel: str) -> tuple[str | None, str | None, str | None]:
    """(created, updated, first author login guess) from git history."""
    try:
        log = git(repo, "log", "--follow", "--format=%as", "--", rel).splitlines()
    except subprocess.CalledProcessError:
        return None, None, None
    return (log[-1] if log else None), (log[0] if log else None), None


def rewrite_links(repo: Path, text: str, old_dir: Path, new_dir: Path) -> tuple[str, list[str]]:
    """Relative links written from old_dir, rewritten for new_dir; a link to a moved task follows it into epic/.
    Returns the text and the links that still don't resolve (old plans: point them at the PHASE.md by hand)."""
    broken = []
    tasks = {f.name: f for f in (repo / "epic").glob("*/*.md")} if (repo / "epic").is_dir() else {}

    def fix(m):
        href = m.group("href")
        path, _, frag = href.partition("#")
        if not path or re.match(r"^[a-z][a-z0-9+.-]*:", path, re.I) or path.startswith("/"):
            return m.group(0)
        target = (old_dir / path).resolve()
        if not target.exists() and target.name in tasks:
            target = tasks[target.name].resolve()
        if not target.exists():
            broken.append(href)
            return m.group(0)
        new = os.path.relpath(target, new_dir.resolve()) + (f"#{frag}" if frag else "")
        return m.group(0).replace(f"({href}", f"({new}", 1)

    parts = re.split(r"(```.*?```|~~~.*?~~~)", text, flags=re.S)
    parts = [x if i % 2 else LINK_RE.sub(fix, x) for i, x in enumerate(parts)]
    return "".join(parts), broken


def migrate_feature(
    repo: Path,
    src: Path,
    to: Path,
    reporter: str | None,
    use_git: bool,
    keep_title: bool = False,
    keep_ready: bool = False,
    move_only: bool = False,
) -> Path:
    rel = str(src.resolve().relative_to(repo.resolve()))
    dest = to / src.name
    in_place = src.resolve() == dest.resolve()
    if to.name == BACKLOG:
        find_phase_dir(repo, BACKLOG)
    elif move_only:  # the move commit holds renames only; the PHASE.md comes with the convert commit
        to.mkdir(parents=True, exist_ok=True)
    elif not (to / "PHASE.md").is_file():
        raise SystemExit(f"{to.relative_to(repo)}/PHASE.md does not exist: write the phase first (new-phase)")
    if move_only:
        if not in_place:
            if use_git:
                git(repo, "mv", rel, str(dest.relative_to(repo)))
            else:
                src.rename(dest)
        return dest
    old_dir = src.parent
    if in_place:  # moved in an earlier commit: links were written from where git last saw it
        hist = path_history(repo, rel) if use_git else []
        before = next((h["path"] for h in hist if h["path"] and not h["path"].startswith("epic/")), None)
        if before:
            old_dir = repo / Path(before).parent
    text = src.read_text()
    meta, body, err = split(text)
    if err:
        raise SystemExit(f"{rel}: {err}")
    m = TASK_FILE_RE.match(src.name)
    if not m:
        raise SystemExit(f"{rel}: not named NNN-slug.md")
    created, updated, _ = file_dates(repo, rel) if use_git else (None, None, None)
    status = str(meta.get("status") or "draft")
    values: dict = {"status": V1_STATUS.get(status, status if status in STATUSES else "todo")}
    if status == "ready" and keep_ready:
        values["ready"] = True
    elif status == "ready":
        print(
            f"note: {rel} was ready (queued for the factory); ready: true not carried over, the owner re-queues it "
            "after the evidence check (--keep-ready keeps it)",
            file=sys.stderr,
        )
    pr = meta.get("priority")
    if isinstance(pr, int) and not isinstance(pr, bool):
        values["priority"] = V1_PRIORITY.get(pr, "lowest")
    for key in ("phase", "plan", "subtasks", "id"):
        values[key] = None
    values["reporter"] = meta.get("reporter") or reporter_for(repo, reporter)
    values["created"] = str(meta.get("created") or created or today())
    values["updated"] = max(today(), values["created"])
    if not keep_title and meta.get("title"):
        titled = area_title(repo, meta.get("component"), str(meta["title"]))
        if titled != meta["title"]:
            values["title"] = titled
    new = fm_set(text, values)
    subtasks = meta.get("subtasks") or []
    if subtasks:
        new = add_checks(new, [str(s) for s in subtasks])
    new = checkboxes_in_done_when(new)
    new = fold_work_log(new, values["reporter"])
    new, broken = rewrite_links(repo, new, old_dir, to)
    for href in broken:
        print(
            f"note: {dest.relative_to(repo)}: link {href!r} doesn't resolve: point it at the PHASE.md or task that "
            "replaced it",
            file=sys.stderr,
        )
    if not in_place:
        if use_git:
            git(repo, "mv", rel, str(dest.relative_to(repo)))
        else:
            src.rename(dest)
    dest.write_text(new)
    return dest


def add_checks(text: str, items: list[str]) -> str:
    lines = "\n".join(f"- [ ] {i}" for i in items)
    if re.search(r"^## Done when\s*$", text, re.M):
        return re.sub(r"^(## Done when\s*\n)", lambda m: m.group(1) + lines + "\n", text, count=1, flags=re.M)
    return text.rstrip("\n") + "\n\n## Done when\n" + lines + "\n"


LIVE_CHECK_RE = re.compile(
    r"\b(live|real (?:site|repo|cluster|run|phone|device|jira|account)|on the (?:site|cluster|phone|homelab)|"
    r"in production|production|end[- ]to[- ]end on|manually|by hand|owner|after (?:the )?(?:deploy|merge|release))\b",
    re.I,
)


# A check about the future or a recurring duty is never done at migration time, even on a done feature.
FUTURE_CHECK_RE = re.compile(
    r"\b(?:before (?:the |its |their |a |an )?(?:\d{4}-\d{2}|\d{1,2} \w+ \d{4}|\w+ \d{4}|[^.;]*?\b(?:end|expir\w*|"
    r"deadline|renewal|rotation|cut-?off|sunset|retirement|eol)\b)|by (?:the )?(?:\d{4}-\d{2}|end of|\w+ \d{4})|"
    r"every (?:day|night|week|month|quarter|year|time|run|release|\d+)|each (?:day|week|month|quarter|year|release)|"
    r"re-?appl(?:y|ied|ies)|re-?run (?:each|every)|renew(?:s|ed|al)?|re-?new(?:ed)?|"
    r"next (?:day|week|month|quarter|year|release|renewal|rotation|run|time|cycle)|annual(?:ly)?|yearly|monthly|"
    r"weekly|recurring|periodic(?:ally)?|from now on)\b",
    re.I,
)


def stays_open(item: str) -> bool:
    """A Done when item that migration leaves unticked on a done feature: a live check or a future/recurring one."""
    return bool(LIVE_CHECK_RE.search(item) or FUTURE_CHECK_RE.search(item))


def checkboxes_in_done_when(text: str) -> str:
    """Plain bullets under ## Done when become `- [ ]`, or `- [x]` when the task is done, except live checks (a real
    site, the cluster, the owner, after a deploy) and future or recurring ones (before <date>, every …, re-applied,
    renewed, next …), which stay unticked until something shows them done."""
    meta = split(text)[0]
    done = meta.get("status") == "done"
    out, inside, fence = [], False, False
    for line in text.split("\n"):
        if line.startswith("## "):
            inside = line.strip().lower() == "## done when"
        if line.lstrip().startswith("```"):
            fence = not fence
        bm = re.match(r"^([-*+]|\d+[.)])\s+(?!\[[ xX]\])(.*)$", line)
        if inside and not fence and bm:
            mark = "x" if done and not stays_open(bm.group(2)) else " "
            line = f"- [{mark}] {bm.group(2)}"
        elif (
            inside
            and not fence
            and not line.startswith(("#", " ", "\t", "-", "*", "+"))
            and line.strip()
            and not re.match(r"^\d+[.)]", line)
        ):
            mark = "x" if done and not stays_open(line) else " "
            line = f"- [{mark}] {line.strip()}"
        out.append(line)
    return "\n".join(out)


def fold_work_log(text: str, login: str) -> str:
    """A `## Work log` section becomes `migration` comments at the end (one per ### entry, or one for the lot)."""
    m = re.search(r"^## Work log\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    if not m:
        return text
    log = m.group(1).strip()
    text = (text[: m.start()] + text[m.end() :]).rstrip("\n") + "\n"
    if not log:
        return text
    entries = re.split(r"^### +(.+)$", log, flags=re.M)
    now = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M")
    blocks = []
    if len(entries) == 1:
        blocks.append(("work log", entries[0].strip()))
    else:
        if entries[0].strip():
            blocks.append(("work log", entries[0].strip()))
        for i in range(1, len(entries), 2):
            blocks.append((f"work log: {entries[i].strip()}"[:80], entries[i + 1].strip()))
    if not re.search(r"^## Comments\s*$", text, re.M):
        text = text.rstrip("\n") + "\n\n## Comments\n"
    for n, (ref, body) in enumerate(blocks, start=1):
        ref = re.sub(r"\s+", " ", ref)[:76] + (f" · {n}" if len(blocks) > 1 else "")
        text = text.rstrip("\n") + f"\n\n### {now} UTC · @{login} · migration · {ref}\n{body or '(empty)'}\n"
    return text


# PRs ----------------------------------------------------------------------------------
# gh pages through GraphQL up to --limit; 200 missed the older PRs of a repo with ~450 (platform-wardens).
PR_LIMIT = "10000"
PR_FIELDS = "number,title,headRefName,mergedAt,url,files,isCrossRepository"
# This repo's own task branches: a factory job (factory/NNN-slug) or a portfolio-map write (portfolio/feature-NNN-…).
OWN_BRANCH_RE = re.compile(r"^(?:factory/|portfolio/(?:[a-z]+-)*)(\d{3,})-")
BRANCH_TASK_RE = re.compile(r"(?:^|/)(\d{3,})-([a-z0-9][a-z0-9-]*)$")


def merged_prs(repo: Path, since: str | None) -> list[dict]:
    q = ["gh", "pr", "list", "--state", "merged", "--limit", PR_LIMIT, "--json", PR_FIELDS]
    if since:
        q += ["--search", f"merged:>={since}"]
    out = subprocess.run(q, cwd=repo, capture_output=True, text=True, timeout=900, check=True).stdout
    return [pr_tasks(pr) for pr in json.loads(out or "[]")]


def pr_by_number(repo: Path, number: int) -> dict | None:
    """One PR of this repo by number (a PR a task cites, in case the list missed it); None when it isn't merged."""
    try:
        out = subprocess.run(
            ["gh", "pr", "view", str(number), "--json", PR_FIELDS + ",state"],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout
        pr = json.loads(out or "{}")
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return None
    return pr_tasks(pr) if pr.get("state") == "MERGED" else None


def pr_tasks(pr: dict) -> dict:
    """Add `named` (task numbers this repo's own task branch or the title names), `branch_refs` ((number, slug) of a
    `*/NNN-slug` branch, counted only when the slug is the task's), `task_files` (numbers of the epic/ and
    docs/features/ files it changes), `tasks` (all of them), `file_stats` (path -> (additions, deletions)), and
    flatten `files`. A branch from a fork names nothing."""
    branch = "" if pr.get("isCrossRepository") else (pr.get("headRefName") or "")
    named = {m.group(1)} if (m := OWN_BRANCH_RE.match(branch)) else set()
    named |= set(re.findall(r"\b(?:task|feature)\s+(\d{3,})\b", pr.get("title") or "", re.I))
    refs = [(m.group(1), m.group(2))] if (m := BRANCH_TASK_RE.search(branch)) else []
    raw = pr.get("files") or []
    files = [f.get("path", "") if isinstance(f, dict) else str(f) for f in raw]
    stats = {
        f["path"]: (int(f.get("additions") or 0), int(f.get("deletions") or 0))
        for f in raw
        if isinstance(f, dict) and "path" in f and ("additions" in f or "deletions" in f)
    }
    in_files = set()
    for path in files:
        fm = TASK_FILE_RE.match(Path(path).name)
        if fm and path.startswith(("epic/", "docs/features/")):
            in_files.add(fm.group("number"))
    pr["named"] = sorted(named)
    pr["branch_refs"] = refs
    pr["task_files"] = sorted(in_files)
    pr["tasks"] = sorted(named | in_files | {n for n, _ in refs})
    pr["file_stats"] = stats
    pr["files"] = files[:100]
    return pr


def open_prs(repo: Path) -> list[dict]:
    out = subprocess.run(
        ["gh", "pr", "list", "--state", "open", "--limit", "500", "--json", PR_FIELDS.replace(",mergedAt", "")],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=300,
        check=True,
    ).stdout
    return [pr_tasks(pr) for pr in json.loads(out or "[]")]


def slug_matches(branch_slug: str, slug: str) -> bool:
    """A branch's slug is the task's: the same, or one is the other plus more words (two words at least)."""
    return (
        branch_slug == slug
        or branch_slug.startswith(slug + "-")
        or (slug.startswith(branch_slug + "-") and len(branch_slug.split("-")) >= 2)
    )


CITE_RE = re.compile(
    r"(?<![\w/#])(?:(?P<repo>[A-Za-z0-9][A-Za-z0-9_.-]*[A-Za-z0-9])(?P<sp> (?:PR )?|)|PR )?#(?P<n>\d+)\b"
)


HYPHENATED_WORDS = frozenset(
    "follow-up follow-ups end-to-end re-run sign-in set-up roll-out built-in add-on one-off e.g i.e etc. "
    "check-in hand-off write-up clean-up opt-in opt-out".split()
)


def cited_prs(body: str, own: set[str], known: set[str]) -> set[int]:
    """This repo's PR numbers a task cites. `<repo>#N` and `<repo> #N` (a repo-like name: one with -, _ or ., or a
    repo docs/project.yaml relates to) are that repo's PR; a bare `#N` is this repo's, unless an earlier reference on
    the same line named another repo (`infra-local #129, seen on #62`)."""
    out = set()
    for line in re.sub(r"^#+ .*$", "", body or "", flags=re.M).splitlines():
        ctx = None  # the repo the line's last explicit reference named
        for m in CITE_RE.finditer(line):
            r, sp = m.group("repo"), m.group("sp")
            explicit = bool(r) and (
                sp == "" or r in own or r in known or (re.search(r"[-_.]", r) and r.lower() not in HYPHENATED_WORDS)
            )
            if explicit:
                ctx = r
            repo = ctx if explicit or ctx else None
            if repo is None or repo in own:
                out.add(int(m.group("n")))
    return out


# Titles -------------------------------------------------------------------------------
ID_LIKE_TITLE = re.compile(
    r"^(?:[a-z0-9]+(?:[-_/.][a-z0-9]+)+|(?:phase|step|task|feature|story)\s*[\d.]+[a-z]?\b.*|[\d.]+[a-z]?|todo\b.*)$",
    re.I,
)
AREA_PREFIX_RE = re.compile(r"^[^:]{2,60}: \S")


def catalogue_names() -> dict[str, str]:
    names = {}
    for area in load_areas()["areas"]:
        names[area["id"]] = area["name"]
        for sub in area["sub"]:
            names[sub["id"]] = sub["name"]
    return names


def component_label(repo: Path, cid: str | None) -> str | None:
    """The area label a task title starts with: 'UI - sidebar', 'Backend - Job sources', 'CI/CD'."""
    if not cid:
        return None
    comps = {c["id"]: c for c in repo_components(repo)}
    cat = catalogue_names()
    c = comps.get(cid)
    if not c:
        return cat.get(cid)
    name = str(c.get("name") or cat.get(cid) or cid)
    parent = c.get("parent")
    if not parent or " - " in name:
        return name
    top, seen = parent, {cid}
    while (comps.get(top) or {}).get("parent") and top not in seen:  # level 3: the area, not the sub-area
        seen.add(top)
        top = comps[top]["parent"]
    root = str((comps.get(top) or {}).get("name") or cat.get(top) or top).split(" - ", 1)[0]
    if name.lower().startswith(root.lower() + " ") and len(name) > len(root) + 1:  # "Backend API" -> "Backend - API"
        name = name[len(root) + 1 :]
    return f"{root} - {name}"


def area_title(repo: Path, component: str | None, title: str) -> str:
    """`<area label>: <title>` unless the title already starts with an area label."""
    title = re.sub(r"\s+", " ", str(title)).strip()
    label = component_label(repo, component)
    if not label or title.lower().startswith(label.lower() + ":"):
        return title
    if re.match(r"^[^:]{2,40} - [^:]{2,40}: ", title):  # another area label already: leave it to the writer
        return title
    out = f"{label}: {title[:1].upper()}{title[1:]}"
    return out if len(out) <= 120 else out[:117].rstrip() + "..."


def title_warnings(repo: Path, n: dict) -> list[str]:
    title = str(n["meta"].get("title") or "")
    out = []
    if title and ID_LIKE_TITLE.match(title.strip()):
        out.append(f"title {title!r} reads like an id: write what it delivers in plain words (reference/writing.md)")
    if n["kind"] == "task" and title:
        label = component_label(repo, n["meta"].get("component"))
        if label and not AREA_PREFIX_RE.match(title):
            out.append(f"title does not start with its area ({label}: …)")
    return out


# Evidence -----------------------------------------------------------------------------
PATH_RE = re.compile(r"`([A-Za-z0-9_.\-/]+/[A-Za-z0-9_.\-]+|[A-Za-z0-9_\-]+\.[a-z]{1,5})`")


def staged_renames(repo: Path) -> dict[str, str]:
    """new path -> old path for renames in the index (a setup before its commit)."""
    try:
        out = git(repo, "diff", "--cached", "--name-status", "-M")
    except subprocess.CalledProcessError:
        return {}
    pairs = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if parts[0].startswith("R") and len(parts) == 3:
            pairs[parts[2]] = parts[1]
    return pairs


def path_history(repo: Path, rel: str) -> list[dict]:
    """Oldest last: [{'commit', 'date', 'path'}] for rel and the names it had (git log --follow)."""
    old = staged_renames(repo).get(rel)
    hist = []
    for target in [p for p in (rel, old) if p]:
        try:
            out = git(repo, "log", "--follow", "--format=@%H %as", "--name-only", "--", target)
        except subprocess.CalledProcessError:
            continue
        cur = None
        for line in out.splitlines():
            if line.startswith("@"):
                h, d = line[1:].split(" ", 1)
                cur = {"commit": h, "date": d, "path": None}
                hist.append(cur)
            elif line.strip() and cur and cur["path"] is None:
                cur["path"] = line.strip()
        if hist:
            break
    return hist


PLAN_PATHS = ("docs/plan.md", "PLAN.md", "docs/plans")


def oldest_commit(repo: Path, *args: str) -> tuple[str | None, str | None]:
    """(date, first file) of the oldest commit `git log <args>` lists."""
    try:
        out = git(repo, "log", "--format=@%as", "--name-only", *args)
    except subprocess.CalledProcessError:
        return None, None
    best: tuple[str | None, str | None] = (None, None)
    cur = None
    for line in out.splitlines():
        if line.startswith("@"):
            cur = line[1:].strip()
            if best[0] is None or cur <= best[0]:
                best = (cur, None)
        elif line.strip() and cur == best[0] and best[1] is None:
            best = (cur, line.strip())
    return best


def first_plan(repo: Path, hist: list[dict], number: str | None = None, slug: str | None = None) -> dict:
    """What the file said before it reached epic/ (path, title, status, phase) and when the work was first planned:
    the oldest of the file's first commit (renames followed, and any file of the same number in docs/features/ or
    epic/, for a rename git lost) and the first commit that added the old plan row naming it (its link or title).
    An onboarding PR that wrote the feature file from an older plan row is not the plan's date."""
    if not hist:
        return {}
    first = hist[-1]
    before = next((h for h in hist if h["path"] and not h["path"].startswith("epic/")), None)
    out = {"date": first["date"], "path": (before or first)["path"]}
    if before:
        try:
            meta = split(git(repo, "show", f"{before['commit']}:{before['path']}"))[0]
        except subprocess.CalledProcessError:
            meta = {}
        out.update({k: meta.get(k) for k in ("title", "status", "phase", "plan") if meta.get(k) is not None})
    if number:
        same, _ = oldest_commit(
            repo, "--diff-filter=A", "--", f":(glob)docs/features/{number}-*.md", f":(glob)epic/**/{number}-*.md"
        )
        if same and same < out["date"]:
            out["date"] = same
        needles = [f"{number}-{slug}"] if slug else []
        if len(str(out.get("title") or "")) >= 12:
            needles.append(str(out["title"]))
        for needle in needles:
            for plan in PLAN_PATHS:
                d, f = oldest_commit(repo, f"-S{needle}", "--", plan)
                if d and d < out["date"]:
                    out["date"], out["path"] = d, f or plan
    return out


def mentioned_paths(repo: Path, body: str) -> list[dict]:
    seen, out = set(), []
    for m in PATH_RE.finditer(body or ""):
        rel = m.group(1).strip("/")
        if rel in seen or rel.startswith(("epic/", "http")):
            continue
        seen.add(rel)
        target = repo / rel
        last = None
        if target.exists():
            with contextlib.suppress(subprocess.CalledProcessError):
                last = git(repo, "log", "-1", "--format=%as", "--", rel) or None
        out.append({"path": rel, "exists": target.exists(), "last_change": last})
    return out[:20]


def commits_naming(repo: Path, number: str) -> list[str]:
    pat = rf"(task|feature|#)[ -]?0*{int(number)}\b|\b{number}-[a-z]"
    try:
        out = git(repo, "log", "-E", "-i", f"--grep={pat}", "--format=%h %as %s", "-n", "10")
    except subprocess.CalledProcessError:
        return []
    return [line for line in out.splitlines() if line]


REMOVAL_TITLE_RE = re.compile(
    r"^(?:[\w./-]+:\s*)?(?:remove|delete|drop|destroy|revert|retire|deprecate|decommission|tear down|clean up)\b", re.I
)


def removal_only(pr: dict, paths: list[dict]) -> bool:
    """The PR's diff only deletes, in the files the task names (or in all its code files when it touches none of
    them): infra-azure #29 deleting a resource group didn't build the task that cites it."""
    stats = pr.get("file_stats") or {}
    files = code_files(list(stats))
    if not files:
        return False
    named = [p["path"].rstrip("/") for p in paths]
    rel = [f for f in files if any(f == n or f.startswith(n + "/") for n in named)] or files
    added, deleted = sum(stats[f][0] for f in rel), sum(stats[f][1] for f in rel)
    if added == 0:
        return deleted > 0
    # a PR titled as a removal that takes out more than it adds (a line commented out, a stub left behind)
    return bool(REMOVAL_TITLE_RE.match(pr.get("title") or "")) and deleted > added


def own_names(repo: Path) -> set[str]:
    """The names this repo goes by in a `<repo>#N`: its GitHub name, its folder and docs/project.yaml's name."""
    try:
        pname = (yaml.safe_load((repo / "docs" / "project.yaml").read_text()) or {}).get("name")
    except (OSError, yaml.YAMLError):
        pname = None
    return {x for x in (repo_name(repo), repo.name, pname) if x}


def known_repos(repo: Path) -> set[str]:
    """Other repos' names: docs/project.yaml's relations and every `<name>#N` written anywhere in epic/."""
    out = set()
    try:
        data = yaml.safe_load((repo / "docs" / "project.yaml").read_text()) or {}
        out |= {str(r["repo"]) for r in data.get("relations") or [] if isinstance(r, dict) and r.get("repo")}
    except (OSError, yaml.YAMLError, AttributeError):
        pass
    for f in (repo / "epic").rglob("*.md") if (repo / "epic").is_dir() else []:
        with contextlib.suppress(OSError, UnicodeDecodeError):
            out |= set(re.findall(r"(?<![\w/])([A-Za-z0-9][A-Za-z0-9_.-]*[A-Za-z0-9])#\d+\b", f.read_text()))
    return out


def code_files(files: list[str]) -> list[str]:
    return [f for f in files if not f.startswith(("epic/", "docs/")) and not f.endswith(".md")]


def task_evidence(repo: Path, t: dict, merged: list[dict] | None, opened: list[dict] | None) -> dict:
    hist = path_history(repo, t["file"])
    names = {h["path"] for h in hist if h["path"]} | {t["file"]}
    num = t["number"]

    slug = TASK_FILE_RE.match(Path(t["file"]).name).group("slug")
    slug_words = slug.split("-")

    cited = cited_prs(t["body"], own_names(repo), known_repos(repo))

    def mine(pr):
        """Named by this repo's task branch (`factory/NNN-…`) or the title, cited in the task (`#57`, `<repo>#57`),
        a `*/NNN-slug` branch whose slug is the task's (a bare number in another branch is not enough: homelab-gitops
        deploys other repos' features on their numbers), the branch is the task's slug, or a focused PR that changes
        its file."""
        if num in pr.get("named", []) or pr["number"] in cited:
            return True
        if any(n == num and slug_matches(rest, slug) for n, rest in pr.get("branch_refs", [])):
            return True
        branch = (pr.get("headRefName") or "").rsplit("/", 1)[-1]
        if len(slug_words) >= 2 and (
            branch == slug
            or branch.startswith(slug + "-")
            or slug.startswith(branch + "-")
            and len(branch.split("-")) >= 2
        ):
            return True
        touched = bool(names & set(pr["files"])) or num in pr.get("task_files", [])
        return touched and len(pr.get("task_files", [])) <= 2

    paths = mentioned_paths(repo, t["body"])
    built = [
        {
            "number": pr["number"],
            "title": pr["title"],
            "merged": (pr.get("mergedAt") or "")[:10],
            "branch": pr.get("headRefName"),
            "code_files": code_files(pr["files"])[:10],
            "code_changes": len(code_files(pr["files"])),
            "cited": pr["number"] in cited,
            "removal_only": removal_only(pr, paths),
        }
        for pr in (merged or [])
        if mine(pr)
    ]
    inflight = [
        {
            "number": pr["number"],
            "title": pr["title"],
            "branch": pr.get("headRefName"),
            "code_changes": len(code_files(pr["files"])),
        }
        for pr in (opened or [])
        if mine(pr)
    ]
    done, total, _ = checklist(sec(t["secs"], "Done when"))
    status = str(t["meta"].get("status") or "todo")
    shipped = [b for b in built if b["code_changes"] and not b["removal_only"]]  # a removal builds nothing
    if status == "done" or (shipped and (total == 0 or done == total)):
        inflight_work = [b for b in inflight if b["code_changes"]]  # a docs-only PR doesn't reopen finished work
    else:
        inflight_work = inflight
    if status == "rejected":
        hint, why = "rejected", "the owner rejected it"
    elif status == "blocked" and not (shipped and (total == 0 or done == total)):
        hint, why = "blocked", "blocked in the file; keep it while the reason in its comments still holds"
    elif shipped and (total == 0 or done == total) and not inflight_work:
        hint, why = "done", f"merged with code changes in {', '.join('#%d' % b['number'] for b in shipped)}"
    elif not shipped and not inflight_work and total and done == total and all(p["exists"] for p in paths):
        hint, why = (
            "check",
            "no PR names it, but every check is ticked and the files it names exist: read the code, it may have been "
            "built before PRs were used",
        )
    elif shipped or inflight_work or (total and done):
        bits = []
        if shipped:
            bits.append("merged code in " + ", ".join("#%d" % b["number"] for b in shipped))
        if inflight_work:
            bits.append("open PR " + ", ".join("#%d" % b["number"] for b in inflight_work))
        if total:
            bits.append(f"{done} of {total} checks ticked")
        hint, why = "in-progress", "; ".join(bits)
        if shipped and not inflight_work and total and done < total:
            why += ": tick the checks the code shows done, then it may be done"
    elif paths and all(p["exists"] for p in paths) and status == "todo":
        hint, why = "check", "no PR names it, but every file it names exists: read them, it may be built"
    else:
        hint, why = status, "no PR builds it" if built else "no PR or commit names it"
    removals = [b for b in built if b["removal_only"]]
    if removals:
        why += "; cited, removal only: " + ", ".join("#%d" % b["number"] for b in removals)
    first_merge = min((b["merged"] for b in built if b["merged"] and not b["removal_only"]), default=None)
    created = str(t["meta"].get("created") or "")
    return {
        "file": t["file"],
        "number": num,
        "title": t["meta"].get("title"),
        "created": created,
        "created_fix": first_merge if first_merge and created and first_merge < created else None,
        "component": t["meta"].get("component"),
        "status": status,
        "checks": [done, total],
        "planned": first_plan(repo, hist, num, slug),
        "merged_prs": built,
        "open_prs": inflight,
        "commits": commits_naming(repo, num),
        "paths": paths,
        "suggested_status": hint,
        "why": why,
        "differs": hint not in (status, "check"),
    }


def evidence(repo: Path, files: list[str], remote: bool, only_open: bool = False) -> list[dict]:
    doc = load(repo)
    merged = opened = None
    if remote:
        try:
            merged, opened = merged_prs(repo, None), open_prs(repo)
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
            print(f"warning: gh failed ({exc}); PRs not checked", file=sys.stderr)
    wanted = {str(Path(f)) for f in files}
    tasks = [
        t
        for t in doc["tasks"]
        if (not wanted or t["file"] in wanted or str(repo / t["file"]) in wanted) and not (only_open and not is_open(t))
    ]
    if merged is not None:  # a PR a task cites but the list doesn't hold: ask for it by number
        own, known = own_names(repo), known_repos(repo)
        have = {pr["number"] for pr in merged}
        missing = sorted({n for t in tasks for n in cited_prs(t["body"], own, known)} - have)
        for n in missing[:100]:
            pr = pr_by_number(repo, n)
            if pr:
                merged.append(pr)
    return [task_evidence(repo, t, merged, opened) for t in tasks]


def repo_name(repo: Path) -> str:
    try:
        url = git(repo, "remote", "get-url", "origin")
    except subprocess.CalledProcessError:
        return repo.name
    return re.sub(r"\.git$", "", url.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]) or repo.name


OPEN = ("todo", "in-progress", "blocked")


def is_open(n: dict) -> bool:
    return str(n["meta"].get("status") or "todo") in OPEN


PLACEHOLDER_RE = re.compile(r"^\s*(?:- \[ \] )?TODO\b|<one line|<what|<the problem", re.M)


def format_gaps(repo: Path, n: dict, comps: set[str] | None) -> list[str]:
    """What an item lacks against the format and reference/writing.md (beyond check's errors)."""
    meta, secs, kind = n["meta"], n["secs"], n["kind"]
    gaps = list(title_warnings(repo, n))
    if not meta.get("summary"):
        gaps.append("no summary: one sentence for the card")
    if kind == "task":
        for name in ("What", "Why", "Done when"):
            body = sec(secs, name)
            if not body or not body.strip():
                gaps.append(f"## {name} is missing or empty")
        if not checklist(sec(secs, "Done when"))[1] and sec(secs, "Done when"):
            gaps.append("## Done when has no - [ ] checks")
        cat = catalogue_names()
        cid = meta.get("component")
        if cid and cid not in cat and not any(c.get("id") == cid and c.get("parent") for c in repo_components(repo)):
            gaps.append(f"component {cid!r} has no area: give it a parent in docs/project.yaml or use a sub-area")
        if meta.get("status") == "in-progress" and not meta.get("assignee"):
            gaps.append("in progress with no assignee")
    if kind == "phase":
        if not n.get("backlog") and meta.get("left") in (None, ""):
            gaps.append("no left: one line of what is left")
    if PLACEHOLDER_RE.search(n.get("body") or ""):
        gaps.append("TODO placeholders from the template are still in the body")
    if kind in ("phase", "epic"):
        gaps += decided_gaps(n)
    return gaps


def history_body(ev: dict, now: str | None, repo_name: str) -> str:
    """The `migration · history` comment: what was planned, what was built, where it stands."""
    p = ev["planned"]
    lines = []
    if p:
        bits = [f"status {p['status']}"] if p.get("status") else []
        if p.get("phase"):
            bits.append(f"phase {p['phase']}")
        old = f' as "{p["title"]}"' if p.get("title") and p["title"] != ev["title"] else ""
        where = f" in {p['path']}" if p.get("path") and not p["path"].startswith("epic/") else ""
        lines.append(f"Planned: {p['date']}{where}{old}" + (f" ({', '.join(bits)})" if bits else "") + ".")
    if ev["merged_prs"]:
        parts = []
        for b in ev["merged_prs"]:
            files = ", ".join(b["code_files"][:3]) + (" …" if b["code_changes"] > 3 else "")
            if b.get("removal_only"):
                parts.append(f"{repo_name}#{b['number']} merged {b['merged']} (cited, removal only: {files})")
                continue
            parts.append(
                f"{repo_name}#{b['number']} merged {b['merged']}" + (f" ({files})" if files else " (docs only)")
            )
        lines.append("Built: " + "; ".join(parts) + ".")
    else:
        lines.append("Built: no merged PR names this task.")
    if ev["open_prs"]:
        lines.append(
            "In flight: " + ", ".join(f"{repo_name}#{b['number']} ({b['branch']})" for b in ev["open_prs"]) + "."
        )
    done, total = ev["checks"]
    if total:
        lines.append(f"Checks: {done} of {total} done.")
    word = STATUS_WORDS.get(ev["suggested_status"], ev["suggested_status"])
    verdict = (now or f"{word.lower()}, {ev['why']}").rstrip(".")
    lines.append(f"Now: {verdict}.")
    return "\n".join(lines)


AREAS_FILE = Path(__file__).resolve().parents[1] / "templates" / "areas.yaml"


def load_areas() -> dict:
    return yaml.safe_load(AREAS_FILE.read_text())


def repo_components(repo: Path) -> list[dict]:
    try:
        data = yaml.safe_load((repo / "docs" / "project.yaml").read_text()) or {}
    except (OSError, yaml.YAMLError):
        return []
    return [c for c in data.get("components") or [] if isinstance(c, dict) and c.get("id")]


def match_areas(text: str, repo: Path, limit: int = 5) -> list[tuple[int, str, str, bool]]:
    """(score, component id, name, in the repo) for the sub-areas and repo components the words point to."""
    words = text.lower()
    have = {c["id"]: c for c in repo_components(repo)}
    scored = []
    for area in load_areas()["areas"]:
        for sub in area["sub"]:
            score = sum(
                len(sig.split()) * 2 for sig in sub.get("signals", []) if re.search(rf"\b{re.escape(sig)}", words)
            )
            if score:
                scored.append((score, sub["id"], sub["name"], sub["id"] in have))
    for cid, c in have.items():
        name = str(c.get("name", "")).lower()
        path = str(c.get("path", "")).lower()
        score = 3 * bool(path and path in words) + sum(
            1 for w in re.findall(r"[a-z]{4,}", name) if re.search(rf"\b{w}", words)
        )
        if score and cid not in {x[1] for x in scored}:
            scored.append((score, cid, c.get("name", cid), True))
    return sorted(scored, key=lambda x: (-x[0], not x[3], x[1]))[:limit]


def cmd_areas(repo: Path, match: str | None, rtype: str | None) -> int:
    cat = load_areas()
    if match:
        hits = match_areas(match, repo)
        if not hits:
            print("no area matched: pick one from `areas`, or the closest repo component")
        for score, cid, name, have in hits:
            print(f"{score:>3}  {cid:<24} {name}{'' if have else '  (not in docs/project.yaml yet)'}")
        return 0
    have = {c["id"]: c for c in repo_components(repo)}
    if not rtype:
        try:
            rtype = (yaml.safe_load((repo / "docs" / "project.yaml").read_text()) or {}).get("type")
        except (OSError, yaml.YAMLError):
            rtype = None
    t = cat["types"].get(rtype or "", {})
    wanted = set(t.get("areas", [])) | set(t.get("optional", []))
    print(
        f"repo type: {rtype or 'unknown'}; standard areas: {', '.join(t.get('areas', [])) or 'all'}"
        + (f"; optional: {', '.join(t['optional'])}" if t.get("optional") else "")
    )
    for area in cat["areas"]:
        if wanted and area["id"] not in wanted:
            continue
        mark = "x" if area["id"] in have else " "
        print(f"[{mark}] {area['id']:<16} {area['name']}")
        for sub in area["sub"]:
            mark = "x" if sub["id"] in have else " "
            print(f"    [{mark}] {sub['id']:<22} {sub['name'].split(' - ', 1)[-1]}: {sub['hint']}")
    others = [
        c
        for c in have.values()
        if c["id"] not in {a["id"] for a in cat["areas"]}
        and c["id"] not in {s["id"] for a in cat["areas"] for s in a["sub"]}
    ]
    if others:
        print("repo components outside the catalogue (give each an area as parent):")
        for c in others:
            print(f"    {c['id']:<22} parent={c.get('parent', '-')}")
    return 0


# ADRs ---------------------------------------------------------------------------------
ADR_NAME_RE = re.compile(r"^(\d{4})-[a-z0-9]+(?:-[a-z0-9]+)*\.md$")
ADR_STATUS_RE = re.compile(r"^(proposed|accepted|deprecated|superseded by \d{4})$")
ADR_SECTIONS = ["Context", "Decision", "Considered options", "Consequences"]
ADR_TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
ADR_TABLE_HEAD = "| ADR | Title | Status | Date |\n|---|---|---|---|"
DECIDED_RE = re.compile(r"^(decided|decisions?|design decisions|decided here|key decisions)\b", re.I)
SECTION_ALIASES = {
    "options considered": "Considered options",
    "alternatives": "Considered options",
    "alternatives considered": "Considered options",
    "options": "Considered options",
    "options not chosen": "Considered options",
    "options rejected": "Considered options",
    "rejected options": "Considered options",
    "rejected alternatives": "Considered options",
    "alternatives rejected": "Considered options",
    "decision outcome": "Decision",
    "the decision": "Decision",
    "background": "Context",
    "context and problem statement": "Context",
    "problem": "Context",
    "consequences and trade-offs": "Consequences",
    "trade-offs": "Consequences",
}


def adr_dir(repo: Path) -> Path:
    return repo / "docs" / "adr"


def adr_files(repo: Path) -> list[Path]:
    d = adr_dir(repo)
    return sorted(f for f in d.glob("*.md") if ADR_NAME_RE.match(f.name)) if d.is_dir() else []


def adr_meta(path: Path) -> dict:
    meta = split(path.read_text())[0]
    return {
        "file": path.name,
        "id": ADR_NAME_RE.match(path.name).group(1),
        "title": str(meta.get("title") or ""),
        "status": str(meta.get("status") or ""),
        "date": str(meta.get("date") or ""),
    }


def adr_errors(repo: Path) -> list[str]:
    """homelab-gitops scripts/check_adrs.py's rules, for any repo's docs/adr."""
    files = adr_files(repo)
    ids = {ADR_NAME_RE.match(f.name).group(1) for f in files}
    errors, seen = [], {}
    if (repo / "docs" / "decisions").is_dir():
        errors.append("docs/decisions/ still exists: `epic.py adr migrate` moves it to docs/adr/")
    for f in files:
        fid = ADR_NAME_RE.match(f.name).group(1)
        if fid in seen:
            errors.append(f"{f.name}: duplicate id {fid} (also {seen[fid]})")
        seen[fid] = f.name
        text = f.read_text()
        m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        if not m:
            errors.append(f"{f.name}: no front matter")
            continue
        try:
            fm = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError as exc:
            errors.append(f"{f.name}: front matter is not valid YAML ({exc})")
            continue
        errs = []
        if str(fm.get("id")) != fid:
            errs.append(f"id {fm.get('id')!r} does not match the file name")
        if not isinstance(fm.get("title"), str) or not fm["title"].strip():
            errs.append("title missing")
        st = str(fm.get("status", ""))
        if not ADR_STATUS_RE.match(st):
            errs.append(f"status {fm.get('status')!r} is not proposed|accepted|deprecated|superseded by NNNN")
        elif st.startswith("superseded by") and st[-4:] not in ids:
            errs.append(f"{st!r} points to an ADR that doesn't exist")
        if not isinstance(fm.get("date"), dt.date):
            errs.append("date must be YYYY-MM-DD")
        for key in ("deciders", "related_repos"):
            if not isinstance(fm.get(key), list) or not fm[key]:
                errs.append(f"{key} must be a non-empty list")
        body = text[m.end() :]
        if not re.search(rf"^# {fid}\. ", body, re.M):
            errs.append(f"first heading must be '# {fid}. <title>'")
        found = re.findall(r"^## (.+?)\s*$", body, re.M)
        if [x for x in found if x in ADR_SECTIONS] != ADR_SECTIONS:
            errs.append(f"sections must include {ADR_SECTIONS} in that order (found {found})")
        for target in re.findall(r"\]\((\d{4}-[^)#]+\.md)", body):
            if not (adr_dir(repo) / target).exists():
                errs.append(f"broken link to {target}")
        errors += [f"{f.name}: {e}" for e in errs]
    if files:
        idx = adr_dir(repo) / "README.md"
        index = idx.read_text() if idx.exists() else ""
        for f in files:
            n = index.count(f"]({f.name})")
            if n != 1:
                errors.append(f"README.md: {f.name} listed {n} times (expected 1; run `adr index`)")
    return errors


def adr_index(repo: Path) -> Path:
    """Write docs/adr/README.md's table from the ADR files (and template.md when missing), keeping the intro."""
    d = adr_dir(repo)
    d.mkdir(parents=True, exist_ok=True)
    if not (d / "template.md").exists():
        (d / "template.md").write_text((ADR_TEMPLATES / "adr.md").read_text())
    idx = d / "README.md"
    text = idx.read_text() if idx.exists() else (ADR_TEMPLATES / "adr-README.md").read_text()
    kept = index_notes(text)
    rows = []
    for f in adr_files(repo):
        a = adr_meta(f)
        title, status = cell(a["title"]), a["status"]
        old_title, old_status = kept.get(a["file"], ("", ""))
        rows.append(
            f"| [{a['id']}]({a['file']}) | {keep_note(title, old_title)} | {keep_note(status, old_status)} "
            f"| {a['date']} |"
        )
    lines = text.rstrip("\n").split("\n")
    start = next((i for i, x in enumerate(lines) if re.match(r"^\|\s*ADR\s*\|", x)), None)
    if start is None:
        new = text.rstrip("\n") + "\n\n" + ADR_TABLE_HEAD + ("\n" + "\n".join(rows) if rows else "") + "\n"
    else:
        end = start
        while end < len(lines) and lines[end].startswith("|"):
            end += 1
        new = "\n".join(lines[:start] + ADR_TABLE_HEAD.split("\n") + rows + lines[end:]).rstrip("\n") + "\n"
    idx.write_text(new)
    return idx


def index_notes(text: str) -> dict[str, tuple[str, str]]:
    """{ADR file: (title cell, status cell)} of the index's rows, to keep the notes written there by hand."""
    out = {}
    for line in text.splitlines():
        m = re.match(r"^\|\s*\[\d{4}\]\(([^)]+)\)\s*\|(.*)\|\s*$", line)
        if m:
            cells = [c.strip() for c in re.split(r"(?<!\\)\|", m.group(2))]
            if len(cells) >= 2:
                out[m.group(1)] = (cells[0], cells[1])
    return out


def keep_note(value: str, old: str) -> str:
    """The cell's value with the note a person added after it in the index (`Title (amends 0005)`, `accepted (in
    part)`), kept while the value itself is unchanged; a changed value drops the note."""
    if old.startswith(value) and len(old) > len(value) and old[len(value)] in " ;,(—–-":
        return old
    return value


def add_decision_link(repo: Path, node_file: Path, adr: Path, title: str) -> None:
    """Add `- [ADR NNNN: title](rel)` under the node's ## Decisions section (made before ## Comments when missing)."""
    rel = os.path.relpath(adr, node_file.parent)
    aid = ADR_NAME_RE.match(adr.name).group(1)
    line = f"- [ADR {aid}: {title}]({rel})"
    text = node_file.read_text()
    if f"]({rel})" in text:
        return
    m = re.search(r"^## Decisions\s*\n", text, re.M)
    if m:
        nxt = re.search(r"^## ", text[m.end() :], re.M)
        at = m.end() + (nxt.start() if nxt else len(text) - m.end())
        body = text[m.end() : at].rstrip("\n")
        new = text[: m.end()] + (body + "\n" if body else "") + line + "\n\n" + text[at:].lstrip("\n")
    else:
        c = re.search(r"^## Comments\s*$", text, re.M)
        block = f"## Decisions\n{line}\n\n"
        new = (text[: c.start()] + block + text[c.start() :]) if c else text.rstrip("\n") + "\n\n" + block
    node_file.write_text(fm_set(new.rstrip("\n") + "\n", {"updated": today()}))


def adr_new(
    repo: Path,
    title: str,
    status: str,
    deciders: list[str],
    related: list[str],
    slug: str | None,
    node: str | None,
    date: str | None = None,
) -> Path:
    if not ADR_STATUS_RE.match(status):
        raise SystemExit("status is proposed, accepted, deprecated or superseded by NNNN")
    d = adr_dir(repo)
    d.mkdir(parents=True, exist_ok=True)
    nums = [int(ADR_NAME_RE.match(f.name).group(1)) for f in adr_files(repo)]
    aid = f"{(max(nums) + 1) if nums else 1:04d}"
    path = d / f"{aid}-{slug or slugify(title, 7)}.md"
    meta = {
        "id": aid,
        "title": title,
        "status": status,
        "date": date or today(),
        "deciders": deciders,
        "related_repos": related or [repo_name(repo)],
    }
    related_lines = ""
    if node:
        nf = repo / node
        if not nf.is_file():
            raise SystemExit(f"{node} does not exist")
        nmeta = split(nf.read_text())[0]
        related_lines = f"\n## Related\n\n- [{nmeta.get('title', node)}]({os.path.relpath(nf, d)})\n"
    body = (
        f"\n# {aid}. {title}\n\n## Context\n\nTODO: what forces are at play and what needs a decision.\n\n"
        "## Decision\n\nTODO: what was decided, stated so someone can act on it.\n\n## Considered options\n\n"
        "1. TODO\n\n## Consequences\n\n- TODO\n" + related_lines
    )
    path.write_text(front(meta).replace(f"id: {aid}\n", f'id: "{aid}"\n') + body)
    if node:
        add_decision_link(repo, repo / node, path, title)
    adr_index_add(repo, path)
    return path


def adr_index_add(repo: Path, adr: Path) -> Path:
    """Add only this ADR's row to docs/adr/README.md (after the last row), leaving the other rows as they are;
    `adr index` is the full rewrite. Without an index or a table yet, this writes the whole index."""
    idx = adr_dir(repo) / "README.md"
    text = idx.read_text() if idx.exists() else ""
    lines = text.rstrip("\n").split("\n")
    start = next((i for i, x in enumerate(lines) if re.match(r"^\|\s*ADR\s*\|", x)), None)
    if start is None or not (adr_dir(repo) / "template.md").exists():
        return adr_index(repo)
    if f"]({adr.name})" in text:
        return idx
    a = adr_meta(adr)
    end = start
    while end < len(lines) and lines[end].startswith("|"):
        end += 1
    row = f"| [{a['id']}]({a['file']}) | {cell(a['title'])} | {a['status']} | {a['date']} |"
    idx.write_text("\n".join(lines[:end] + [row] + lines[end:]).rstrip("\n") + "\n")
    return idx


def _adr_status(raw: str) -> tuple[str, str | None]:
    """'Superseded by [0007](…)', 'Accepted (2026-11-26)', 'Rejected' → (status, date or None)."""
    low = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", raw).strip().lower()
    date = (re.search(r"\d{4}-\d{2}-\d{2}", low) or [None])[0]
    sup = re.search(r"superseded(?: by)?\D*(\d{4})", low)
    if sup:
        return f"superseded by {sup.group(1)}", date
    for word, st in (
        ("accepted", "accepted"),
        ("adopted", "accepted"),
        ("decided", "accepted"),
        ("done", "accepted"),
        ("proposed", "proposed"),
        ("draft", "proposed"),
        ("open", "proposed"),
        ("deprecated", "deprecated"),
        ("rejected", "deprecated"),
        ("withdrawn", "deprecated"),
    ):
        if word in low:
            return st, date
    return "proposed", date


def convert_adr(text: str, fid: str, owner: str, repo: str, git_date: str | None) -> tuple[str, list[str]]:
    """A docs/decisions file (status lines in the text) → the docs/adr format. Returns the text and notes."""
    notes = []
    meta, body, _ = split(text) if text.startswith("---\n") else ({}, text, None)
    lines = body.strip("\n").split("\n")
    hi = next((i for i, x in enumerate(lines) if x.startswith("# ")), None)
    title = str(meta.get("title") or "")
    if hi is not None:
        h = re.sub(r"^#\s+(?:ADR[- ]?)?0*\d+\s*[.:)\-–—]?\s*", "", lines[hi]).strip()
        title = title or h
        lines = lines[hi + 1 :]
    title = title or f"Decision {fid}"
    status, date, kept = str(meta.get("status") or ""), meta.get("date"), []
    i = 0
    while i < len(lines) and (not lines[i].strip() or re.match(r"^\s*[-*]?\s*\*\*[^*]+:\*\*", lines[i])):
        mm = re.match(r"^\s*[-*]?\s*\*\*([^*]+):\*\*\s*(.*)$", lines[i])
        if mm:
            key, val = mm.group(1).strip().lower(), mm.group(2).strip()
            while i + 1 < len(lines) and is_continuation(lines[i + 1]):  # the paragraph's next lines belong to it
                i += 1
                val = f"{val} {lines[i].strip()}".strip()
            if key == "status":
                st, d2 = _adr_status(val)
                status = val if st == "proposed" and re.search(r"supersed", val, re.I) else st
                date = date or d2
            elif key in ("date", "decided"):
                date = date or (re.search(r"\d{4}-\d{2}-\d{2}", val) or [None])[0]
            elif key in ("deciders", "decided by", "owner"):
                meta.setdefault("deciders", [x.strip(" @") for x in re.split(r"[,;]| and ", val) if x.strip()])
            else:
                kept.append(f"{mm.group(1).strip()}: {val}")
        i += 1
    rest = lines[i:]
    raw_status = status
    if status and not ADR_STATUS_RE.match(status):
        status = _adr_status(status)[0]
        if status == "proposed" and re.search(r"supersed", raw_status, re.I):
            status = ""  # a bare `superseded`: the body names the successor, below
    if not status and re.search(r"supersed", raw_status, re.I):
        sup = re.search(r"superseded\s+by\s*:?\s*\[?\s*(?:ADR[- ]?)?0*(\d{1,4})\b", re.sub(r"\s+", " ", body), re.I)
        if sup:
            status = f"superseded by {int(sup.group(1)):04d}"
        else:
            status = "deprecated"
            notes.append("superseded, but no successor named: set to deprecated")
    if not status:
        status = "accepted"
        notes.append("no status line: set to accepted")
    date = str(date or git_date or today())
    out = "\n".join(rest)
    for old, new in SECTION_ALIASES.items():
        out = re.sub(rf"^## {re.escape(old)}\s*$", f"## {new}", out, flags=re.M | re.I)
    found = re.findall(r"^## (.+?)\s*$", out, re.M)
    for name in ("Context", "Decision"):
        if name not in found:
            notes.append(f"no ## {name}: write it by hand")
    stub = "Not recorded when this decision was written; see Context and Decision."
    if "Considered options" not in found:
        m = re.search(r"^## Consequences\s*$", out, re.M)
        if m:
            out = out[: m.start()] + f"## Considered options\n\n{stub}\n\n" + out[m.start() :]
        else:
            m = re.search(r"^## Decision\s*$", out, re.M)
            nxt = re.search(r"^## ", out[m.end() :], re.M) if m else None
            at = (m.end() + nxt.start()) if nxt else len(out)
            out = out[:at].rstrip("\n") + f"\n\n## Considered options\n\n{stub}\n\n" + out[at:].lstrip("\n")
        notes.append("## Considered options added as a stub")
    if "Consequences" not in re.findall(r"^## (.+?)\s*$", out, re.M):
        m = re.search(r"^## Considered options\s*$", out, re.M)
        nxt = re.search(r"^## ", out[m.end() :], re.M)
        at = (m.end() + nxt.start()) if nxt else len(out)
        out = out[:at].rstrip("\n") + f"\n\n## Consequences\n\n{stub}\n\n" + out[at:].lstrip("\n")
        notes.append("## Consequences added as a stub")
    order = [x for x in re.findall(r"^## (.+?)\s*$", out, re.M) if x in ADR_SECTIONS]
    if order != ADR_SECTIONS and sorted(order) == sorted(ADR_SECTIONS):
        out = reorder_sections(out)
        notes.append("sections reordered to Context, Decision, Considered options, Consequences")
    elif order != ADR_SECTIONS:
        notes.append(f"sections out of order ({order}): reorder by hand")
    out = re.sub(r"\]\(\.\./decisions/", "](../adr/", out)
    fm = {
        "id": fid,
        "title": title.replace('"', "'"),
        "status": status,
        "date": date,
        "deciders": meta.get("deciders") or [owner],
        "related_repos": meta.get("related_repos") or [repo],
    }
    head = front(fm).replace(f"id: {fid}\n", f'id: "{fid}"\n').replace(f'id: "{fid}"\n', f'id: "{fid}"\n')
    lead = ("\n".join(kept) + "\n\n") if kept else ""
    return head + f"\n# {fid}. {title}\n\n" + lead + out.strip("\n") + "\n", notes


def is_continuation(line: str) -> bool:
    """A line that carries on a `**Key:** value` paragraph: not blank, not a new key, heading, list item or table."""
    s = line.strip()
    return bool(s) and not re.match(r"^(?:[-*+]\s|\d+[.)]\s|#|\||\*\*[^*]+:\*\*|>)", s)


def reorder_sections(body: str) -> str:
    """Put the four standard sections in order where they first appear; other sections keep their place after."""
    parts = re.split(r"(?=^## )", body, flags=re.M)
    head, secs = (parts[0], parts[1:]) if parts and not parts[0].startswith("## ") else ("", parts)
    std = {}
    for x in secs:
        name = x.split("\n", 1)[0][3:].strip()
        if name in ADR_SECTIONS and name not in std:
            std[name] = x
    out, placed = [], False
    for x in secs:
        name = x.split("\n", 1)[0][3:].strip()
        if name in std and std[name] is x:
            if not placed:
                out += [std[n].rstrip("\n") + "\n\n" for n in ADR_SECTIONS]
                placed = True
            continue
        out.append(x)
    return head + "".join(out)


def adr_fix(repo: Path, owner: str | None) -> dict:
    """Bring docs/adr files that fail the check into the format (front matter, heading, sections), in place."""
    owner = owner or owner_login(repo) or "unknown"
    errs = adr_errors(repo)
    bad = sorted({e.split(":", 1)[0] for e in errs if ADR_NAME_RE.match(e.split(":", 1)[0])})
    report: dict = {"fixed": [], "notes": {}}
    for name in bad:
        f = adr_dir(repo) / name
        text, notes = convert_adr(
            f.read_text(), name[:4], owner, repo_name(repo), file_dates(repo, str(f.relative_to(repo)))[0]
        )
        if text != f.read_text():
            f.write_text(text)
            report["fixed"].append(name)
            if notes:
                report["notes"][name] = notes
    adr_index(repo)
    return report


TEXT_SUFFIXES = {".md", ".yaml", ".yml", ".json", ".py", ".ts", ".tsx", ".js", ".toml", ".txt", ".html", ".j2", ".sh"}


def adr_migrate(repo: Path, owner: str | None, use_git: bool = True) -> dict:
    """docs/decisions/ → docs/adr/: git mv each record, convert it, write the index, fix links in the repo."""
    src = repo / "docs" / "decisions"
    if not src.is_dir():
        raise SystemExit("no docs/decisions/: nothing to migrate")
    dest = adr_dir(repo)
    dest.mkdir(parents=True, exist_ok=True)
    owner = owner or owner_login(repo)
    if not owner:
        raise SystemExit("no owner: pass --login (epic/EPIC.md's owner is the default)")
    report: dict = {"moved": [], "notes": {}, "links_fixed": [], "left": []}
    name = repo_name(repo)
    for f in sorted(src.rglob("*")):
        if f.is_dir():
            continue
        relsrc = f.relative_to(repo)
        m = re.match(r"^(\d{3,4})[-_ ](.+)\.md$", f.name, re.I)
        if f.suffix == ".md" and m:
            fid = f"{int(m.group(1)):04d}"
            target = dest / f"{fid}-{slugify(m.group(2).replace('_', '-'), 12)}.md"
        elif f.name.lower() == "readme.md":
            target = dest / "README.md"
        elif f.name.lower() in ("template.md", "_template.md", "0000-template.md"):
            target = dest / "template.md"
        else:
            target = dest / f.relative_to(src)
        if target.exists():
            raise SystemExit(f"{target.relative_to(repo)} already exists: resolve the clash by hand")
        target.parent.mkdir(parents=True, exist_ok=True)
        if use_git:
            git(repo, "mv", str(relsrc), str(target.relative_to(repo)))
        else:
            f.rename(target)
        report["moved"].append([str(relsrc), str(target.relative_to(repo))])
        if ADR_NAME_RE.match(target.name):
            gd = file_dates(repo, str(relsrc))[0] if use_git else None
            text, notes = convert_adr(target.read_text(), target.name[:4], owner, name, gd)
            target.write_text(text)
            if notes:
                report["notes"][target.name] = notes
    if src.exists() and not any(src.rglob("*")):
        for d in sorted(src.rglob("*"), reverse=True):
            d.rmdir()
        src.rmdir()
    if (dest / "template.md").exists():
        tm = dest / "template.md"
        if not tm.read_text().startswith("---\n"):
            tm.write_text((ADR_TEMPLATES / "adr.md").read_text())
    idx = dest / "README.md"
    if idx.exists():  # an old index: keep its intro, drop its old table, add the standard one
        txt = re.sub(r"(?ms)^\|.*?(?=^[^|]|\Z)", "", idx.read_text(), count=1)
        idx.write_text(txt.rstrip("\n") + "\n")
    adr_index(repo)
    # links to the old folder, anywhere in the repo
    old_pat = re.compile(
        r"docs/decisions/|(?<=\()\.\./decisions/|(?<=\()decisions/(?=\d{4})|(?<=\()\.\./\.\./docs/decisions/"
    )
    tracked = (
        git(repo, "ls-files").splitlines()
        if use_git
        else [str(x.relative_to(repo)) for x in repo.rglob("*") if x.is_file()]
    )
    for rel in tracked:
        pth = repo / rel
        if pth.suffix not in TEXT_SUFFIXES or not pth.is_file():
            continue
        try:
            txt = pth.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        if not old_pat.search(txt):
            continue
        new = re.sub(r"docs/decisions/", "docs/adr/", txt)
        new = re.sub(r"(?<=\()\.\./decisions/", "../adr/", new)
        new = re.sub(r"(?<=\()decisions/(?=\d{4})", "adr/", new)
        # old file names that changed (NNN-, underscores): point at the new name
        for old, newp in report["moved"]:
            o, n = Path(old).name, Path(newp).name
            if o != n:
                new = new.replace(f"adr/{o}", f"adr/{n}")
        if new != txt:
            pth.write_text(new)
            report["links_fixed"].append(rel)
    return report


def decided_gaps(n: dict) -> list[str]:
    """A phase or the Epic that keeps decisions in a section of its own instead of linking ADRs."""
    out = []
    for name, body in n["secs"].items():
        if DECIDED_RE.match(name) and name.lower() != "decisions":
            if "docs/adr/" not in body and not re.search(r"\]\([^)]*adr/\d{4}", body):
                out.append(
                    f"## {name} holds decisions: record them as ADRs (`epic.py adr new --node {n['file']}`) "
                    "and link them from ## Decisions"
                )
        for sub in re.finditer(r"^###+\s+(.+?)\s*#*\s*$", body, re.M):
            if DECIDED_RE.match(sub.group(1)):
                rest = body[sub.end() :]
                nxt = re.search(r"^#{2,}\s", rest, re.M)
                part = rest[: nxt.start()] if nxt else rest
                if part.strip() and not re.search(r"\]\([^)]*adr/\d{4}", part):
                    out.append(
                        f"## {name} has a ### {sub.group(1)} subsection: record its decisions as ADRs and link "
                        "them from ## Decisions"
                    )
        for bold in re.finditer(r"^\s*[-*]?\s*\*\*([^*]+?)\*\*", body, re.M):
            label = bold.group(1).strip().rstrip(":").strip()
            if DECIDED_RE.match(label) and name.lower() != "decisions":
                rest = body[bold.end() :]
                nxt = re.search(r"^(?:#{2,}\s|\s*[-*]?\s*\*\*[^*]+\*\*)", rest, re.M)
                part = rest[: nxt.start()] if nxt else rest
                if not re.search(r"\]\([^)]*adr/\d{4}", part):
                    out.append(
                        f'## {name} has a bold "{label}" line: record its decisions as ADRs and link them '
                        "from ## Decisions"
                    )
        if name.lower() == "decisions" and body.strip():
            for line in body.strip().splitlines():
                if line.strip() and not re.search(r"\]\([^)]*adr/\d{4}[^)]*\)", line) and not line.startswith(" "):
                    out.append("## Decisions has a line that is not an ADR link: record it as an ADR")
                    break
    return out


# CLI ----------------------------------------------------------------------------------
def epic_file(repo: Path, name: str) -> Path:
    """A file argument: absolute, relative to the repo root, or relative to the current directory when that lands
    under <repo>/epic/ (a command run from inside epic/ or a phase folder)."""
    p = Path(name)
    if p.is_absolute():
        return p.resolve()
    from_repo = (repo / p).resolve()
    if from_repo.is_file():
        return from_repo
    from_cwd = (Path.cwd() / p).resolve()
    if from_cwd.is_file() and from_cwd.is_relative_to((repo / "epic").resolve()):
        return from_cwd
    return from_repo


def cmd_status(repo: Path, as_json: bool, only_open: bool = False) -> int:
    doc = load(repo)
    if only_open:
        for p in doc["phases"]:
            p["tasks"] = [t for t in p["tasks"] if is_open(t)]
        doc["phases"] = [p for p in doc["phases"] if p["tasks"] or p["status_files"] in OPEN]
    if as_json:
        print(
            json.dumps(
                {
                    "epic": doc["epic"]
                    and {k: doc["epic"]["meta"].get(k) for k in ("title", "summary", "status", "status_note")},
                    "phases": [
                        {
                            "dir": p["dir"],
                            "num": p["num"],
                            "ordinal": p.get("ordinal"),
                            "title": p["meta"].get("title"),
                            "status": p["meta"].get("status"),
                            "status_files": p["status_files"],
                            "prs": p["meta"].get("prs"),
                            "left": p["meta"].get("left"),
                            "summary": p["meta"].get("summary"),
                            "tasks": [
                                {
                                    "number": t["number"],
                                    "file": t["file"],
                                    "title": t["meta"].get("title"),
                                    "status": t["meta"].get("status"),
                                    "ready": t["meta"].get("ready", False),
                                    "component": t["meta"].get("component"),
                                    "summary": t["meta"].get("summary"),
                                    "checks": list(checklist(sec(t["secs"], "Done when"))[:2]),
                                }
                                for t in p["tasks"]
                            ],
                        }
                        for p in doc["phases"]
                    ],
                    "errors": doc["errors"],
                },
                indent=2,
                default=str,
            )
        )
        return 0
    if doc["epic"]:
        e = doc["epic"]["meta"]
        print(f"EPIC  {e.get('title')}  [{e.get('status')}]  {e.get('summary', '')}")
    for p in doc["phases"]:
        label = "backlog" if p["backlog"] else f"{p['ordinal']} ({p['num']})"
        print(
            f"  PHASE {label:>8}  {STATUS_WORDS.get(p['status_files'], p['status_files']):<11} {p['meta'].get('title', p['dir'])}  ({p['dir']})"
        )
        for t in p["tasks"]:
            done, total, _ = checklist(sec(t["secs"], "Done when"))
            ready = " ready" if t["meta"].get("ready") else ""
            print(
                f"      TASK {t['number']}  {str(t['meta'].get('status')):<11}{ready} {t['meta'].get('title')}  [{done}/{total}]"
            )
    for e in doc["errors"]:
        print(f"  ! {e}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="epic.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--repo", default=".", help="the repo's root (default: the current directory)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status")
    s.add_argument("--json", action="store_true")
    s.add_argument("--open", action="store_true", help="only phases and tasks that are todo, in-progress or blocked")
    sub.add_parser("check")
    s = sub.add_parser("render")
    s.add_argument("--check", action="store_true")
    s = sub.add_parser("next")
    s.add_argument("--no-remote", action="store_true")
    s = sub.add_parser("new-phase")
    for k in ("--num", "--title", "--summary"):
        s.add_argument(k, required=True)
    for k in ("--slug", "--reporter", "--assignee", "--priority"):
        s.add_argument(k)
    s = sub.add_parser("new-task")
    for k in ("--phase", "--title", "--component"):
        s.add_argument(k, required=True)
    for k in ("--summary", "--slug", "--reporter", "--assignee", "--priority", "--number"):
        s.add_argument(k)
    s.add_argument("--no-remote", action="store_true")
    s.add_argument("--plain-title", action="store_true", help="don't put the area label in front of the title")
    s = sub.add_parser("set")
    s.add_argument("file")
    s.add_argument("pairs", nargs="+")
    s = sub.add_parser("comment")
    s.add_argument("file")
    s.add_argument("--login", required=True)
    s.add_argument("--source", required=True)
    s.add_argument("--ref")
    s.add_argument("--body")
    s.add_argument("--body-file")
    s = sub.add_parser("inventory")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("migrate-feature")
    s.add_argument("src")
    s.add_argument("--to", required=True)
    s.add_argument("--reporter")
    s.add_argument("--no-git", action="store_true")
    s.add_argument("--keep-title", action="store_true", help="don't put the area label in front of the title")
    s.add_argument("--keep-ready", action="store_true", help="carry status: ready over as ready: true")
    s.add_argument("--move-only", action="store_true", help="only git mv; convert later in place (keeps renames)")
    s = sub.add_parser("gaps")
    s.add_argument("--open", action="store_true", help="only items that are todo, in-progress or blocked")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("evidence")
    s.add_argument("files", nargs="*")
    s.add_argument("--open", action="store_true", help="only tasks that are todo, in-progress or blocked")
    s.add_argument("--fix-created", action="store_true", help="set created to the first merge when it is later")
    s.add_argument("--json", action="store_true")
    s.add_argument("--no-remote", action="store_true")
    s = sub.add_parser("history")
    s.add_argument("file")
    s.add_argument("--now", help="the verdict line, after you checked the code: 'done: the board reads epic/'")
    s.add_argument("--write", action="store_true", help="append it as a migration comment (needs --login)")
    s.add_argument("--login")
    s.add_argument("--no-remote", action="store_true")
    s = sub.add_parser("prs")
    s.add_argument("--since")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("adr")
    s.add_argument("action", choices=("list", "check", "index", "new", "migrate", "fix"))
    s.add_argument("--title")
    s.add_argument("--status", default="proposed")
    s.add_argument("--decider", action="append", help="a GitHub login (repeat); default EPIC.md's owner")
    s.add_argument("--related", help="comma-separated repo names; default this repo")
    s.add_argument("--slug")
    s.add_argument("--date", help="YYYY-MM-DD; default today")
    s.add_argument("--node", help="the epic/ file (PHASE.md, EPIC.md or a task) whose ## Decisions links it")
    s.add_argument("--login", help="adr migrate: the decider for records that name none")
    s.add_argument("--no-git", action="store_true")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("areas")
    s.add_argument("--match")
    s.add_argument("--type")
    a = ap.parse_args(argv)
    repo = Path(a.repo).resolve()

    if a.cmd == "status":
        return cmd_status(repo, a.json, a.open)
    if a.cmd == "check":
        errors, warnings = check(repo)
        for e in errors:
            print(f"error: {e}")
        for w in warnings:
            print(f"warning: {w}")
        print(f"epic check: {len(errors)} error(s), {len(warnings)} warning(s)")
        return 1 if errors else 0
    if a.cmd == "render":
        return render(repo, a.check)
    if a.cmd == "next":
        print(next_number(repo, not a.no_remote))
        return 0
    if a.cmd == "new-phase":
        if a.priority and a.priority not in PRIORITIES:
            raise SystemExit(f"priority must be one of {', '.join(PRIORITIES)}")
        print(new_phase(repo, a).relative_to(repo))
        return 0
    if a.cmd == "new-task":
        if a.priority and a.priority not in PRIORITIES:
            raise SystemExit(f"priority must be one of {', '.join(PRIORITIES)}")
        print(new_task(repo, a).relative_to(repo))
        return 0
    if a.cmd == "set":
        path = epic_file(repo, a.file)
        values = {}
        for pair in a.pairs:
            key, eq, raw = pair.partition("=")
            if not eq or not re.match(r"^[A-Za-z_][A-Za-z0-9_-]*$", key.strip()):
                raise SystemExit(
                    f"set: {pair!r} is not key=value (write status=todo; key= with nothing after it removes the key); "
                    "nothing changed"
                )
            values[key.strip()] = parse_value(raw)
        text = path.read_text()
        created = str(values.get("created") or split(text)[0].get("created") or "")
        values.setdefault("updated", max(today(), created) if DATE_RE.match(created) else today())
        path.write_text(fm_set(text, values))
        print(f"{path.relative_to(repo)}: set {', '.join(values)}")
        return 0
    if a.cmd == "comment":
        path = epic_file(repo, a.file)
        body = a.body if a.body is not None else (Path(a.body_file).read_text() if a.body_file else sys.stdin.read())
        print(comment(path, a.login, a.source, a.ref, body))
        return 0
    if a.cmd == "inventory":
        inv = inventory(repo)
        if a.json:
            print(json.dumps(inv, indent=2, default=str))
        else:
            print(f"docs/project.yaml: {inv['project_yaml']}")
            print("plans:", ", ".join(inv["plans"]) or "none")
            for f in inv["features"]:
                print(f"  {f['file']}: status={f['status']} phase={f['phase']} component={f['component']} {f['title']}")
            print("worklog:", ", ".join(inv["worklog"]) or "none")
        return 0
    if a.cmd == "migrate-feature":
        src = Path(a.src) if Path(a.src).is_absolute() else repo / a.src
        to = Path(a.to) if Path(a.to).is_absolute() else repo / a.to
        if not PHASE_DIR_RE.match(to.name) or to.parent.resolve() != (repo / "epic").resolve():
            raise SystemExit("--to is a phase folder, epic/NN-slug or epic/backlog")
        print(
            migrate_feature(
                repo, src, to, a.reporter, not a.no_git, a.keep_title, a.keep_ready, a.move_only
            ).relative_to(repo)
        )
        return 0
    if a.cmd == "areas":
        return cmd_areas(repo, a.match, a.type)
    if a.cmd == "adr":
        if a.action == "list":
            for f in adr_files(repo):
                x = adr_meta(f)
                print(f"{x['id']}  {x['status']:<16} {x['date']}  {x['title']}")
            return 0
        if a.action == "check":
            errs = adr_errors(repo)
            for e in errs:
                print(f"error: {e}")
            print(f"adr check: {len(adr_files(repo))} ADR(s), {len(errs)} error(s)")
            return 1 if errs else 0
        if a.action == "index":
            print(adr_index(repo).relative_to(repo))
            return 0
        if a.action == "new":
            if not a.title:
                raise SystemExit("adr new needs --title")
            deciders = a.decider or [reporter_for(repo, None)]
            related = [x.strip() for x in (a.related or "").split(",") if x.strip()]
            print(adr_new(repo, a.title, a.status, deciders, related, a.slug, a.node, a.date).relative_to(repo))
            return 0
        if a.action == "fix":
            rep = adr_fix(repo, a.login)
            print(f"fixed {len(rep['fixed'])} ADR(s)")
            for f, notes in rep["notes"].items():
                print(f"  {f}: {'; '.join(notes)}")
            return 0
        rep = adr_migrate(repo, a.login, not a.no_git)
        if a.json:
            print(json.dumps(rep, indent=2))
        else:
            print(f"moved {len(rep['moved'])} file(s) to docs/adr/; links fixed in {len(rep['links_fixed'])} file(s)")
            for f, notes in rep["notes"].items():
                print(f"  {f}: {'; '.join(notes)}")
        return 0
    if a.cmd == "gaps":
        doc = load(repo)
        comps = components(repo)
        nodes = ([doc["epic"]] if doc["epic"] else []) + doc["phases"] + doc["tasks"]
        rows = []
        for n in nodes:
            if n.get("error"):
                continue
            if a.open and n["kind"] != "epic":
                st = n.get("status_files") if n["kind"] == "phase" else n["meta"].get("status")
                if str(st or "todo") not in OPEN:
                    continue
            g = format_gaps(repo, n, comps)
            if g:
                rows.append({"file": n["file"], "title": n["meta"].get("title"), "gaps": g})
        if a.json:
            print(json.dumps(rows, indent=2, default=str))
            return 0
        for r in rows:
            print(f"{r['file']}  {r['title']}")
            for g in r["gaps"]:
                print(f"    - {g}")
        print(f"gaps: {len(rows)} item(s) to bring into the format")
        return 0
    if a.cmd == "evidence":
        evs = evidence(repo, a.files, not a.no_remote, a.open)
        for ev in evs:
            if ev["created_fix"] and a.fix_created:
                f = repo / ev["file"]
                f.write_text(fm_set(f.read_text(), {"created": ev["created_fix"]}))
                ev["created"] = ev["created_fix"]
        if a.json:
            print(json.dumps(evs, indent=2, default=str))
            return 0
        for ev in evs:
            mark = "!" if ev["differs"] else " "
            done, total = ev["checks"]
            print(
                f"{mark} {ev['number']} {ev['status']:<11} -> {ev['suggested_status']:<11} [{done}/{total}] {ev['title']}"
            )
            print(f"      {ev['why']}")
            if ev["created_fix"] and not a.fix_created:
                print(f"      created {ev['created']} is after its first merge {ev['created_fix']} (--fix-created)")
        n = sum(ev["differs"] for ev in evs)
        print(f"evidence: {len(evs)} task(s), {n} whose status the repo contradicts (marked !)")
        return 0
    if a.cmd == "history":
        target = epic_file(repo, a.file)
        if not target.is_relative_to(repo):
            raise SystemExit(f"{a.file} is not under {repo}")
        rel = str(target.relative_to(repo))
        evs = evidence(repo, [rel], not a.no_remote)
        if not evs:
            raise SystemExit(f"{rel} is not a task file under epic/")
        body = history_body(evs[0], a.now, repo_name(repo))
        if a.write:
            if not a.login:
                raise SystemExit("--write needs --login")
            print(comment(repo / rel, a.login, "migration", "history", body))
        print(body)
        return 0
    if a.cmd == "prs":
        prs = merged_prs(repo, a.since)
        if a.json:
            print(json.dumps(prs, indent=2))
        else:
            for pr in prs:
                print(
                    f"#{pr['number']} {pr['mergedAt'][:10]} {pr['headRefName']}  tasks={','.join(pr['tasks']) or '-'}  {pr['title']}"
                )
        return 0
    return 2


def cli() -> int:
    """main() with every refusal on stderr as `error: …` and exit 1, so a refused write is never silent."""
    try:
        return main()
    except SystemExit as exc:
        if isinstance(exc.code, str):
            print(f"error: {exc.code}", file=sys.stderr)
            return 1
        raise


if __name__ == "__main__":
    sys.exit(cli())
