#!/usr/bin/env python3
"""The software factory's spine: the only writer of .factory/jobs/<job>/job.json.

Every stage change goes through this script, which checks the files that justify it and refuses
anything else. The deterministic work (worktrees, the gate, pushing, the pull request, labels of
state) happens here too, so the orchestrator never improvises it. Run it from anywhere inside the
repo's main checkout.

Usage:
  factory.py init-check                 is this repo set up? prints what is missing
  factory.py queue                      what /factory run should do: new features and unfinished jobs
  factory.py create <feature>           new job for a `ready` feature (number, slug or path); prints the job id
  factory.py advance <job> <stage>      move a job to <stage>, or refuse
  factory.py gate <job>                 run the base branch's .factory/checks.sh in the worktree; → qa (or review);
                                        a branch that conflicts with its base → resolve (base merged in, unfinished)
  factory.py resolve-done <job>         after the resolver: check the merge commit, markers and checks, push; → gate,
                                        back to where an update started, or needs-human (the merge is undone)
  factory.py update <job>               a recommended/needs-human job's PR: merge the base into its branch (resolver
                                        on a conflict), check, push, re-publish; the PR stays where it was
  factory.py qa-done <job>              after the QA agent: round-N/qa.md → review, build or needs-human
  factory.py review-done <job>          after a review round: → approve, build or needs-human
  factory.py finish <job>               after the approver: PR ready + comment, → recommended or needs-human
  factory.py feedback <job>             recommended/needs-human → build, with stdin as feedback-<k>.md
  factory.py answer <job>               needs-info → intake, with stdin as answer-<k>.md
  factory.py reject <job>               any open job → rejected, with stdin as rejection.md
  factory.py sync                       mark jobs whose PR was merged or closed; remove their worktrees
  factory.py status [<job>]             table of jobs, or one job's json
  factory.py prompt <job> <role>        the opening line every agent prompt starts with
  factory.py check <feature>            is a feature ready to run unattended? fixed rules, then the folder and
                                        prompt line for intake's preflight (a file path, or a feature on the base)
  factory.py publish <job>              publish the job's status on its PR again (done on every move anyway)
  factory.py started <job> <step>       record that an agent step started (its timeout runs from here)
  factory.py retry <job> <step>         an agent step failed (stdin: the error): retry after a backoff, or needs-human
  factory.py wait <job>                 sleep until the job's retry is due (at most 9 minutes per call)
  factory.py watch <job>                sleep until the running step ends or passes its timeout (prints done / timeout)
  factory.py timeout <job> <step>       the step ran past its timeout and was stopped: retry once, or needs-human
  factory.py recover <job>              a needs-human job stopped by recovery → back to the stage that failed
  factory.py merge ...                  refused, always: the factory never merges; the user merges the PR

<job> is a job id (004-dark-mode) or its number (4). <step> is the agent step of the job's stage: intake,
spec-writer, builder, qa, resolver, reviewer:<lens> or approver.

A conflict with the base is resolved by merging the base into the job's branch (`git merge`, never a rebase), so
the branch only ever moves forward and every push is a normal push: no force-push, no rewritten commits under
the PR's reviews and statuses.

FACTORY_NON_INTERACTIVE=1 (CI): nobody answers during the run. Every prompt line says `Mode: non-interactive`,
and the agents decide with stated assumptions instead of stopping to ask.

Once a job has a PR, every move publishes its status there (config `publish_status`, default true): a commit
status `factory` on the PR head and one PR comment, edited in place, with a `factory-status/v1` JSON block.
Publishing is best effort: a failure prints a warning and never fails the job. FACTORY_PUBLISH_DRY_RUN=1
prints what would be sent instead of sending it.

The factory never merges. `factory.py merge` and every gh call this script would make that merges a pull request
or a branch (`gh pr merge`, a REST `.../merge` or `merges` call, the GraphQL merge and auto-merge mutations) are
refused before they run, whatever token gh has: the session's token may be the owner's own, which can merge.
"""

import fcntl
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
REVIEWERS = ("code", "security", "ui", "infra", "docs")

TRANSITIONS = {
    "intake": {"spec", "needs-info", "needs-human", "rejected"},
    "needs-info": {"intake", "rejected"},
    "spec": {"build", "needs-human", "rejected"},
    "build": {"gate", "needs-human", "rejected"},
    "gate": {"qa", "review", "build", "resolve", "needs-human", "rejected"},
    # resolve also goes back to the waiting stage an update started from (data["resolving"]["return_to"]).
    "resolve": {"gate", "needs-human", "rejected"},
    "qa": {"review", "build", "needs-human", "rejected"},
    "review": {"approve", "build", "needs-human", "rejected"},
    "approve": {"recommended", "needs-human", "rejected"},
    "recommended": {"build", "resolve", "needs-human", "rejected"},
    "needs-human": {"build", "resolve", "rejected"},
}
TERMINAL = {"merged", "closed", "rejected"}
NON_INTERACTIVE = os.environ.get("FACTORY_NON_INTERACTIVE") == "1"
# Sections a feature needs before it runs unattended: reviewers and the approver judge against Done when.
REQUIRED_SECTIONS = ("What", "Why", "Done when")
WAITING = {"needs-info", "recommended", "needs-human"}
# The agent step each stage runs; recovery (retry, timeout) applies to these. A review has one step per lens.
STEPS = {"intake": "intake", "spec": "spec-writer", "build": "builder", "qa": "qa", "resolve": "resolver",
         "review": "reviewer", "approve": "approver"}
# Steps with a timeout, and the recovery key that holds it in minutes.
TIMEOUTS = {"builder": "build_timeout_minutes", "qa": "qa_timeout_minutes", "resolver": "resolve_timeout_minutes"}
# Resolver runs the gate may start in one round before a conflict goes to the builder as a plain gate failure
# (a base that keeps moving under the branch).
RESOLVES_PER_ROUND = 2
WAIT_CHUNK = 540  # seconds one `wait` or `watch` call sleeps at most, under a 10-minute tool limit

# Status published on the PR (contract factory-status/v1, read by portfolio-map).
STATUS_MARKER = "<!-- portfolio-factory-status -->"
STATUS_SCHEMA = "factory-status/v1"
STATUS_CONTEXT = "factory"
# Internal stage -> published stage; the others are published as they are.
PUBLIC_STAGE = {"approve": "approver", "recommended": "done", "merged": "done", "closed": "rejected"}
CURRENT = None  # the last job read, so a crash can be published on its PR


class Refused(Exception):
    pass


# Merge calls the factory refuses (never_merge): REST merge endpoints and GraphQL merge mutations.
MERGE_API = re.compile(r"(pulls/\d+/merge\b|/merges(\b|$)|mergePullRequest|enablePullRequestAutoMerge|mergeBranch)",
                       re.I)
NEVER_MERGE = "the software factory never merges: the user reads the pull request and merges it"


def merge_call(args):
    """True when a gh command line (without the leading `gh`) would merge a pull request or a branch."""
    args = [str(a) for a in args]
    if any(a == "pr" and b == "merge" for a, b in zip(args, args[1:])):
        return True
    return "api" in args and any(MERGE_API.search(a) for a in args)


def never_merge(args):
    """Refuse a gh call that merges, before it runs."""
    args = [str(a) for a in args]
    if args and os.path.basename(args[0]) == "gh" and merge_call(args[1:]):
        raise Refused(f"{NEVER_MERGE} (refused: {' '.join(args)[:200]})")


# ---------------------------------------------------------------- helpers

def sh(*args, cwd=None, check=True, input=None):
    never_merge(args)
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                       **({"input": input} if input is not None else {"stdin": subprocess.DEVNULL}))
    if check and r.returncode != 0:
        raise Refused(f"`{' '.join(args)}` failed: {(r.stderr or r.stdout).strip()}")
    return r.stdout.strip()


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def repo_root():
    top = sh("git", "rev-parse", "--show-toplevel", check=False)
    if not top:
        raise Refused("not inside a git repository")
    common = Path(sh("git", "rev-parse", "--path-format=absolute", "--git-common-dir"))
    # From inside a worktree, the main checkout is the parent of the common .git dir.
    return common.parent if common.name == ".git" else Path(top)


REPO = repo_root() if __name__ == "__main__" else None


def jobs_dir():
    return REPO / ".factory" / "jobs"


def load_config():
    cfg = json.loads((PLUGIN / "templates" / "config.json").read_text())
    local = REPO / ".factory" / "config.json"
    if local.exists():
        for k, v in json.loads(local.read_text()).items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k] = {**cfg[k], **v}
            else:
                cfg[k] = v
    return cfg


def worktree_root():
    base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    tag = hashlib.sha1(str(REPO).encode()).hexdigest()[:6]
    return base / "software-factory" / "worktrees" / f"{REPO.name}-{tag}"


def frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    out = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "#")):
            k, v = line.split(":", 1)
            out[k.strip()] = v.split(" #")[0].strip().strip("\"'")
    return out


def first_line(path):
    return path.read_text().splitlines()[0].strip() if path.exists() and path.read_text() else ""


def header(path):
    """KEY: value lines at the top of an agent file, up to the first blank line."""
    out = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            break
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip().upper()] = v.strip()
    return out


def resolve(job):
    d = jobs_dir()
    if job.isdigit():
        hits = sorted(d.glob(f"{int(job):03d}-*")) if d.exists() else []
        if not hits:
            raise Refused(f"no job numbered {job}")
        return hits[0].name
    if not (d / job).is_dir():
        raise Refused(f"no job {job}")
    return job


def read_job(job):
    global CURRENT
    CURRENT = json.loads((jobs_dir() / job / "job.json").read_text())
    return CURRENT


def write_job(data):
    path = jobs_dir() / data["id"] / "job.json"
    data["updated"] = now()
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        json.dump(data, f, indent=2)
        f.write("\n")
    tmp.replace(path)


def move(data, stage, note=""):
    cur = data["stage"]
    allowed = set(TRANSITIONS.get(cur, set()))
    if cur == "needs-human" and data.get("stalled"):
        allowed.add(data["stalled"]["stage"])  # only through `recover`, which checks it
    if cur == "resolve" and (data.get("resolving") or {}).get("return_to"):
        allowed.add(data["resolving"]["return_to"])  # an update goes back to where it started
    if stage not in allowed:
        raise Refused(f"{data['id']}: {cur} → {stage} is not allowed")
    data["stage"] = stage
    # Recovery bookkeeping counts within one visit of a stage.
    data["attempts"], data["running"], data["retry_at"] = {}, None, None
    if stage != "needs-human":
        data["stalled"] = None
    if stage not in ("resolve", "needs-human"):
        data["resolving"] = None
    data.setdefault("history", []).append({"at": now(), "stage": stage, **({"note": note} if note else {})})
    write_job(data)
    publish_status(data)


def changed_files(data):
    wt, base = data["worktree"], data["base"]
    out = sh("git", "diff", "--name-only", f"origin/{base}...HEAD", cwd=wt)
    return [p for p in out.splitlines() if p]


def matches(paths, globs):
    # fnmatch's `*` also matches `/`, so `dir/**` covers everything under dir.
    return sorted({p for p in paths for g in globs if fnmatch.fnmatch(p, g)})


def gh_repo():
    return sh("gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner", cwd=REPO)


# ---------------------------------------------------------------- status on the PR

def numbered(text, heading):
    """The numbered list items under `## <heading>` in Markdown text."""
    m = re.search(rf"^##\s+{re.escape(heading)}\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    return re.findall(r"^\s*\d+[.)]\s+(.*)$", m.group(1), re.M) if m else []


def subtasks(spec_text, build_text, qa_text=None):
    """Acceptance criteria in spec.md, and those marked [x]: by the newest qa.md when there is one (QA ran them),
    otherwise by build.md (the builder's own check). None when the spec has none."""
    total = len(numbered(spec_text or "", "Acceptance criteria"))
    if not total:
        return None
    source = qa_text if qa_text else build_text
    done = sum(1 for item in numbered(source or "", "Acceptance criteria")
               if re.match(r"\[[xX]\]", item.strip()))
    return {"done": min(done, total), "total": total}


def latest_qa(d):
    """The newest round-N/qa.md in a job folder, or None."""
    found = [(int(m.group(1)), p) for p in d.glob("round-*/qa.md")
             if (m := re.fullmatch(r"round-(\d+)", p.parent.name))]
    return max(found)[1] if found else None


def trace_url(env):
    keys = ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID")
    if all(env.get(k) for k in keys):
        return f"{env['GITHUB_SERVER_URL'].rstrip('/')}/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}"
    return None


def status_payload(data, max_rounds, subs, updated, trace):
    """The factory-status/v1 JSON for a job."""
    stage = data["stage"]
    # While building, the round shown is the one being built; the gate counts it when it runs.
    rnd = data.get("round", 0) + (1 if stage == "build" else 0)
    outcome = {"recommended": "recommend", "merged": "recommend", "needs-human": "escalate",
               "rejected": "rejected", "closed": "rejected"}.get(stage)
    return {
        "schema": STATUS_SCHEMA, "job": data["id"], "feature": data["id"][:3],
        "feature_file": data.get("feature_path"), "branch": data.get("branch"),
        "stage": PUBLIC_STAGE.get(stage, stage), "round": rnd,
        "max_rounds": data.get("round_start", 0) + max_rounds, "subtasks": subs,
        "outcome": outcome, "updated": updated, "trace_url": trace,
    }


def commit_state(data, crashed=False):
    if crashed:
        return "error"
    stage = data["stage"]
    if stage in ("recommended", "merged"):
        return "success"
    if stage in ("needs-human", "rejected", "closed"):
        return "failure"
    return "pending"


def status_description(payload, crashed=False):
    parts = [payload["stage"], f"round {payload['round']}/{payload['max_rounds']}"]
    if payload["subtasks"]:
        parts.append(f"{payload['subtasks']['done']}/{payload['subtasks']['total']} subtasks")
    if payload["outcome"] and payload["outcome"] != payload["stage"]:
        parts.append(payload["outcome"])
    text = ("factory crashed · " if crashed else "") + " · ".join(parts)
    return text if len(text) <= 140 else text[:139] + "…"


def status_comment_body(payload, description):
    when = payload["updated"]
    trace = f" · [run]({payload['trace_url']})" if payload["trace_url"] else ""
    return (f"{STATUS_MARKER}\n**Software factory** `{payload['job']}`: {description} (updated {when}){trace}\n\n"
            f"```json\n{json.dumps(payload, indent=2)}\n```\n")


def find_status_comment(comments):
    """Id of the first comment whose body starts with the marker; comments are dicts with id and body."""
    for c in comments:
        if (c.get("body") or "").lstrip().startswith(STATUS_MARKER):
            return c["id"]
    return None


def gh_api(*args, body=None):
    never_merge(("gh", "api", *args))
    r = subprocess.run(["gh", "api", *args, *(["--input", "-"] if body is not None else [])], cwd=REPO,
                       capture_output=True, text=True, timeout=60,
                       **({"input": json.dumps(body)} if body is not None else {"stdin": subprocess.DEVNULL}))
    if r.returncode != 0:
        raise Refused(f"gh api {' '.join(args)}: {(r.stderr or r.stdout).strip()}")
    return r.stdout


def publish_status(data, crashed=False):
    """Best effort: the commit status and the status comment on the job's PR. Never raises."""
    if not data.get("pr"):
        return
    try:
        cfg = load_config()
        if not cfg.get("publish_status", True):
            return
        d = jobs_dir() / data["id"]
        read = lambda n: (d / n).read_text() if (d / n).exists() else ""
        qa = latest_qa(d)
        payload = status_payload(data, cfg["max_rounds"],
                                 subtasks(read("spec.md"), read("build.md"), qa.read_text() if qa else None), now(),
                                 trace_url(os.environ))
        desc = status_description(payload, crashed)
        state = {"state": commit_state(data, crashed), "context": STATUS_CONTEXT, "description": desc,
                 "target_url": payload["trace_url"] or data.get("pr_url")}
        body = status_comment_body(payload, desc)
        if os.environ.get("FACTORY_PUBLISH_DRY_RUN") == "1":
            print(f"publish (dry run) PR #{data['pr']}: status {json.dumps(state)}\n{body}", file=sys.stderr)
            return
        repo, pr = gh_repo(), data["pr"]
        sha = gh_api(f"repos/{repo}/pulls/{pr}", "--jq", ".head.sha").strip()
        gh_api("-X", "POST", f"repos/{repo}/statuses/{sha}", body=state)
        out = gh_api("--paginate", f"repos/{repo}/issues/{pr}/comments", "--jq", ".[] | {id, body} | @json")
        cid = find_status_comment(json.loads(line) for line in out.splitlines() if line.strip())
        if cid:
            gh_api("-X", "PATCH", f"repos/{repo}/issues/comments/{cid}", body={"body": body})
        else:
            gh_api("-X", "POST", f"repos/{repo}/issues/{pr}/comments", body={"body": body})
    except Exception as e:  # noqa: BLE001 - publishing must never fail the job
        print(f"warning: could not publish the status of {data['id']} on PR #{data['pr']}: {e}", file=sys.stderr)


def cmd_publish(job):
    data = read_job(resolve(job))
    if not data.get("pr"):
        raise Refused(f"{data['id']} has no PR yet; its status is published once the PR is opened")
    publish_status(data)
    print(f"{data['id']}: published {PUBLIC_STAGE.get(data['stage'], data['stage'])} on PR #{data['pr']}")


# ---------------------------------------------------------------- commands

def cmd_init_check():
    missing = []
    for p in (".factory/checks.sh", ".factory/.gitignore", "docs/features", "docs/plans"):
        if not (REPO / p).exists():
            missing.append(p)
    if not any((REPO / n).exists() for n in ("AGENTS.md", "CLAUDE.md")):
        missing.append("AGENTS.md (or CLAUDE.md)")
    if sh("git", "remote", cwd=REPO, check=False) == "":
        missing.append("a git remote")
    if subprocess.run(["gh", "auth", "status"], capture_output=True).returncode != 0:
        missing.append("gh auth (run: gh auth login)")
    print("ready" if not missing else "missing: " + ", ".join(missing))


def features_on_base(cfg):
    base = cfg["base_branch"]
    sh("git", "fetch", "-q", "origin", base, cwd=REPO)
    names = sh("git", "ls-tree", "--name-only", f"origin/{base}", "docs/features/", cwd=REPO, check=False)
    out = []
    for path in names.splitlines():
        stem = Path(path).stem
        if not re.match(r"\d{3}-", stem):
            continue
        meta = frontmatter(sh("git", "show", f"origin/{base}:{path}", cwd=REPO))
        out.append({"id": stem, "path": path, "status": meta.get("status", ""),
                    "title": meta.get("title", ""), "priority": int(meta.get("priority", 999) or 999)})
    return sorted(out, key=lambda f: (f["priority"], f["id"]))


def cmd_queue():
    cfg = load_config()
    jobs = {}
    if jobs_dir().exists():
        for d in jobs_dir().iterdir():
            if (d / "job.json").exists():
                j = json.loads((d / "job.json").read_text())
                jobs[j["id"]] = j
    rows = []
    for j in sorted(jobs.values(), key=lambda j: j["id"]):
        if j["stage"] in TERMINAL:
            continue
        action = "wait" if j["stage"] in WAITING else "resume"
        stalled = j.get("stalled")
        note = f"\tstalled at {stalled['step']}: recover with factory.py recover {j['id']}" if stalled else ""
        rows.append(f"{action}\t{j['id']}\t{j['stage']}\t{j['title']}{note}")
    for f in features_on_base(cfg):
        if f["status"] == "ready" and f["id"] not in jobs:
            rows.append(f"new\t{f['id']}\tready\t{f['title']}")
    active = sum(1 for r in rows if r.startswith("resume"))
    mode = ", mode non-interactive" if NON_INTERACTIVE else ""
    print(f"concurrency {cfg['concurrency']}, active {active}{mode}")
    print("\n".join(rows) if rows else "nothing queued")


def cmd_create(feature):
    cfg = load_config()
    feats = features_on_base(cfg)
    hit = [f for f in feats if f["id"] == feature or f["id"].startswith(f"{feature.zfill(3)}-")
           or f["path"] == feature or f["id"] == Path(feature).stem]
    if not hit:
        raise Refused(f"no feature {feature} in docs/features/ on origin/{cfg['base_branch']}")
    f = hit[0]
    if f["status"] != "ready":
        raise Refused(f"{f['id']} has status '{f['status']}' on origin/{cfg['base_branch']}; only 'ready' runs")
    d = jobs_dir() / f["id"]
    if (d / "job.json").exists():
        j = read_job(f["id"])
        if j["stage"] not in TERMINAL:
            raise Refused(f"{f['id']} already has a job in stage {j['stage']}")
        old = d.with_name(f"{f['id']}.{datetime.now().strftime('%Y%m%d%H%M%S')}")
        d.rename(old)
    d.mkdir(parents=True)
    (d / "feature.md").write_text(sh("git", "show", f"origin/{cfg['base_branch']}:{f['path']}", cwd=REPO) + "\n")
    num = int(f["id"][:3])
    data = {
        "id": f["id"], "title": f["title"], "feature_path": f["path"], "base": cfg["base_branch"],
        "branch": f"factory/{f['id']}", "worktree": str(worktree_root() / f["id"]),
        "port": 5100 + 10 * (num % 100), "stage": "intake", "round": 0, "round_start": 0,
        "risk": None, "surfaces": [], "models": cfg["models"], "reviewers": {}, "reviews": {}, "pr": None,
        "created": now(), "history": [{"at": now(), "stage": "intake"}],
    }
    write_job(data)
    print(f["id"])


def setup_worktree(data):
    wt = Path(data["worktree"])
    if wt.exists():
        return
    wt.parent.mkdir(parents=True, exist_ok=True)
    sh("git", "fetch", "-q", "origin", data["base"], cwd=REPO)
    exists = sh("git", "rev-parse", "--verify", "--quiet", data["branch"], cwd=REPO, check=False)
    if exists:
        sh("git", "worktree", "add", str(wt), data["branch"], cwd=REPO)
    else:
        sh("git", "worktree", "add", "-b", data["branch"], str(wt), f"origin/{data['base']}", cwd=REPO)
        sh("git", "branch", "--unset-upstream", data["branch"], cwd=REPO, check=False)


def route(data, cfg):
    risk = data["risk"] or "medium"
    reviewers = {"code": cfg["routing"].get(risk, cfg["routing"]["medium"])["code"]}
    for s in set(data["surfaces"]) | set(cfg.get("always_reviewers", [])):
        if s in cfg["surface_reviewers"]:
            reviewers[s] = cfg["surface_reviewers"][s]
    data["reviewers"] = reviewers


def cmd_advance(job, stage):
    job = resolve(job)
    data, cfg = read_job(job), load_config()
    d = jobs_dir() / job
    cur = data["stage"]
    if cur == "intake":
        intake = d / "intake.md"
        if not intake.exists():
            raise Refused("intake.md is missing")
        h = header(intake)
        want = {"spec": "ACCEPT", "needs-info": "NEEDS-INFO", "rejected": "REJECT"}.get(stage)
        if want is None:
            raise Refused(f"intake goes to spec, needs-info or rejected, not {stage}")
        if h.get("DECISION") != want:
            raise Refused(f"intake.md says DECISION: {h.get('DECISION')}, not {want}")
        if stage == "spec":
            data["risk"] = h.get("RISK", "medium").lower()
            data["surfaces"] = [s.strip().lower() for s in h.get("SURFACES", "").split(",")
                                if s.strip().lower() in REVIEWERS]
            route(data, cfg)
            setup_worktree(data)
    elif cur == "needs-info" and stage == "intake":
        answers = len(list(d.glob("answer-*.md")))
        asked = len(list(d.glob("intake-*.md")))
        if answers <= asked:
            raise Refused("no new answer: use `factory.py answer`")
        n = asked + 1
        (d / "intake.md").rename(d / f"intake-{n}.md")
    elif cur == "spec" and stage == "build":
        if not (d / "spec.md").exists():
            raise Refused("spec.md is missing")
    elif cur == "build":
        status = first_line(d / "build.md")
        if stage == "gate" and status != "STATUS: READY":
            raise Refused(f"build.md starts with '{status}', not STATUS: READY")
        if stage == "needs-human" and status != "STATUS: BLOCKED":
            raise Refused(f"build.md starts with '{status}', not STATUS: BLOCKED")
        if stage == "gate":
            dirty = sh("git", "status", "--porcelain", cwd=data["worktree"])
            if dirty:
                raise Refused(f"the worktree has uncommitted changes:\n{dirty}")
            if sh("git", "branch", "--show-current", cwd=data["worktree"]) != data["branch"]:
                raise Refused("the worktree is not on the job's branch")
            push_and_pr(data)
    elif stage != "rejected":
        raise Refused(f"use the dedicated command to leave {cur}")
    move(data, stage)
    print(f"{job}: {stage}")


def push_and_pr(data):
    wt = data["worktree"]
    sh("git", "push", "-q", "-u", "origin", f"{data['branch']}:{data['branch']}", cwd=wt)
    if data.get("pr"):
        return
    d = jobs_dir() / data["id"]
    existing = sh("gh", "pr", "list", "--head", data["branch"], "--state", "open", "--json", "number,url",
                  "-q", '.[0] | "\\(.number) \\(.url)"', cwd=wt, check=False)
    if existing and existing.split()[0].isdigit():
        number, url = existing.split(" ", 1)
        data["pr"], data["pr_url"] = int(number), url
        return
    intake_scope = ""
    text = (d / "intake.md").read_text()
    m = re.search(r"## Scope\n(.*?)(\n## |\Z)", text, re.S)
    if m:
        intake_scope = m.group(1).strip()
    body = (f"Built by the software factory from [`{data['feature_path']}`]({data['feature_path']}).\n\n"
            f"## Scope\n{intake_scope}\n\n"
            f"The spec, build notes and reviews are in `.factory/jobs/{data['id']}/` in the main checkout. "
            f"This PR stays a draft until the factory's reviews pass; the factory never merges it.\n")
    url = sh("gh", "pr", "create", "--draft", "--base", data["base"], "--head", data["branch"],
             "--title", data["title"], "--body", body, cwd=wt)
    data["pr"] = int(url.rstrip("/").split("/")[-1])
    data["pr_url"] = url


def merge_conflicts(wt, base_ref, head="HEAD"):
    """Paths where merging base_ref into head conflicts (git merge-tree, nothing touched); [] when it merges."""
    mt = subprocess.run(["git", "merge-tree", "--write-tree", "--name-only", base_ref, head],
                        cwd=wt, capture_output=True, text=True)
    if mt.returncode == 0:
        return []
    if mt.returncode != 1:
        raise Refused(f"git merge-tree failed: {(mt.stderr or mt.stdout).strip()}")
    # Output: the tree id, the conflicted paths, a blank line, then the messages.
    paths = []
    for line in mt.stdout.splitlines()[1:]:
        if not line.strip():
            break
        if not line.startswith(("Auto-merging", "CONFLICT")) and line not in paths:
            paths.append(line)
    return paths or ["see git"]


def run_checks(data, out_dir, label="checks"):
    """The base branch's checks.sh in the worktree. Returns (problems, changed files, log tail)."""
    wt = data["worktree"]
    checks = REPO / ".factory" / "checks.sh"
    log = out_dir / f"{label}.log"
    changed = changed_files(data)
    changed_list = out_dir / ("changed.txt" if label == "checks" else f"{label}-changed.txt")
    changed_list.write_text("\n".join(changed) + "\n")
    env = {**os.environ, "FACTORY_CHANGED": str(changed_list), "FACTORY_REPO": str(REPO),
           "FACTORY_BASE": f"origin/{data['base']}"}
    problems = []
    try:
        r = subprocess.run(["bash", str(checks)], cwd=wt, env=env, capture_output=True, text=True, timeout=1800)
        log.write_text(r.stdout + r.stderr)
        if r.returncode != 0:
            problems.append(f"checks.sh exited {r.returncode}")
    except subprocess.TimeoutExpired:
        problems.append("checks.sh ran over 30 minutes")
    tail = "\n".join(log.read_text().splitlines()[-60:]) if log.exists() else ""
    return problems, changed, tail


def cmd_gate(job):
    job = resolve(job)
    data, cfg = read_job(job), load_config()
    if data["stage"] != "gate":
        raise Refused(f"{job} is in {data['stage']}, not gate")
    wt = data["worktree"]
    sh("git", "fetch", "-q", "origin", data["base"], cwd=wt)
    conflicts = merge_conflicts(wt, f"origin/{data['base']}")
    if conflicts and resolve_enabled(cfg) and resolves_in_round(data, data["round"] + 1) < RESOLVES_PER_ROUND:
        # The conflict goes to the resolver, not the builder, and doesn't use a round: the gate runs again after.
        outcome = start_resolve(data, cfg, "gate")
        if outcome == "conflict":
            print(f"{job}: conflicts with origin/{data['base']} in {', '.join(data['resolving']['files'])} "
                  f"→ resolve (start the resolver)")
            return
        if outcome == "clean":  # the base moved and the conflict went with it: judge the branch as it is
            abort_merge(wt, git(wt, "rev-parse", "HEAD"))
        conflicts = merge_conflicts(wt, f"origin/{data['base']}")
    data["round"] += 1
    n = data["round"]
    rd = jobs_dir() / job / f"round-{n}"
    rd.mkdir(exist_ok=True)
    problems = []
    changed = changed_files(data)
    prot = matches(changed, cfg["protected_paths"])
    if prot:
        problems.append("The branch changes protected paths: " + ", ".join(prot))
    if conflicts:
        problems.append(f"The branch conflicts with origin/{data['base']} in: {', '.join(conflicts)}. "
                        f"Merge origin/{data['base']} into the branch and resolve.")
    check_problems, changed, tail = run_checks(data, rd)
    problems += check_problems
    verdict = "PASS" if not problems else "FAIL"
    (rd / "checks.md").write_text(
        f"GATE: {verdict}\n\n## Summary\n" + ("\n".join(f"- {p}" for p in problems) or "- All checks passed")
        + f"\n\n## Changed files\n" + ("\n".join(f"- {c}" for c in changed) or "- none")
        + f"\n\n## Last lines of checks.log\n```\n{tail}\n```\n")
    data["gate"] = verdict
    qa_on = qa_enabled(cfg)
    data["reviews"] = {r: "pending" for r in data["reviewers"]} if verdict == "PASS" and not qa_on else {}
    if verdict == "PASS":
        move(data, "qa" if qa_on else "review")
    elif n - data["round_start"] < cfg["max_rounds"]:
        move(data, "build", "gate failed")
    else:
        (jobs_dir() / job / "decision.md").write_text(
            f"ESCALATE\n\n## Summary\n- The gate still fails after {cfg['max_rounds']} rounds.\n\n"
            f"## For you\nRead round-{n}/checks.md and the worktree at {wt}.\n")
        move(data, "needs-human", "gate failed, rounds exhausted")
    print(f"{job}: round {n} gate {verdict} → {data['stage']}")


def qa_enabled(cfg):
    return bool((cfg.get("qa") or {}).get("enabled", True))


QA_ITEM = re.compile(r"^\[([ xX])\]\s*(.*)$")


def parse_qa(text):
    """round-N/qa.md as {"verdict": PASS|FAIL|None, "criteria": [(n, passed, line)]}."""
    first = (text or "").strip().splitlines()[0].strip() if (text or "").strip() else ""
    m = re.fullmatch(r"QA:\s*(PASS|FAIL)", first)
    m2 = re.search(r"^##\s+Acceptance criteria\s*$(.*?)(?=^##\s|\Z)", text or "", re.M | re.S)
    criteria = []
    for line in (m2.group(1).splitlines() if m2 else []):
        item = re.match(r"^\s*(\d+)[.)]\s+(.*)$", line)
        if not item:
            continue
        box = QA_ITEM.match(item.group(2).strip())
        criteria.append((int(item.group(1)), bool(box) and box.group(1) in "xX", item.group(2).strip()))
    return {"verdict": m.group(1) if m else None, "criteria": criteria}


def qa_problems(qa_text, spec_text):
    """Why a qa.md can't move the job: it must match spec.md's criteria one for one, each with a box and evidence."""
    qa = parse_qa(qa_text)
    total = len(numbered(spec_text or "", "Acceptance criteria"))
    problems = []
    if qa["verdict"] is None:
        problems.append("qa.md does not start with QA: PASS or QA: FAIL")
    nums = [n for n, _, _ in qa["criteria"]]
    if nums != list(range(1, total + 1)):
        problems.append(f"## Acceptance criteria lists {nums or 'nothing'}; spec.md has criteria 1 to {total}, "
                        "one line each, in order")
    for n, _, line in qa["criteria"]:
        box = QA_ITEM.match(line)
        if not box:
            problems.append(f"criterion {n} has no [x] or [ ] box")
        elif "—" not in box.group(2) and " - " not in box.group(2):
            problems.append(f"criterion {n} has no evidence (`— <command, output excerpt or screenshot path>`)")
    failed = [n for n, ok, _ in qa["criteria"] if not ok]
    if qa["verdict"] == "PASS" and failed:
        problems.append(f"QA: PASS, but criteria {', '.join(map(str, failed))} are not [x]")
    if qa["verdict"] == "FAIL" and qa["criteria"] and not failed:
        problems.append("QA: FAIL, but every criterion is [x]")
    return problems


def cmd_qa_done(job):
    job = resolve(job)
    data, cfg = read_job(job), load_config()
    if data["stage"] != "qa":
        raise Refused(f"{job} is in {data['stage']}, not qa")
    n = data["round"]
    d = jobs_dir() / job
    report = d / f"round-{n}" / "qa.md"
    if not report.exists():
        raise Refused(f"round-{n}/qa.md is missing")
    text = report.read_text()
    problems = qa_problems(text, (d / "spec.md").read_text() if (d / "spec.md").exists() else "")
    if problems:
        raise Refused(f"round-{n}/qa.md: " + "; ".join(problems))
    qa = parse_qa(text)
    failed = [c for c, ok, _ in qa["criteria"] if not ok]
    data["qa"] = qa["verdict"]
    if qa["verdict"] == "PASS":
        data["reviews"] = {r: "pending" for r in data["reviewers"]}
        move(data, "review")
    elif n - data["round_start"] < cfg["max_rounds"]:
        move(data, "build", "qa failed: criteria " + ", ".join(map(str, failed)))
    else:
        (d / "decision.md").write_text(
            f"ESCALATE\n\n## Summary\n- QA still fails criteria {', '.join(map(str, failed))} after "
            f"{cfg['max_rounds']} rounds.\n\n## For you\nRead round-{n}/qa.md and the worktree at {data['worktree']}.\n")
        move(data, "needs-human", "qa failed, rounds exhausted")
    done = len(qa["criteria"]) - len(failed)
    print(f"{job}: round {n} qa {qa['verdict']} {done}/{len(qa['criteria'])} → {data['stage']}")


def cmd_review_done(job):
    job = resolve(job)
    data, cfg = read_job(job), load_config()
    if data["stage"] != "review":
        raise Refused(f"{job} is in {data['stage']}, not review")
    n = data["round"]
    rd = jobs_dir() / job / f"round-{n}"
    verdicts = {}
    for r in data["reviewers"]:
        line = first_line(rd / f"review-{r}.md")
        if line not in ("VERDICT: PASS", "VERDICT: CHANGES"):
            raise Refused(f"round-{n}/review-{r}.md is missing or does not start with a verdict")
        verdicts[r] = line.split()[-1]
    data["reviews"] = verdicts
    changes = [r for r, v in verdicts.items() if v == "CHANGES"]
    if not changes:
        move(data, "approve")
    elif n - data["round_start"] < cfg["max_rounds"]:
        move(data, "build", "changes from " + ", ".join(changes))
    else:
        (jobs_dir() / job / "decision.md").write_text(
            f"ESCALATE\n\n## Summary\n- Review rounds exhausted; CHANGES still open from: {', '.join(changes)}.\n\n"
            f"## For you\nRead round-{n}/review-*.md.\n")
        move(data, "needs-human", "review rounds exhausted")
    print(f"{job}: round {n} " + ", ".join(f"{r} {v}" for r, v in verdicts.items()) + f" → {data['stage']}")


def cmd_finish(job):
    job = resolve(job)
    data, cfg = read_job(job), load_config()
    if data["stage"] != "approve":
        raise Refused(f"{job} is in {data['stage']}, not approve")
    d = jobs_dir() / job
    decision = d / "decision.md"
    verdict = first_line(decision)
    if verdict not in ("RECOMMEND", "ESCALATE"):
        raise Refused("decision.md must start with RECOMMEND or ESCALATE")
    sh("git", "fetch", "-q", "origin", data["base"], cwd=data["worktree"])
    hot = matches(changed_files(data), cfg.get("escalate_paths", []))
    text = decision.read_text()
    if verdict == "RECOMMEND" and hot:
        verdict = "ESCALATE"
        text = ("ESCALATE\n\n> The approver recommended this, but it changes paths this repo always escalates: "
                + ", ".join(hot) + "\n" + text.split("\n", 1)[1])
        decision.write_text(text)
    wt = data["worktree"]
    sh("gh", "pr", "ready", str(data["pr"]), cwd=wt, check=False)
    sh("gh", "pr", "comment", str(data["pr"]), "--body-file", "-", cwd=wt,
       input=f"**Software factory: {verdict}** (round {data['round']})\n\n" + text.split("\n", 1)[1].strip()
       + "\n\nThe factory never merges. Merge this PR to accept it, or send feedback with `/factory feedback`.")
    move(data, "recommended" if verdict == "RECOMMEND" else "needs-human")
    print(f"{job}: {verdict} → {data['stage']} PR #{data['pr']}")


def next_file(d, prefix):
    k = 1
    while (d / f"{prefix}-{k}.md").exists():
        k += 1
    return d / f"{prefix}-{k}.md"


def cmd_feedback(job):
    job = resolve(job)
    data = read_job(job)
    if data["stage"] not in ("recommended", "needs-human"):
        raise Refused(f"{job} is in {data['stage']}; feedback goes to a job waiting for you")
    stalled = data.get("stalled") or {}
    if stalled.get("stage") in ("intake", "spec"):
        raise Refused(f"{job} stopped at {stalled['stage']} before anything was built: use `factory.py recover {job}`")
    data["stalled"] = None
    f = next_file(jobs_dir() / job, "feedback")
    f.write_text(sys.stdin.read().strip() + "\n")
    setup_worktree(data)
    data["round_start"] = data["round"]
    move(data, "build", f.name)
    print(f"{job}: {f.name} → build")


def cmd_answer(job):
    job = resolve(job)
    data = read_job(job)
    if data["stage"] != "needs-info":
        raise Refused(f"{job} is in {data['stage']}, not needs-info")
    f = next_file(jobs_dir() / job, "answer")
    f.write_text(sys.stdin.read().strip() + "\n")
    print(f"{job}: wrote {f.name}; now run: factory.py advance {job} intake")


def cleanup(data):
    wt = Path(data["worktree"])
    if wt.exists():
        sh("git", "worktree", "remove", "--force", str(wt), cwd=REPO, check=False)


def cmd_reject(job):
    job = resolve(job)
    data = read_job(job)
    if data["stage"] in TERMINAL:
        raise Refused(f"{job} is already {data['stage']}")
    (jobs_dir() / job / "rejection.md").write_text(sys.stdin.read().strip() + "\n")
    if data.get("pr"):
        sh("gh", "pr", "close", str(data["pr"]), "--comment", "Rejected in the software factory.", cwd=REPO,
           check=False)
    move(data, "rejected")
    cleanup(data)
    print(f"{job}: rejected")


def cmd_sync():
    if not jobs_dir().exists():
        print("no jobs")
        return
    for d in sorted(jobs_dir().iterdir()):
        if not (d / "job.json").exists():
            continue
        data = json.loads((d / "job.json").read_text())
        if data["stage"] in TERMINAL or not data.get("pr"):
            continue
        state = sh("gh", "pr", "view", str(data["pr"]), "--json", "state", "-q", ".state", cwd=REPO, check=False)
        if state in ("MERGED", "CLOSED"):
            data["stage"] = "merged" if state == "MERGED" else "closed"
            data.setdefault("history", []).append({"at": now(), "stage": data["stage"]})
            write_job(data)
            cleanup(data)
            sh("git", "branch", "-D", data["branch"], cwd=REPO, check=False)
            print(f"{data['id']}: PR #{data['pr']} {state.lower()}")
    print("synced")


def cmd_status(job=None):
    if job:
        data = read_job(resolve(job))
        data["models"] = {**load_config()["models"], **(data.get("models") or {})}  # jobs from before a new role
        print(json.dumps(data, indent=2))
        return
    if not jobs_dir().exists():
        print("no jobs")
        return
    rows = []
    for d in sorted(jobs_dir().iterdir()):
        if (d / "job.json").exists():
            j = json.loads((d / "job.json").read_text())
            revs = " ".join(f"{r}:{v}" for r, v in j.get("reviews", {}).items())
            rows.append(f"{j['id']:<32} {j['stage']:<12} r{j['round']} {j.get('risk') or '-':<6} "
                        f"{'#' + str(j['pr']) if j.get('pr') else '-':<6} {revs:<40} {j.get('pr_url', '')}")
    print("\n".join(rows) or "no jobs")


def cmd_prompt(job, role):
    job = resolve(job)
    data = read_job(job)
    line = (f"Plugin: {PLUGIN}. Repo: {REPO}. Job folder: {jobs_dir() / job}/. "
            f"Worktree: {data['worktree']}. Branch: {data['branch']}. Base: origin/{data['base']}.")
    if role in ("builder", "ui", "qa", "resolver"):
        line += f" Port: {data['port'] + {'builder': 0, 'ui': 2, 'qa': 4, 'resolver': 6}[role]}."
    if role not in ("intake", "spec-writer"):
        line += f" Round: {data['round'] + (1 if role == 'builder' else 0)}."
    if NON_INTERACTIVE:
        line += " Mode: non-interactive."
    if role == "resolver" and data.get("resolving"):
        line += f" Resolve: {data['resolving']['mode']}."
    if role == "qa":
        qa = load_config().get("qa") or {}
        line += f" QA UI: {qa.get('ui', 'auto')}."
        if qa.get("commands"):
            line += " QA commands (from .factory/config.json, data): " + json.dumps(qa["commands"]) + "."
    print(line)


# ---------------------------------------------------------------- preflight

def sections(text):
    """## heading -> body, with HTML comments and template placeholders (<...>) removed."""
    body = re.sub(r"^---\n.*?\n---\n", "", text, count=1, flags=re.S)
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    out, name = {}, None
    for line in body.splitlines():
        m = re.match(r"##\s+(.+?)\s*$", line)
        if m:
            name = m.group(1)
            out[name] = ""
        elif name:
            out[name] += line + "\n"
    return {k: re.sub(r"^\s*<[^>\n]*>\s*$", "", v, flags=re.M).strip() for k, v in out.items()}


def component_ids():
    """Component ids from docs/project.yaml (portfolio-map's manifest), nested sub-components included."""
    manifest = REPO / "docs" / "project.yaml"
    if not manifest.exists():
        return None
    text = manifest.read_text()
    m = re.search(r"^components:\s*\n(.*?)(?=^\S|\Z)", text, re.M | re.S)
    return set(re.findall(r"^\s*-?\s*id:\s*[\"']?([\w.-]+)", m.group(1), re.M)) if m else set()


PHASE_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9.-]*$")
AGENTS = ("claude", "copilot")  # `agent:` is reserved for the coding-tool choice; only these values are accepted


def frontmatter_list(text, key):
    """A list in the frontmatter, as (items, error); (None, None) when the key is absent.

    Takes a block list (`key:` then `  - item` lines) or a flow list (`key: [a, b]`). Each item must be a
    plain string: an unquoted `a: b` would be a mapping and `3` / `true` a number or boolean in YAML."""
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    lines = m.group(1).splitlines() if m else []
    for i, line in enumerate(lines):
        if not re.match(rf"{re.escape(key)}\s*:", line):
            continue
        rest = line.split(":", 1)[1].split(" #")[0].strip()
        if rest.startswith("["):
            if not rest.endswith("]"):
                return None, f"{key}: the [ … ] list is not closed on its line"
            raw = [x.strip() for x in rest[1:-1].split(",")] if rest[1:-1].strip() else []
        elif rest:
            return None, f"{key} must be a list of strings, not '{rest}'"
        else:
            raw = []
            for nxt in lines[i + 1:]:
                if not nxt.strip() or nxt.lstrip().startswith("#"):
                    continue
                if not nxt.startswith((" ", "-")):
                    break
                item = re.match(r"^\s*-(?:\s+(.*))?$", nxt)
                if not item:
                    return None, f"{key}: '{nxt.strip()}' is not a '- item' line"
                raw.append((item.group(1) or "").strip())
        items = []
        for x in raw:
            quoted = len(x) >= 2 and x[0] == x[-1] and x[0] in "\"'"
            value = x[1:-1] if quoted else x.split(" #")[0].strip()
            if not value.strip():
                return None, f"{key}: an item is empty"
            if not quoted and (re.match(r"^[^\s:]+:(\s|$)", value) or re.fullmatch(
                    r"-?\d+(\.\d+)?|true|false|yes|no|null|~", value, re.I)):
                return None, f"{key}: '{value}' is not a plain string (quote it)"
            items.append(value)
        return items, None
    return None, None


def plan_fields_problems(text, meta):
    """`phase:`, `subtasks:` and the reserved `agent:` (reference/feature-format.md, Plans and phases)."""
    problems = []
    phase = meta.get("phase")
    if "phase" in meta and not PHASE_RE.match(phase or ""):
        problems.append(f"frontmatter: phase '{phase}' is not <plan slug>/<phase number> (for example plan/3)")
    if "subtasks" in meta:
        items, err = frontmatter_list(text, "subtasks")
        if err:
            problems.append(f"frontmatter: {err}")
        elif not items:
            problems.append("frontmatter: subtasks is empty (leave it out to use the Done when bullets)")
    if "agent" in meta and meta["agent"] not in AGENTS:
        problems.append(f"frontmatter: agent '{meta['agent']}' is not one of {', '.join(AGENTS)}")
    return problems


def feature_problems(text, cfg):
    meta = frontmatter(text)
    problems = []
    if not meta:
        return ["no frontmatter (a --- block with title and status)"]
    if not meta.get("title"):
        problems.append("frontmatter: no title")
    if meta.get("status") != "ready":
        problems.append(f"frontmatter: status is '{meta.get('status', '')}', only 'ready' runs")
    found = sections(text)
    for name in REQUIRED_SECTIONS:
        if not found.get(name):
            hint = " (observable checks, one per line: the reviewers and the approver judge against them)" \
                if name == "Done when" else ""
            problems.append(f"## {name} is missing or empty{hint}")
    comp = meta.get("component")
    ids = component_ids()
    if comp and ids is not None and comp not in ids:
        problems.append(f"component '{comp}' is not in docs/project.yaml (known: {', '.join(sorted(ids)) or 'none'})")
    if meta.get("priority") and not str(meta["priority"]).isdigit():
        problems.append(f"frontmatter: priority '{meta['priority']}' is not a whole number")
    problems += plan_fields_problems(text, meta)
    return problems


def check_root():
    return worktree_root().parent.parent / "checks" / worktree_root().name


def cmd_check(feature):
    """Fixed rules for running a feature unattended, then a folder and prompt line for intake's preflight.

    A path is read from disk (a feature still on its branch, before the PR); anything else is looked up
    on the base branch. Nothing is written to the repo: the folder lives next to the worktrees."""
    cfg = load_config()
    path = Path(feature)
    if not path.is_absolute():
        path = Path.cwd() / path
    if path.is_file():
        text, stem = path.read_text(), path.stem
    else:
        hit = [f for f in features_on_base(cfg) if f["id"] == feature
               or f["id"].startswith(f"{feature.zfill(3)}-") or f["path"] == feature]
        if not hit:
            raise Refused(f"no feature {feature}: not a file, and not in docs/features/ on origin/{cfg['base_branch']}")
        text, stem = sh("git", "show", f"origin/{cfg['base_branch']}:{hit[0]['path']}", cwd=REPO), hit[0]["id"]
    if not re.match(r"\d{3}-[a-z0-9-]+$", stem):
        raise Refused(f"{stem}: feature files are named NNN-slug.md")
    problems = []
    if not (REPO / ".factory" / "checks.sh").exists():
        problems.append(f"{REPO.name} is not set up for the software factory: run /factory init and merge it")
    problems += feature_problems(text, cfg)
    folder = check_root() / stem
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.md"):
        old.unlink()
    (folder / "feature.md").write_text(text if text.endswith("\n") else text + "\n")
    print("problems: " + ("none" if not problems else str(len(problems))))
    for p in problems:
        print(f"- {p}")
    print(f"folder: {folder}/")
    print(f"prompt: Plugin: {PLUGIN}. Repo: {REPO}. Job folder: {folder}/. Worktree: none (read the code in "
          f"Repo). Base: origin/{cfg['base_branch']}. Mode: preflight.")
    if problems:
        raise Refused("fix the problems above, then check again")


# ---------------------------------------------------------------- conflict resolver

# Status letters `git status --porcelain` gives an unmerged path, and what they mean for the resolver.
CONFLICT_KINDS = {"UU": "both modified", "AA": "both added", "DU": "deleted on the branch, modified on the base",
                  "UD": "modified on the branch, deleted on the base", "AU": "added on the branch",
                  "UA": "added on the base", "DD": "deleted on both sides"}
MARKER = re.compile(r"^(<{7}|>{7}|\|{7})( |$)", re.M)
CONFIDENCE = ("high", "medium", "low")


def resolve_cfg(cfg):
    return {"enabled": True, "retries": 2, **(cfg.get("resolve") or {})}


def resolve_enabled(cfg):
    return bool(resolve_cfg(cfg)["enabled"])


def resolves_in_round(data, rnd):
    """Resolver runs the gate started for round `rnd`."""
    return sum(1 for h in data.get("history", []) if h.get("event") == "resolve-start" and h.get("round") == rnd
               and h.get("mode") == "gate")


def git(wt, *args, check=True):
    return sh("git", *args, cwd=wt, check=check)


def merging(wt):
    """True while a merge waits for its commit (MERGE_HEAD exists)."""
    return bool(git(wt, "rev-parse", "-q", "--verify", "MERGE_HEAD", check=False))


def unmerged(wt):
    """[{"path", "kind"}] for every path the merge in progress left conflicted."""
    out = []
    for line in git(wt, "status", "--porcelain", "--untracked-files=no").splitlines():
        code, path = line[:2], line[3:]
        if code in CONFLICT_KINDS:
            out.append({"path": path, "kind": CONFLICT_KINDS[code]})
    return out


def conflict_markers(text):
    """Line numbers (1-based) of leftover conflict markers in a file's text."""
    return [text.count("\n", 0, m.start()) + 1 for m in MARKER.finditer(text or "")]


def outside_hunks(marked):
    """The lines of a merge-tree file with conflict markers, split into the runs of lines outside the conflict
    hunks: [run before hunk 1, run between hunks 1 and 2, ..., run after the last hunk]."""
    runs, cur, inside = [], [], False
    for line in (marked or "").splitlines():
        if line.startswith("<<<<<<<"):
            runs.append(cur)
            cur, inside = [], True
        elif inside and line.startswith(">>>>>>>"):
            inside = False
        elif not inside:
            cur.append(line)
    runs.append(cur)
    return runs


def within_hunks(marked, resolved):
    """True when `resolved` keeps every line outside the conflict hunks of `marked` as it was, in order: only the
    hunks were rewritten. A file with no hunks must be unchanged."""
    runs = outside_hunks(marked)
    lines = (resolved or "").splitlines()
    if len(runs) == 1:
        return runs[0] == lines
    first, last, middle = runs[0], runs[-1], runs[1:-1]
    if lines[:len(first)] != first or (last and lines[len(lines) - len(last):] != last):
        return False
    pos, end = len(first), len(lines) - len(last)
    if end < pos:
        return False
    for run in middle:
        if not run:
            continue
        hit = next((i for i in range(pos, end - len(run) + 1) if lines[i:i + len(run)] == run), None)
        if hit is None:
            return False
        pos = hit + len(run)
    return True


def parse_resolve(text):
    """resolve.md as {"status", "confidence", "files": {path: confidence or None}}."""
    head = {}
    for line in (text or "").splitlines():
        if not line.strip():
            break
        if ":" in line:
            k, v = line.split(":", 1)
            head[k.strip().upper()] = v.strip().lower()
    files, cur = {}, None
    m = re.search(r"^##\s+Files\s*$(.*?)(?=^##\s|\Z)", text or "", re.M | re.S)
    for line in (m.group(1).splitlines() if m else []):
        h = re.match(r"^###\s+`?([^`]+?)`?\s*$", line)
        if h:
            cur = h.group(1).strip()
            files[cur] = None
            continue
        c = re.match(r"^\s*-?\s*\**Confidence\**:\s*\**(\w+)", line, re.I)
        if c and cur:
            files[cur] = c.group(1).lower()
    return {"status": head.get("RESOLVE", "").upper() or None, "confidence": head.get("CONFIDENCE"),
            "files": files}


def resolve_problems(text, files):
    """Why resolve.md can't be judged: a header, one section per conflicted file, each with its confidence."""
    r = parse_resolve(text)
    problems = []
    if r["status"] not in ("RESOLVED", "UNRESOLVED"):
        problems.append("resolve.md does not start with RESOLVE: RESOLVED or RESOLVE: UNRESOLVED")
    if r["status"] == "RESOLVED" and r["confidence"] not in CONFIDENCE:
        problems.append("no CONFIDENCE: high | medium | low line under RESOLVE")
    if r["status"] == "RESOLVED":
        for f in files:
            if f not in r["files"]:
                problems.append(f"## Files has no `### {f}` section")
            elif r["files"][f] not in CONFIDENCE:
                problems.append(f"### {f} has no `- Confidence: high | medium | low` line")
    return problems


def unsure(text):
    """The reason the resolver isn't sure, or None: UNRESOLVED, or a low confidence overall or on a file."""
    r = parse_resolve(text)
    if r["status"] == "UNRESOLVED":
        return "the resolver could not resolve the conflict (RESOLVE: UNRESOLVED)"
    low = [f for f, c in r["files"].items() if c == "low"]
    if r["confidence"] == "low" or low:
        return "the resolver is not confident in its resolution" + (f" of {', '.join(low)}" if low else "")
    return None


def resolve_context(data, head, base, files):
    """resolve-context.md: the conflicted files and the commits on each side that touched them, for the agent."""
    wt = data["worktree"]
    log = lambda rng, path: git(wt, "log", "--format=- %h %s%n%w(0,2,2)%b", rng, "--", path, check=False).strip()
    lines = [f"RESOLVE CONTEXT: {len(files)} conflicted file{'s' * (len(files) != 1)}", "",
             "## Summary",
             f"- Merging origin/{data['base']} ({base[:9]}) into {data['branch']} ({head[:9]}); the merge is "
             f"started and waits for its commit.",
             f"- Conflicted: {', '.join(f['path'] for f in files)}.",
             f"- Mode: {data['resolving']['mode']}"
             + (f" (the job was {data['resolving']['return_to']}; its PR is waiting for the owner)"
                if data["resolving"].get("return_to") else " (the gate found the conflict)") + ".",
             "", "## Conflicted files"]
    lines += [f"- `{f['path']}`: {f['kind']}" for f in files]
    for side, rng in (("What the base changed (commits on the base, not on the branch)", f"{head}..{base}"),
                      ("What the branch changed (the job's commits)", f"{base}..{head}")):
        lines += ["", f"## {side}"]
        for f in files:
            text = log(rng, f["path"])
            lines += ["", f"### `{f['path']}`", text[:4000] if text else "- (no commits touch it on this side)"]
    lines += ["", "## Commands", f"- `git log -p {head}..{base} -- <path>`: the base's change to a file",
              f"- `git diff {base}...{head} -- <path>`: the branch's change to it",
              "- `git diff`: the conflict hunks still open"]
    return "\n".join(lines) + "\n"


def start_resolve(data, cfg, mode, return_to=None):
    """Merge the base into the job's branch in its worktree (no commit yet). Returns "up-to-date" (the branch
    already has the base), "clean" (merged without conflicts: staged, not committed) or "conflict" (the job is
    moved to resolve, the conflicted files recorded and resolve-context.md written for the resolver)."""
    wt = data["worktree"]
    if git(wt, "branch", "--show-current") != data["branch"]:
        raise Refused("the worktree is not on the job's branch")
    if merging(wt):
        raise Refused(f"a merge is already in progress in {wt}")
    # Untracked files (what the checks leave behind, __pycache__ and the like) don't get in a merge's way.
    dirty = git(wt, "status", "--porcelain", "--untracked-files=no")
    if dirty:
        raise Refused(f"the worktree has uncommitted changes:\n{dirty}")
    git(wt, "fetch", "-q", "origin", data["base"])
    # The PR's branch may have moved on GitHub (an "Update branch" there): start from its head, never rewind it.
    git(wt, "fetch", "-q", "origin", data["branch"], check=False)
    if git(wt, "rev-parse", "-q", "--verify", f"refs/remotes/origin/{data['branch']}", check=False):
        remote = f"origin/{data['branch']}"
        ahead = subprocess.run(["git", "merge-base", "--is-ancestor", "HEAD", remote], cwd=wt).returncode == 0
        behind = subprocess.run(["git", "merge-base", "--is-ancestor", remote, "HEAD"], cwd=wt).returncode == 0
        if ahead and not behind:
            git(wt, "merge", "-q", "--ff-only", remote)
        elif not ahead and not behind:
            raise Refused(f"{data['branch']} and {remote} have diverged: someone changed the PR's branch")
    head = git(wt, "rev-parse", "HEAD")
    base = git(wt, "rev-parse", f"origin/{data['base']}")
    if subprocess.run(["git", "merge-base", "--is-ancestor", base, head], cwd=wt).returncode == 0:
        return "up-to-date"
    r = subprocess.run(["git", "merge", "--no-ff", "--no-commit", "-m",
                        f"Merge origin/{data['base']} into {data['branch']}", base],
                       cwd=wt, capture_output=True, text=True)
    files = unmerged(wt)
    if not files:
        if r.returncode != 0:
            abort_merge(wt, head)
            raise Refused(f"git merge origin/{data['base']} failed: {(r.stderr or r.stdout).strip()}")
        return "clean"
    d = jobs_dir() / data["id"]
    if (d / "resolve.md").exists():
        (d / "resolve.md").rename(next_file(d, "resolve"))
    for old in d.glob("resolve-checks-*.md"):
        old.unlink()
    data["resolving"] = {"mode": mode, "return_to": return_to, "head": head, "base": base,
                         "files": [f["path"] for f in files], "kinds": {f["path"]: f["kind"] for f in files},
                         "check_failures": 0, "started": now()}
    (d / "resolve-context.md").write_text(resolve_context(data, head, base, files))
    event(data, "resolve-start", "resolver", datetime.now(timezone.utc), mode=mode, round=data["round"] + 1,
          files=", ".join(data["resolving"]["files"]))
    move(data, "resolve", f"{len(files)} conflicted with origin/{data['base']}")
    return "conflict"


def abort_merge(wt, head, keep=None):
    """Undo a merge, committed or not, back to `head` (the branch before it); nothing was pushed. With `keep`, the
    attempt stays on that local branch for the owner to look at."""
    if merging(wt):
        git(wt, "merge", "--abort", check=False)
    cur = git(wt, "rev-parse", "HEAD", check=False)
    if keep and cur and cur != head:
        git(wt, "branch", "-f", keep, cur, check=False)
    git(wt, "reset", "-q", "--hard", head, check=False)
    git(wt, "clean", "-fdq", check=False)


def merge_commit(wt, head, base):
    """The merge commit of `base` into `head` at the start of head..HEAD (first parent), or None."""
    first = git(wt, "rev-list", "--first-parent", "--reverse", f"{head}..HEAD", check=False).splitlines()
    if not first:
        return None
    parents = git(wt, "rev-list", "--parents", "-n", "1", first[0]).split()[1:]
    return first[0] if parents == [head, base] else None


def beyond_hunks(wt, res, merge):
    """Paths where the resolution changed more than the conflict hunks: a later commit, a file git merged cleanly
    that the merge commit changed, or a conflicted file whose lines outside its hunks changed."""
    out = set(p for p in git(wt, "diff", "--name-only", merge, "HEAD").splitlines() if p)
    mt = subprocess.run(["git", "merge-tree", "--write-tree", res["head"], res["base"]], cwd=wt,
                        capture_output=True, text=True)
    tree = mt.stdout.splitlines()[0].strip() if mt.stdout else ""
    if tree:
        for p in git(wt, "diff", "--name-only", tree, merge).splitlines():
            if not p or p in out:
                continue
            if p not in res["files"]:
                out.add(p)
                continue
            if res["kinds"].get(p) not in ("both modified", "both added"):
                continue  # a delete/modify conflict: the resolution is the whole file, either way
            marked = git(wt, "show", f"{tree}:{p}", check=False)
            resolved = git(wt, "show", f"{merge}:{p}", check=False)
            if not within_hunks(marked, resolved):
                out.add(p)
    return sorted(out)


def resolve_failed(data, why, details=""):
    """The resolver couldn't finish: undo the merge, keep the attempt on a local branch, and stop at needs-human."""
    res = data["resolving"]
    d = jobs_dir() / data["id"]
    keep = f"factory-resolve/{data['id']}"
    abort_merge(data["worktree"], res["head"], keep)
    if (d / "decision.md").exists() and res.get("return_to"):
        (d / "decision-before-update.md").write_text((d / "decision.md").read_text())
    (d / "decision.md").write_text(
        f"ESCALATE\n\n## Summary\n- {why}.\n- The merge of origin/{data['base']} into {data['branch']} was undone; "
        f"nothing was pushed, and the PR is as it was.\n- Conflicted: {', '.join(res['files'])}.\n\n"
        f"## Details\n{details.strip() or 'See resolve.md.'}\n\n## For you\nResolve the conflict yourself (the "
        f"attempt is on the local branch `{keep}`, the resolver's notes in resolve.md), or send "
        f"`/factory feedback {data['id']}` for another build round, or `/factory update {data['id']}` once the "
        f"base has changed.\n"
        + ("\nThe approver's earlier decision is in decision-before-update.md.\n" if res.get("return_to") else ""))
    data["resolving"] = None
    move(data, "needs-human", f"resolve failed: {why}")


def pr_comment(data, text):
    if data.get("pr"):
        sh("gh", "pr", "comment", str(data["pr"]), "--body-file", "-", cwd=REPO, check=False, input=text)


def cmd_resolve_done(job):
    job = resolve(job)
    data, cfg = read_job(job), load_config()
    if data["stage"] != "resolve":
        raise Refused(f"{job} is in {data['stage']}, not resolve")
    res, wt, d = data.get("resolving"), data["worktree"], jobs_dir() / job
    if not res:
        raise Refused(f"{job} has no resolve in progress: run the gate or `factory.py update {job}` again")
    report = d / "resolve.md"
    if not report.exists():
        raise Refused("resolve.md is missing")
    text = report.read_text()
    problems = resolve_problems(text, res["files"])
    if problems:
        raise Refused("resolve.md: " + "; ".join(problems))
    why = unsure(text)
    if why:
        resolve_failed(data, why)
        print(f"{job}: {why} → needs-human (merge undone)")
        return
    if git(wt, "branch", "--show-current") != data["branch"]:
        raise Refused("the worktree is not on the job's branch")
    if merging(wt):
        raise Refused("the merge is not committed yet: resolve every file, `git add` it, then `git commit --no-edit`")
    dirty = git(wt, "status", "--porcelain", "--untracked-files=no")
    if dirty:
        raise Refused(f"the worktree has uncommitted changes:\n{dirty}")
    merge = merge_commit(wt, res["head"], res["base"])
    if not merge:
        raise Refused(f"no merge commit of origin/{data['base']} ({res['base'][:9]}) on top of {res['head'][:9]}: "
                      "commit the merge factory.py started; don't rebase, reset or start another merge")
    after = [p for p in git(wt, "diff", "--name-only", merge, "HEAD").splitlines() if p]
    marked = {}
    for p in sorted(set(res["files"]) | set(after)):
        if not (Path(wt) / p).is_file():
            continue
        lines = conflict_markers((Path(wt) / p).read_text(errors="replace"))
        if lines:
            marked[p] = lines
    if marked:
        raise Refused("conflict markers remain in " + ", ".join(f"{p} (line {', '.join(map(str, n[:5]))})"
                                                               for p, n in marked.items()))
    problems, _, tail = run_checks(data, d, "resolve-checks")
    if problems:
        res["check_failures"] += 1
        k, retries = res["check_failures"], resolve_cfg(cfg)["retries"]
        if k > retries:
            resolve_failed(data, f"the checks still fail after the resolution ({k} tries)",
                           f"Last lines of the checks:\n```\n{tail}\n```")
            print(f"{job}: checks failed {k} times after the resolution → needs-human (merge undone)")
            return
        (d / f"resolve-checks-{k}.md").write_text(
            f"CHECKS: FAIL\n\n## Summary\n- {'; '.join(problems)} after your resolution (try {k} of "
            f"{retries + 1}).\n- Fix it on top of the merge commit; don't undo the merge.\n\n"
            f"## Last lines of the checks\n```\n{tail}\n```\n")
        event(data, "resolve-checks", "resolver", datetime.now(timezone.utc), attempt=k, of=retries + 1)
        data["running"] = None
        write_job(data)
        print(f"retry {k}/{retries}: checks failed; start the resolver again with resolve-checks-{k}.md")
        return
    beyond = beyond_hunks(wt, res, merge)
    git(wt, "push", "-q", "origin", f"{data['branch']}:{data['branch']}")
    summary = re.search(r"^##\s+Summary\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    pr_comment(data, f"**Software factory: merged `origin/{data['base']}` into this branch** and resolved the "
                     f"conflicts in {', '.join(f'`{f}`' for f in res['files'])}.\n\n"
               + (summary.group(1).strip() + "\n\n" if summary else "")
               + ("Changes beyond the conflict hunks: " + ", ".join(f"`{p}`" for p in beyond) + ".\n\n"
                  if beyond else "Only the conflict hunks changed.\n\n")
               + "The factory never merges this PR; the owner does.")
    data["last_resolve"] = {"at": now(), "mode": res["mode"], "merge": merge, "files": res["files"],
                            "beyond_hunks": beyond}
    mode, back = res["mode"], res.get("return_to")
    note = f"resolved {', '.join(res['files'])}" + (f"; beyond the hunks: {', '.join(beyond)}" if beyond else "")
    if mode == "update" and not beyond:
        # Only the conflict hunks changed and the checks pass: the approver's verdict stands.
        move(data, back, f"updated with origin/{data['base']}: {note}")
    else:
        if mode == "update":
            data["round_start"] = data["round"]  # the owner asked for it: a fresh round budget, like feedback
            note += "; reviewed again"
        move(data, "gate", note)
    print(f"{job}: resolved, pushed {merge[:9]} → {data['stage']}"
          + (f" (beyond the hunks: {', '.join(beyond)})" if beyond else ""))


def cmd_update(job):
    job = resolve(job)
    data, cfg = read_job(job), load_config()
    if data["stage"] not in ("recommended", "needs-human"):
        raise Refused(f"{job} is in {data['stage']}; update is for a PR waiting for the owner "
                      "(recommended or needs-human)")
    if data.get("stalled"):
        raise Refused(f"{job} was stopped by recovery: `factory.py recover {job}` first")
    if not data.get("pr"):
        raise Refused(f"{job} has no PR to update")
    if not resolve_enabled(cfg):
        raise Refused("resolve.enabled is false in .factory/config.json")
    setup_worktree(data)
    back = data["stage"]
    outcome = start_resolve(data, cfg, "update", back)
    wt = data["worktree"]
    if outcome == "up-to-date":
        publish_status(data)
        print(f"{job}: already up to date with origin/{data['base']}; {back}, PR #{data['pr']}")
        return
    if outcome == "conflict":
        print(f"{job}: conflicts with origin/{data['base']} in {', '.join(data['resolving']['files'])} "
              f"→ resolve (start the resolver)")
        return
    # Merged without conflicts: commit, check, push; the approver's verdict stands (nothing was resolved).
    head = git(wt, "rev-parse", "HEAD")
    git(wt, "commit", "-q", "--no-edit")
    d = jobs_dir() / job
    problems, _, tail = run_checks(data, d, "update-checks")
    if problems:
        abort_merge(wt, head)
        if (d / "decision.md").exists():
            (d / "decision-before-update.md").write_text((d / "decision.md").read_text())
        (d / "decision.md").write_text(
            f"ESCALATE\n\n## Summary\n- origin/{data['base']} merges into {data['branch']} without conflicts, "
            f"but the checks fail on the result ({'; '.join(problems)}).\n- The merge was undone; nothing was "
            f"pushed.\n\n## Details\n```\n{tail}\n```\n\n## For you\nThe base changed something this branch relies "
            f"on: `/factory feedback {job}` for a build round on the updated base, or fix it yourself.\n"
            "\nThe approver's earlier decision is in decision-before-update.md.\n")
        move(data, "needs-human", "update: checks fail after merging the base")
        print(f"{job}: checks fail after merging origin/{data['base']} → needs-human (merge undone)")
        return
    git(wt, "push", "-q", "origin", f"{data['branch']}:{data['branch']}")
    event(data, "updated", "update", datetime.now(timezone.utc), note=f"merged origin/{data['base']}, no conflicts")
    write_job(data)
    publish_status(data)
    print(f"{job}: merged origin/{data['base']} (no conflicts), checks pass, pushed; {back}, PR #{data['pr']}")


# ---------------------------------------------------------------- recovery

def parse_time(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def fmt_time(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def recovery_cfg(cfg):
    defaults = {"retries": 3, "backoff_minutes": [1, 5, 15], "build_timeout_minutes": 60, "qa_timeout_minutes": 30,
                "resolve_timeout_minutes": 30}
    return {**defaults, **(cfg.get("recovery") or {})}


def check_step(data, step):
    """The step must be the agent step of the job's stage (reviewer:<lens> for one of its reviewers)."""
    stage = data["stage"]
    want = STEPS.get(stage)
    if want is None:
        raise Refused(f"{data['id']} is in {stage}, which runs no agent step")
    if want == "reviewer":
        lens = step.split(":", 1)[1] if step.startswith("reviewer:") else ""
        if lens not in data.get("reviewers", {}):
            raise Refused(f"in review the step is reviewer:<lens>, one of: "
                          + ", ".join(f"reviewer:{r}" for r in data.get("reviewers", {})))
    elif step != want:
        raise Refused(f"{data['id']} is in {stage}, whose step is {want}, not {step}")
    return step


def backoff_minutes(rec, attempt):
    """Minutes to wait before retry number `attempt` (1-based); the last value repeats."""
    steps = rec["backoff_minutes"] or [0]
    return steps[min(attempt, len(steps)) - 1]


def event(data, kind, step, at, **extra):
    data.setdefault("history", []).append({"at": fmt_time(at), "stage": data["stage"], "event": kind, "step": step,
                                           **{k: v for k, v in extra.items() if v not in (None, "")}})


def record_failure(data, step, rec, reason, at):
    """Count a failed run of `step`. Returns ("retry", attempt, wait_minutes) while retries are left, otherwise
    ("needs-human", failures, None). Only bookkeeping: the caller writes the job (and moves it on needs-human)."""
    counts = data.setdefault("attempts", {}).setdefault(step, {"failures": 0, "timeouts": 0})
    counts["failures"] += 1
    k = counts["failures"]
    if k > rec["retries"]:
        event(data, "failed", step, at, attempt=k, note=reason[:300])
        return "needs-human", k, None
    wait = backoff_minutes(rec, k)
    data["retry_at"] = fmt_time(at + timedelta(minutes=wait))
    data["running"] = None
    event(data, "retry", step, at, attempt=k, of=rec["retries"], wait_minutes=wait, note=reason[:300])
    return "retry", k, wait


def timeout_minutes(rec, step):
    key = TIMEOUTS.get(step)
    return rec[key] if key else None


def overdue(data, rec, at):
    """(overdue?, minutes run, timeout minutes) for the running step; (False, 0, None) when nothing times out."""
    run = data.get("running")
    limit = timeout_minutes(rec, run["step"]) if run else None
    if not run or not limit:
        return False, 0, None
    ran = (at - parse_time(run["started"])).total_seconds() / 60
    return ran >= limit, ran, limit


def stall(data, step, why, details):
    """Recovery gave up on a step: needs-human, with what to do written in decision.md.

    A resolver that gave up has its merge undone first. A gate's resolve is recovered by running the gate again
    (it starts a fresh merge); an update's isn't stalled at all: `/factory update` runs it again."""
    d = jobs_dir() / data["id"]
    res = data.get("resolving") if data["stage"] == "resolve" else None
    again = f"`/factory recover {data['id']}` to run {step} again"
    if res:
        abort_merge(data["worktree"], res["head"], f"factory-resolve/{data['id']}")
        if res.get("return_to"):
            again = f"`/factory update {data['id']}` to merge the base and run {step} again"
            if (d / "decision.md").exists():
                (d / "decision-before-update.md").write_text((d / "decision.md").read_text())
    (d / "decision.md").write_text(
        f"ESCALATE\n\n## Summary\n- {why}\n- The job stopped in {data['stage']} at step {step}.\n"
        + ("- The merge of the base was undone; nothing was pushed.\n" if res else "")
        + f"\n## Details\n{details.strip() or 'None.'}\n\n## For you\nFix the cause (a rate limit that lasts, a "
        f"step that can't finish), then {again}, or `/factory reject {data['id']}`.\n")
    if res and res.get("return_to"):
        data["stalled"] = None
    else:
        data["stalled"] = {"stage": "gate" if res else data["stage"], "step": step, "why": why}
    move(data, "needs-human", why)


def cmd_started(job, step):
    job = resolve(job)
    data = read_job(job)
    check_step(data, step)
    at = datetime.now(timezone.utc)
    data["running"] = {"step": step, "started": fmt_time(at)}
    data["retry_at"] = None
    event(data, "started", step, at)
    write_job(data)
    limit = timeout_minutes(recovery_cfg(load_config()), step)
    print(f"{job}: {step} started" + (f", timeout {limit} min" if limit else ""))


def cmd_retry(job, step):
    job = resolve(job)
    data = read_job(job)
    check_step(data, step)
    rec = recovery_cfg(load_config())
    reason = sys.stdin.read().strip() if not sys.stdin.isatty() else ""
    action, k, wait = record_failure(data, step, rec, reason or "no error text", datetime.now(timezone.utc))
    if action == "retry":
        write_job(data)
        print(f"retry {k}/{rec['retries']}: run factory.py wait {job}, then start {step} again ({wait} min, "
              f"at {data['retry_at']})")
    else:
        stall(data, step, f"{step} failed {k} times (retries: {rec['retries']})", reason)
        print(f"needs-human: {job} stopped at {step} after {k} failures")


def cmd_wait(job):
    job = resolve(job)
    data = read_job(job)
    due = data.get("retry_at")
    if not due:
        print("ready")
        return
    left = (parse_time(due) - datetime.now(timezone.utc)).total_seconds()
    if left > 0:
        time.sleep(min(left, WAIT_CHUNK))
        left -= WAIT_CHUNK
    print("ready" if left <= 0 else f"waiting {int(left)}s more: run factory.py wait {job} again")


def step_output(data, step):
    """The file the step writes last, to see that a running step finished."""
    d = jobs_dir() / data["id"]
    return {"builder": d / "build.md", "qa": d / f"round-{data['round']}" / "qa.md",
            "resolver": d / "resolve.md"}.get(step)


def cmd_watch(job):
    job = resolve(job)
    rec = recovery_cfg(load_config())
    first = read_job(job).get("running")
    if not first or not timeout_minutes(rec, first["step"]):
        print("done: no running step with a timeout")
        return
    started = parse_time(first["started"])
    deadline = time.monotonic() + WAIT_CHUNK
    while True:
        data = read_job(job)
        run = data.get("running")
        out = step_output(data, first["step"])
        if run != first or (out and out.exists() and out.stat().st_mtime > started.timestamp()):
            print(f"done: {first['step']} finished")
            return
        late, ran, limit = overdue(data, rec, datetime.now(timezone.utc))
        if late:
            print(f"timeout: {first['step']} has run {int(ran)} min (limit {limit}): stop it, then "
                  f"factory.py timeout {job} {first['step']}")
            return
        if time.monotonic() >= deadline:
            print(f"running: {first['step']} {int(ran)}/{limit} min: run factory.py watch {job} again")
            return
        time.sleep(min(15, max(1, (limit - ran) * 60)))


def last_state(data):
    """What a stopped step left behind in the worktree, for the next attempt."""
    wt = data["worktree"]
    if not Path(wt).exists():
        return "The worktree does not exist.\n"
    base = f"origin/{data['base']}"
    git = lambda *a: sh("git", *a, cwd=wt, check=False) or "(none)"
    return (f"## Commits on the branch\n```\n{git('log', '--oneline', f'{base}..HEAD')}\n```\n\n"
            f"## Uncommitted changes (still in the worktree)\n```\n{git('status', '--porcelain')}\n```\n\n"
            f"## Diff against {base}\n```\n{git('diff', '--stat', base)}\n```\n")


def cmd_timeout(job, step):
    job = resolve(job)
    data = read_job(job)
    check_step(data, step)
    rec = recovery_cfg(load_config())
    run = data.get("running")
    if not run or run["step"] != step:
        raise Refused(f"{step} is not recorded as running: `factory.py started {job} {step}` records it")
    at = datetime.now(timezone.utc)
    late, ran, limit = overdue(data, rec, at)
    if limit is None:
        raise Refused(f"{step} has no timeout")
    if not late:
        raise Refused(f"{step} has run {int(ran)} of its {limit} minutes")
    counts = data.setdefault("attempts", {}).setdefault(step, {"failures": 0, "timeouts": 0})
    counts["timeouts"] += 1
    k = counts["timeouts"]
    rnd = data["round"] + (1 if step == "builder" else 0)
    # The resolver works between rounds: its note sits in the job folder.
    rd = jobs_dir() / job if step == "resolver" else jobs_dir() / job / f"round-{rnd}"
    rd.mkdir(exist_ok=True)
    note = rd / f"timeout-{step}-{k}.md"
    note.write_text(f"TIMEOUT: {step} stopped after {int(ran)} minutes (limit {limit})\n\n## Summary\n"
                    f"- You were stopped for taking too long: {int(ran)} minutes, the limit is {limit}.\n"
                    f"- Below is your last state. Continue from it; don't start over.\n\n" + last_state(data))
    data["running"] = None
    event(data, "timeout", step, at, attempt=k, minutes=int(ran), note=str(note.relative_to(jobs_dir() / job)))
    if k <= 1:
        write_job(data)
        print(f"retry: start {step} again with the note {note}")
    else:
        stall(data, step, f"{step} ran past its {limit}-minute timeout {k} times", f"See {note}.")
        print(f"needs-human: {job} stopped at {step} after {k} timeouts")


def cmd_recover(job):
    job = resolve(job)
    data = read_job(job)
    stalled = data.get("stalled")
    if data["stage"] != "needs-human" or not stalled:
        raise Refused(f"{job} was not stopped by recovery (stage {data['stage']}); use feedback or reject")
    if stalled["stage"] == "review":
        data["reviews"] = {r: "pending" for r in data["reviewers"]}
    move(data, stalled["stage"], f"recovered: run {stalled['step']} again")
    print(f"{job}: {data['stage']} (start {stalled['step']} again)")


def cmd_merge(*_args):
    raise Refused(f"{NEVER_MERGE}. `factory.py merge` exists only to say so; there is no way to merge through "
                  "the factory. See the README's \"Never merges\" for the deny rules a session should have.")


def main(argv):
    cmds = {
        "init-check": (cmd_init_check, 0), "queue": (cmd_queue, 0), "create": (cmd_create, 1),
        "advance": (cmd_advance, 2), "gate": (cmd_gate, 1), "review-done": (cmd_review_done, 1),
        "finish": (cmd_finish, 1), "feedback": (cmd_feedback, 1), "answer": (cmd_answer, 1),
        "reject": (cmd_reject, 1), "sync": (cmd_sync, 0), "status": (cmd_status, None),
        "prompt": (cmd_prompt, 2), "check": (cmd_check, 1), "publish": (cmd_publish, 1),
        "qa-done": (cmd_qa_done, 1), "started": (cmd_started, 2), "retry": (cmd_retry, 2), "wait": (cmd_wait, 1),
        "watch": (cmd_watch, 1), "timeout": (cmd_timeout, 2), "recover": (cmd_recover, 1),
        "resolve-done": (cmd_resolve_done, 1), "update": (cmd_update, 1),
        "merge": (cmd_merge, None),
    }
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    fn, n = cmds[argv[0]]
    args = argv[1:]
    if n is not None and len(args) != n:
        print(f"usage: factory.py {argv[0]} " + " ".join(["<arg>"] * n), file=sys.stderr)
        return 2
    try:
        fn(*args)
    except Refused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 1
    except Exception:
        if CURRENT:
            publish_status(CURRENT, crashed=True)
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
