#!/usr/bin/env python3
"""The project-manager skill's helper: read and write a repo's `epic/` folder (format `portfolio-epic/v1`).

One Epic (`epic/EPIC.md`), one Phase per folder (`epic/NN-slug/PHASE.md`, plus `epic/backlog/`), one Task per file
(`epic/NN-slug/NNN-slug.md`). The path is the id. The full format is reference/epic-format.md next to this script's
folder; portfolio-map's `portfolio-map epic check` is the authoritative check when its clone is on the machine.

Commands (all take --repo DIR, default the current directory):

  status [--json]                      phases and tasks with their statuses
  check                                the structural rules; exit 1 on errors
  render [--check]                     rewrite (or only compare) EPIC.md's generated Progress table
  next [--no-remote]                   the next free task number (epic/, docs/features/, open PRs' branches)
  new-phase --num NN --slug S --title T --summary S [--reporter L]
  new-task --phase NN|backlog --title T --component C [--summary S] [--slug S] [--reporter L]
           [--priority P] [--number NNN]
  set FILE key=value ...               set front matter keys (and updated: today), keeping the rest of the file
  comment FILE --login L --source S [--ref R] (--body TEXT | --body-file F | stdin)
  inventory [--json]                   the old portfolio/v1 files a setup has to move
  migrate-feature SRC --to epic/NN-slug [--reporter L] [--no-git]
                                       git mv a docs/features file into a phase folder and convert its front matter
  prs [--since YYYY-MM-DD] [--json]    merged PRs (gh), each with the task numbers it names
  areas [--match TEXT] [--type T]      the standard areas (templates/areas.yaml): which the repo has, or the
                                       sub-areas and components a request's words point to

Needs Python 3.10+ and PyYAML. `gh` only for `next` (open PRs) and `prs`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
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
PROGRESS_HEADER = "| Phase | Status | PRs | What is left |\n|---|---|---|---|"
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
    return dt.date.today().isoformat()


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
    if doc["epic"] and not doc["epic"].get("error"):
        cur = between(doc["epic"]["text"])
        if cur is None:
            errors.append(f"epic/EPIC.md: ## Progress has no {PROGRESS_BEGIN} … {PROGRESS_END} table (run render)")
        elif "\n".join(x.rstrip() for x in cur.strip().splitlines()) != progress(doc["phases"]):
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


def progress(phases: list[dict]) -> str:
    rows = [PROGRESS_BEGIN, PROGRESS_HEADER]
    for p in phases:
        if p["backlog"]:
            continue
        title = cell(p["meta"].get("title") or p["dir"])
        prs = ", ".join(cell(x) for x in p["meta"].get("prs") or []) or "—"
        left = cell(p["meta"].get("left") or "") or "—"
        rows.append(
            f"| [{p['num']}. {title}]({p['dir']}/PHASE.md) | {STATUS_WORDS.get(p['status_files'], 'To do')} | {prs} | {left} |"
        )
    rows.append(PROGRESS_END)
    return "\n".join(rows)


def between(text: str) -> str | None:
    b, e = text.find(PROGRESS_BEGIN), text.find(PROGRESS_END)
    return None if b < 0 or e < b else text[b : e + len(PROGRESS_END)]


def render(repo: Path, only_check: bool) -> int:
    path = repo / "epic" / "EPIC.md"
    text = path.read_text()
    table = progress(load(repo)["phases"])
    cur = between(text)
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


def dump(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return "[" + ", ".join(dump(v) for v in value) + "]"
    if isinstance(value, int):
        return str(value)
    s = str(value)
    if (
        s == ""
        or re.search(r"[:#\[\]{}&*!|>'\"%@`,]|^[-?\s]|\s$", s)
        or s.lower() in ("true", "false", "null", "yes", "no")
    ):
        return json.dumps(s, ensure_ascii=False)
    return s


def parse_value(raw: str):
    if raw == "":
        return None
    try:
        v = yaml.safe_load(raw)
    except yaml.YAMLError:
        return raw
    return v.isoformat() if isinstance(v, dt.date) else v


def slugify(title: str, words: int = 5) -> str:
    parts = re.sub(r"[^a-z0-9]+", " ", re.sub(r"['’]", "", title.lower())).split()
    return "-".join(parts[:words]) or "task"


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
            (d / "PHASE.md").write_text(BACKLOG_PHASE.format(reporter=reporter_for(repo, None), today=today()))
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
        "priority": a.priority,
        "assignee": a.assignee,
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
        "title": a.title,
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


def comment(path: Path, login: str, source: str, ref: str | None, body: str) -> str:
    if source not in COMMENT_SOURCES:
        raise SystemExit(f"source must be one of {', '.join(COMMENT_SOURCES)}")
    if not LOGIN_RE.match(login):
        raise SystemExit("login is not a GitHub login")
    body = body.strip()
    if not body or len(body) > 8000:
        raise SystemExit("a comment body is 1 to 8000 characters")
    if re.search(r"</?[A-Za-z][A-Za-z0-9-]*(?:\s[^>]*)?/?>|<!--", body):
        raise SystemExit("no HTML in a comment")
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
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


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
        for f in sorted(fdir.glob("*.md")):
            if f.name.lower() == "readme.md":
                continue
            meta, _, err = split(f.read_text())
            out["features"].append(
                {
                    "file": str(f.relative_to(repo)),
                    "title": meta.get("title"),
                    "status": meta.get("status"),
                    "phase": meta.get("phase"),
                    "plan": meta.get("plan"),
                    "component": meta.get("component"),
                    "error": err,
                }
            )
    wdir = repo / "docs" / "worklog"
    if wdir.is_dir():
        out["worklog"] = [str(p.relative_to(repo)) for p in sorted(wdir.rglob("*.md"))]
    return out


def file_dates(repo: Path, rel: str) -> tuple[str | None, str | None, str | None]:
    """(created, updated, first author login guess) from git history."""
    try:
        log = git(repo, "log", "--follow", "--format=%as", "--", rel).splitlines()
    except subprocess.CalledProcessError:
        return None, None, None
    return (log[-1] if log else None), (log[0] if log else None), None


def migrate_feature(repo: Path, src: Path, to: Path, reporter: str | None, use_git: bool) -> Path:
    rel = str(src.resolve().relative_to(repo.resolve()))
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
    if status == "ready":
        values["ready"] = True
    pr = meta.get("priority")
    if isinstance(pr, int) and not isinstance(pr, bool):
        values["priority"] = V1_PRIORITY.get(pr, "lowest")
    for key in ("phase", "plan", "subtasks", "id"):
        values[key] = None
    values["reporter"] = meta.get("reporter") or reporter_for(repo, reporter)
    values["created"] = str(meta.get("created") or created or today())
    values["updated"] = today()
    new = fm_set(text, values)
    subtasks = meta.get("subtasks") or []
    if subtasks:
        new = add_checks(new, [str(s) for s in subtasks])
    new = checkboxes_in_done_when(new)
    new = fold_work_log(new, values["reporter"])
    dest = to / src.name
    if to.name == BACKLOG:
        find_phase_dir(repo, BACKLOG)
    elif not (to / "PHASE.md").is_file():
        raise SystemExit(f"{to.relative_to(repo)}/PHASE.md does not exist: write the phase first (new-phase)")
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


def checkboxes_in_done_when(text: str) -> str:
    """Plain bullets under ## Done when become `- [ ]` (or `- [x]` when the task is done)."""
    meta = split(text)[0]
    mark = "x" if meta.get("status") == "done" else " "
    out, inside, fence = [], False, False
    for line in text.split("\n"):
        if line.startswith("## "):
            inside = line.strip().lower() == "## done when"
        if line.lstrip().startswith("```"):
            fence = not fence
        bm = re.match(r"^([-*+]|\d+[.)])\s+(?!\[[ xX]\])(.*)$", line)
        if inside and not fence and bm:
            line = f"- [{mark}] {bm.group(2)}"
        elif (
            inside
            and not fence
            and not line.startswith(("#", " ", "\t", "-", "*", "+"))
            and line.strip()
            and not re.match(r"^\d+[.)]", line)
        ):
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
def merged_prs(repo: Path, since: str | None) -> list[dict]:
    q = [
        "gh",
        "pr",
        "list",
        "--state",
        "merged",
        "--limit",
        "200",
        "--json",
        "number,title,headRefName,mergedAt,url,files",
    ]
    if since:
        q += ["--search", f"merged:>={since}"]
    out = subprocess.run(q, cwd=repo, capture_output=True, text=True, timeout=120, check=True).stdout
    prs = json.loads(out or "[]")
    for pr in prs:
        found = set(re.findall(r"(?:^|[^\d])(\d{3})(?=[-_ :)]|$)", pr.get("headRefName") or ""))
        found |= set(re.findall(r"\b(?:task|feature)\s+(\d{3,})\b", pr.get("title") or "", re.I))
        for f in pr.get("files") or []:
            fm = TASK_FILE_RE.match(Path(f.get("path", "")).name)
            if fm and f["path"].startswith(("epic/", "docs/features/")):
                found.add(fm.group("number"))
        pr["tasks"] = sorted(found)
        pr["files"] = [f.get("path") for f in pr.get("files") or []][:50]
    return prs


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
            score = sum(len(sig.split()) * 2 for sig in sub.get("signals", []) if re.search(rf"\b{re.escape(sig)}", words))
            if score:
                scored.append((score, sub["id"], sub["name"], sub["id"] in have))
    for cid, c in have.items():
        name = str(c.get("name", "")).lower()
        path = str(c.get("path", "")).lower()
        score = 3 * bool(path and path in words) + sum(
            1 for w in re.findall(r"[a-z]{4,}", name) if re.search(rf"\b{w}", words))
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
    print(f"repo type: {rtype or 'unknown'}; standard areas: {', '.join(t.get('areas', [])) or 'all'}"
          + (f"; optional: {', '.join(t['optional'])}" if t.get("optional") else ""))
    for area in cat["areas"]:
        if wanted and area["id"] not in wanted:
            continue
        mark = "x" if area["id"] in have else " "
        print(f"[{mark}] {area['id']:<16} {area['name']}")
        for sub in area["sub"]:
            mark = "x" if sub["id"] in have else " "
            print(f"    [{mark}] {sub['id']:<22} {sub['name'].split(' - ', 1)[-1]}: {sub['hint']}")
    others = [c for c in have.values() if c["id"] not in {a["id"] for a in cat["areas"]}
              and c["id"] not in {s["id"] for a in cat["areas"] for s in a["sub"]}]
    if others:
        print("repo components outside the catalogue (give each an area as parent):")
        for c in others:
            print(f"    {c['id']:<22} parent={c.get('parent', '-')}")
    return 0


# CLI ----------------------------------------------------------------------------------
def cmd_status(repo: Path, as_json: bool) -> int:
    doc = load(repo)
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
        label = "backlog" if p["backlog"] else p["num"]
        print(
            f"  PHASE {label:>7}  {STATUS_WORDS.get(p['status_files'], p['status_files']):<11} {p['meta'].get('title', p['dir'])}  ({p['dir']})"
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
    s = sub.add_parser("prs")
    s.add_argument("--since")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("areas")
    s.add_argument("--match")
    s.add_argument("--type")
    a = ap.parse_args(argv)
    repo = Path(a.repo).resolve()

    if a.cmd == "status":
        return cmd_status(repo, a.json)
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
        path = (repo / a.file) if not Path(a.file).is_absolute() else Path(a.file)
        values = {}
        for pair in a.pairs:
            key, _, raw = pair.partition("=")
            values[key.strip()] = parse_value(raw)
        values.setdefault("updated", today())
        path.write_text(fm_set(path.read_text(), values))
        print(f"{path.relative_to(repo)}: set {', '.join(values)}")
        return 0
    if a.cmd == "comment":
        path = (repo / a.file) if not Path(a.file).is_absolute() else Path(a.file)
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
        print(migrate_feature(repo, src, to, a.reporter, not a.no_git).relative_to(repo))
        return 0
    if a.cmd == "areas":
        return cmd_areas(repo, a.match, a.type)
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


if __name__ == "__main__":
    sys.exit(main())
