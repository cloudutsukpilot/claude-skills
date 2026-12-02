#!/usr/bin/env python3
"""Validate an interactive diagram (diagrams/<name>/diagram.yml) before building it.

Structural checks only: layout is computed in the browser by ELK, so overlaps and readability are
checked by scripts/preview.cjs. Icons, colours, kinds, protocols and card names are read from
engine/diagram.js, so this file cannot drift from the engine.

  python3 validate.py diagrams/<name>/diagram.yml [--level 1|2|3] [--layout PATH | --no-layout]

--level is the skill tier the diagram is written for (default: detected from the features it uses):
  1  structure: components, levels, arrows with why, proto and port
  2  + connections: certificates on every arrow, view tabs, exchange cards
  3  + stories: use cases (scenarios) with paths and outcomes, geo map
A level-1 diagram is not warned about missing certificates; a level-3 diagram must have use cases.

The hand placement file (layout.yml next to diagram.yml, or <stem>.layout.yml) is checked too when it
exists: every container and component it names must still exist, and positions and sizes must be numbers.

Exit code 1 if there are errors.
"""
import argparse
import re
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve()
ENGINE_JS = HERE.parent.parent / "engine" / "diagram.js"
SRC = ENGINE_JS.read_text() if ENGINE_JS.exists() else ""


def block(name):
    m = re.search(r"const " + name + r" = (\{.*?\n  \});", SRC, re.S)
    return m.group(1) if m else ""


ICONS = set(re.findall(r"^\s+(\w+): '<", block("ICONS"), re.M))
PALETTE = set(re.findall(r"(\w+): '#", block("PALETTE")))
KINDS = set(re.findall(r"(\w+): \['#", block("KINDS")))
PROTO_KIND = dict(re.findall(r"(\w+): '(\w+)'", block("PROTO_KIND")))
CARDS = set(re.findall(r"^    (\w+): \{ title:", block("CARDS"), re.M))
TONES = {"fail", "ok", "warn"}
DIRECTIONS = {"right", "down", "left", "up"}
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
# A component's panel (const FACTS and STATUS in diagram.js): `summary` and `how` are required, plus a `url` or an
# `api`; `where` and `when` are optional short chips. `status` (and `phase`) sit on the component itself.
FACT_KEYS = re.findall(r"'(\w+)'", (re.search(r"const FACTS = (\[.*?\]);", SRC) or [None, ""])[1]) or [
    "summary", "how", "where", "when", "url", "api"]
STATUSES = set(re.findall(r"(\w+): '", (re.search(r"const STATUS = (\{.*?\});", SRC) or [None, ""])[1])) or {
    "built", "planned", "deferred", "external"}
FACT_REQUIRED = ["summary", "how"]
FACT_LIMITS = {"summary": 200, "how": 280, "where": 60, "when": 60}
OLD_FACTS = {"what": "summary", "why": "summary"}
# Certificates (const CERT_KEYS and CERT_TYPES in diagram.js): a top-level `certs:` catalog, referenced by
# every edge's `certs:` (a catalog id, {server, client, note} or {none: "why there is no TLS"}).
CERT_KEYS = re.findall(r"'(\w+)'", (re.search(r"const CERT_KEYS = (\[.*?\]);", SRC) or [None, ""])[1]) or [
    "label", "type", "by", "issuer", "key", "valid", "stored", "trust", "note"]
CERT_TYPES = set(re.findall(r"(\w+): '", (re.search(r"const CERT_TYPES = (\{.*?\});", SRC) or [None, ""])[1])) or {
    "public", "private", "cluster", "self", "key"}
CERT_REQUIRED = ["label", "type", "by", "issuer", "valid", "trust"]
TLS_PROTOS = {"HTTPS", "WSS", "AMQPS", "MQTTS", "LDAPS"}
# A packet's content for the inspector: an edge's `packet` (request) / `reply` (response), or a step's
# `packets: {<edge id or ~id>: …}`. Real content is copied from code (`source`) or marked `illustrative`.
PACKET_KEYS = ["summary", "line", "headers", "body", "lang", "note", "source", "illustrative"]
TRUST = set(re.findall(r"(\w+): \['", (re.search(r"const TRUST = (\{.*?\});", SRC) or [None, ""])[1])) or {
    "internet", "partner", "corporate", "private"}
HA_KEYS = {"replicas", "zones", "dr"}
META_KEYS = {"scope", "as_of", "owner", "sources"}
STALE_DAYS = 180
# Acronyms every reader of an architecture diagram knows; anything else needs a `glossary:` entry.
KNOWN_ACRONYMS = {
    "API", "APIS", "HTTP", "HTTPS", "TLS", "SSL", "TCP", "UDP", "IP", "DNS", "URL", "URI", "JSON", "XML", "YAML", "HTML",
    "CSS", "SQL", "PDF", "CSV", "ID", "IDS", "UI", "UX", "AI", "CI", "CD", "OK", "US", "UK", "EU", "CPU", "GPU", "RAM",
    "VM", "VMS", "SDK", "CLI", "PR", "PRS", "SSH", "REST", "SOAP", "JWT", "IT", "FAQ", "AM", "PM", "UTC", "GB", "MB",
    "KB", "TB", "MS", "NO", "QA", "DB", "OS", "PC", "TODO", "N/A", "GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS",
}# What must never reach a published page: live tokens and keys. Placeholders (`<token>`, `…`, `xxx`) pass.
SECRET_RES = [
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), "a GitHub token"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), "a GitHub token"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"), "an API key"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "an AWS access key"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), "a JWT"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "a private key"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "a Slack token"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{24,}"), "a bearer token"),
]


def check_packet(pk, where, E, W):
    """One packet: known keys, readable types, no secrets, and says where it came from."""
    if not isinstance(pk, dict):
        E(f"{where}: a packet must be a mapping of {', '.join(PACKET_KEYS)}")
        return
    for k in pk:
        if k not in PACKET_KEYS:
            E(f"{where}: unknown packet key `{k}` (use {', '.join(PACKET_KEYS)})")
    if not any(pk.get(k) not in (None, "") for k in ("line", "headers", "body")):
        E(f"{where}: a packet needs at least one of `line`, `headers` or `body`")
    h = pk.get("headers")
    if h is not None and not isinstance(h, (dict, list)):
        E(f"{where}: `headers` must be a mapping (name: value) or a list of `Name: value` lines")
    b = pk.get("body")
    if isinstance(b, str) and len(b) > 4000 or b is not None and not isinstance(b, str) and len(str(b)) > 4000:
        W(f"{where}: the body is long; keep the fields that explain the step and shorten the rest with `…`")
    if not pk.get("source") and not pk.get("illustrative"):
        W(f"{where}: say where the packet comes from: `source:` (the file or schema it was copied from) or `illustrative: true`")
    text = yaml.safe_dump(pk, allow_unicode=True)
    for rx, what in SECRET_RES:
        if rx.search(text):
            E(f"{where}: looks like {what}; use a placeholder such as `<token>` (diagrams get published)")


def proto_kind(e):
    return e.get("kind") or PROTO_KIND.get(re.split(r"[\s/+.-]", str(e.get("proto") or "").upper())[0])


def detect_level(data):
    if data.get("scenarios") or data.get("tour") or data.get("map"):
        return 3
    if data.get("certs") or data.get("views") or any(e.get("certs") or e.get("cards") for e in data.get("edges") or []):
        return 2
    return 1


def validate(data, path, level=None):
    level = level or detect_level(data)
    base = Path(path).resolve().parent
    errors, warns = [], []
    E, W = errors.append, warns.append
    if not data.get("title"):
        E("missing `title`")
    if not data.get("nodes"):
        E("missing `nodes`")
        return errors, warns
    for key in ("accent", "accent2"):
        if key in data and not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(data[key])):
            E(f"`{key}` must be #RRGGBB")
    for key in ("loop", "lock", "details", "focus", "zoom_lock", "drag_lock"):
        if key in data and not isinstance(data[key], bool):
            E(f"`{key}` must be true or false")
    if data.get("lock") and not (data.get("scenarios") or data.get("tour")):
        W("`lock` only affects use cases; this diagram has none")
    if data.get("details") and not (data.get("scenarios") or data.get("tour")):
        W("`details` only affects use cases; this diagram has none")
    if "people" in data and data["people"] not in ("left", "auto"):
        E("`people` must be `left` (the default: people start in the first column) or `auto`")
    if "subs" in data and data["subs"] not in ("panel", "canvas"):
        E("`subs` must be `panel` (the default: subtitles only in the side panel) or `canvas`")
    if "layout" in data and data["layout"] not in ("stable", "auto"):
        E("`layout` must be `stable` (the default) or `auto`")
    if "arrange" in data and data["arrange"] not in ("layered", "flow"):
        E("`arrange` must be `layered` (the default) or `flow`")
    if data.get("arrange") == "flow" and (data.get("layout") == "auto" or data.get("map")):
        W("`arrange: flow` only applies to the stable layout (not `layout: auto` or a `map:`)")
    if "cols" in data and not (isinstance(data["cols"], int) and not isinstance(data["cols"], bool) and data["cols"] >= 1):
        E("`cols` must be a whole number, 1 or more")
    if data.get("layout") and data.get("map"):
        W("`layout` doesn't apply to a `map:` diagram (components sit at their coordinates)")

    # Metadata: what the diagram covers, how fresh it is, who owns it and where its facts come from.
    meta = data.get("meta")
    if meta is None:
        W("no `meta:` (scope, as_of, owner, sources): readers can't tell what the diagram covers or how old it is")
    elif not isinstance(meta, dict):
        E("`meta` must be a mapping of scope, as_of, owner, sources")
    else:
        for k in meta:
            if k not in META_KEYS:
                E(f"`meta`: unknown key `{k}` (use {', '.join(sorted(META_KEYS))})")
        for k in ("scope", "as_of"):
            if not meta.get(k):
                W(f"`meta` has no `{k}`")
        if str(meta.get("as_of") or "").startswith("<"):
            # The templates' placeholder: a diagram made from one fills it in.
            W("`meta.as_of` is still the template's placeholder: set the day the facts were checked")
        elif meta.get("as_of"):
            import datetime as _dt
            try:
                day = _dt.date.fromisoformat(str(meta["as_of"]))
                age = (_dt.date.today() - day).days
                if age > STALE_DAYS:
                    W(f"`meta.as_of` is {age} days old: check the facts again and update the date")
                if age < 0:
                    W("`meta.as_of` is in the future")
            except ValueError:
                E("`meta.as_of` must be a date, YYYY-MM-DD")
    gloss = data.get("glossary") or {}
    if not isinstance(gloss, dict):
        E("`glossary` must be a mapping of term to meaning")
        gloss = {}
    classes = data.get("data_classes") or {}
    if not isinstance(classes, dict):
        E("`data_classes` must be a mapping of id to {label, note, color}")
        classes = {}
    for cid, c in classes.items():
        if not isinstance(c, dict) or not c.get("label"):
            E(f"data class `{cid}` needs a `label`")
        elif not c.get("note"):
            W(f"data class `{cid}`: add a `note` (what it covers and the rule for it); the legend shows it on hover")
        if isinstance(c, dict) and c.get("color") and c["color"] not in PALETTE and not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(c["color"])):
            E(f"data class `{cid}`: color must be one of {sorted(PALETTE)} or #RRGGBB")
    used_classes = set()

    def check_data(owner, val):
        for x in [] if val is None else ([val] if isinstance(val, str) else list(val)):
            if x not in classes:
                E(f"{owner}: unknown data class `{x}` (add it to the top-level `data_classes:`)")
            used_classes.add(x)

    nodes, parent, depth = {}, {}, {}

    def walk(n, par, d):
        nid = n.get("id")
        if not nid:
            E(f"component without id: {str(n)[:80]}")
            return
        if nid in nodes:
            E(f"duplicate id `{nid}`")
        if not ID_RE.match(str(nid)):
            E(f"id `{nid}`: use lowercase letters, digits, - and _ (it appears in URLs)")
        if not n.get("label"):
            E(f"`{nid}` needs a label")
        nodes[nid], parent[nid], depth[nid] = n, par, d
        icon = n.get("icon")
        if icon and str(icon).startswith(("si:", "http://", "https://", "data:")):
            pass
        elif icon and re.search(r"[/.]", str(icon)):
            if not (base / str(icon)).is_file():
                E(f"`{nid}`: logo {icon!r} not found next to the YAML file ({base / str(icon)})")
        elif icon and icon not in ICONS:
            E(f"`{nid}`: unknown icon {icon!r} (built-in: {', '.join(sorted(ICONS))})")
        if n.get("color") and n["color"] not in PALETTE and not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(n["color"])):
            E(f"`{nid}`: color must be one of {sorted(PALETTE)} or #RRGGBB")
        if n.get("tone") and n["tone"] not in TONES:
            E(f"`{nid}`: tone must be one of {sorted(TONES)}")
        if n.get("direction") and n["direction"] not in DIRECTIONS:
            E(f"`{nid}`: direction must be one of {sorted(DIRECTIONS)}")
        if n.get("direction") and not n.get("children"):
            W(f"`{nid}`: direction only affects groups (components with children)")
        if "arrange" in n and n["arrange"] not in ("layered", "flow"):
            E(f"`{nid}`: arrange must be `layered` or `flow`")
        if "cols" in n and not (isinstance(n["cols"], int) and not isinstance(n["cols"], bool) and n["cols"] >= 1):
            E(f"`{nid}`: cols must be a whole number, 1 or more")
        if ("arrange" in n or "cols" in n) and not n.get("children"):
            W(f"`{nid}`: arrange and cols only affect groups (components with children)")
        if "cols" in n and (n.get("arrange") or data.get("arrange")) != "flow":
            W(f"`{nid}`: cols only applies with `arrange: flow`")
        if "boundary" in n and n["boundary"] != "network":
            E(f"`{nid}`: boundary must be `network` (a VNet, VPC or subnet)")
        if n.get("boundary") and not n.get("children"):
            W(f"`{nid}`: boundary only applies to groups")
        if "trust" in n and n["trust"] not in TRUST:
            E(f"`{nid}`: trust must be one of {sorted(TRUST)}")
        if "ha" in n:
            ha = n["ha"]
            if not isinstance(ha, dict):
                E(f"`{nid}`: ha must be a mapping of replicas, zones, dr")
            else:
                for k in ha:
                    if k not in HA_KEYS:
                        E(f"`{nid}`: ha: unknown key `{k}` (use replicas, zones, dr)")
                if "zones" in ha and not (isinstance(ha["zones"], int) and not isinstance(ha["zones"], bool) and ha["zones"] >= 1):
                    E(f"`{nid}`: ha.zones must be a whole number, 1 or more")
        if "data" in n:
            check_data(f"`{nid}`", n["data"])
        if len(str(n.get("label", ""))) > 28:
            W(f"`{nid}`: label is long ({len(n['label'])} chars); keep it short and put the rest in `sub` or `detail`")
        if len(str(n.get("detail", ""))) > 900:
            W(f"`{nid}`: detail is {len(n['detail'])} chars; the panel reads best under ~600")
        cfg = n.get("config")
        if cfg is not None:
            code = cfg if isinstance(cfg, str) else cfg.get("code", "")
            if not code:
                E(f"`{nid}`: config needs `code`")
            elif len(str(code).splitlines()) > 80:
                W(f"`{nid}`: config is {len(str(code).splitlines())} lines; show the relevant part")
        facts = n.get("facts")
        status = n.get("status")
        if status is not None and status not in STATUSES:
            E(f"`{nid}`: status must be one of {sorted(STATUSES)}")
        if n.get("phase") is not None and status not in ("planned", "deferred"):
            W(f"`{nid}`: `phase` only shows with status planned or deferred")
        if status is None and not n.get("children"):
            no_status.append(nid)
        if facts is None:
            no_facts.append(nid)
        elif not isinstance(facts, dict):
            E(f"`{nid}`: facts must be a mapping of {', '.join(FACT_KEYS)}")
        else:
            for k in facts:
                if k in OLD_FACTS:
                    E(f"`{nid}`: fact `{k}` was merged into `{OLD_FACTS[k]}` (one lead sentence: what it is and why it's here)")
                elif k not in FACT_KEYS:
                    E(f"`{nid}`: unknown fact `{k}` (use {', '.join(FACT_KEYS)})")
            missing = [k for k in FACT_REQUIRED if not str(facts.get(k) or "").strip()]
            if missing:
                W(f"`{nid}`: facts lack {', '.join(missing)}")
            if not (facts.get("url") or facts.get("api")):
                W(f"`{nid}`: facts need a `url` or an `api` (say what reaches it when it has no address of its own)")
            for k, lim in FACT_LIMITS.items():
                v = facts.get(k)
                text = " ".join(map(str, v)) if isinstance(v, list) else str(v or "")
                if len(text) > lim:
                    W(f"`{nid}`: `{k}` is {len(text)} chars; keep it under ~{lim}" + (" (it shows as a chip)" if k in ("where", "when") else ""))
            url = facts.get("url")
            if isinstance(url, dict):
                for label, u in url.items():
                    if not re.match(r"https?://", str(u)):
                        E(f"`{nid}`: url `{label}` must be an http(s) address (use a list item for a note)")
                    if len(str(label)) > 24:
                        W(f"`{nid}`: url label `{label}` is long; it is a button")
        if not n.get("children") and not n.get("detail") and not n.get("config") and not facts:
            W(f"`{nid}`: a leaf without `facts` or `detail` gives readers nothing when clicked")
        for c in n.get("children") or []:
            walk(c, nid, d + 1)

    no_facts, no_status = [], []
    for n in data["nodes"]:
        walk(n, None, 0)

    # Hosting: in an architecture diagram every component sits in the group for where it is hosted (a
    # cloud, a cluster and its namespaces, a SaaS vendor, an on-prem network); only people (and their
    # devices) stand on their own at the top level. Process maps (`arrange: flow`, bands) are exempt.
    if data.get("arrange") != "flow" and not data.get("bands"):
        PEOPLE = {"user", "users", "laptop", "phone"}
        loose = [n.get("id") for n in data["nodes"] if isinstance(n, dict) and not n.get("children") and n.get("icon") not in PEOPLE]
        if loose:
            W(f"top-level component(s) {', '.join(f'`{x}`' for x in loose)} are not inside a hosting group: put each in the group "
              "for where it runs (cloud provider, cluster or namespace, SaaS vendor, on-prem network); only people stay on their own")

    # Bands: `bands:` on the top level or a group (horizontal swimlanes of a flow container), `band:`
    # on a component (one of its parent's bands), `hubs: false` to keep hubs in the main band.
    def band_ids(owner, where):
        bl = owner.get("bands")
        if bl is None:
            return None
        if not isinstance(bl, list) or not bl:
            E(f"{where}: `bands` must be a list of {{id, label?, main?}}")
            return set()
        ids, mains = set(), 0
        for b in bl:
            b = {"id": b} if isinstance(b, str) else b
            if not isinstance(b, dict) or not b.get("id"):
                E(f"{where}: every band needs an `id`")
                continue
            if b["id"] in ids:
                E(f"{where}: duplicate band `{b['id']}`")
            ids.add(b["id"])
            mains += bool(b.get("main"))
            for k in b:
                if k not in ("id", "label", "main"):
                    E(f"{where}: band `{b['id']}`: unknown key `{k}` (use id, label, main)")
        if mains > 1:
            E(f"{where}: only one band can be `main`")
        flow = (owner.get("arrange") or data.get("arrange")) == "flow"
        if not flow:
            W(f"{where}: `bands` only applies with `arrange: flow`")
        if where != "top level" and any(isinstance(b, dict) and b.get("label") for b in bl):
            W(f"{where}: band labels are drawn for the top level only")
        return ids

    def check_bands(owner, kids, where):
        ids = band_ids(owner, where)
        for k in kids or []:
            if "band" in k:
                if ids is None:
                    E(f"`{k.get('id')}`: band `{k['band']}` but {where} has no `bands:` list")
                elif k["band"] not in ids:
                    E(f"`{k.get('id')}`: unknown band `{k['band']}` (bands of {where}: {', '.join(sorted(ids))})")
            if k.get("children"):
                check_bands(k, k["children"], f"group `{k.get('id')}`")
            elif "bands" in k:
                W(f"`{k.get('id')}`: bands only affect groups (components with children)")
        if "hubs" in owner and not isinstance(owner["hubs"], bool):
            E(f"{where}: `hubs` must be true or false")

    check_bands(data, data["nodes"], "top level")
    if no_facts:
        shown = ", ".join(f"`{x}`" for x in no_facts[:8]) + (f" and {len(no_facts) - 8} more" if len(no_facts) > 8 else "")
        W(f"{len(no_facts)} component(s) without `facts` (summary, how, url/api; where, when): {shown}")
    if no_status:
        shown = ", ".join(f"`{x}`" for x in no_status[:8]) + (f" and {len(no_status) - 8} more" if len(no_status) > 8 else "")
        W(f"{len(no_status)} leaf component(s) without `status` (built, planned, deferred, external): {shown}")

    def ancestors(i):
        out = []
        while parent.get(i):
            i = parent[i]
            out.append(i)
        return out

    groups = [i for i, n in nodes.items() if n.get("children")]
    max_level = max([depth[g] + 1 for g in groups], default=0)
    if data.get("level", 1) > max_level:
        E(f"`level: {data.get('level')}` is deeper than the diagram ({max_level})")
    names = data.get("levels")
    if names and len(names) != max_level + 1:
        W(f"`levels` has {len(names)} names but the slider has {max_level + 1} positions (0..{max_level})")

    # How many components each level shows (level 0 should be a handful: about 3 to 9).
    for lvl in range(max_level + 1):
        # View-only components are not in the main view, so they don't count here.
        shown = [i for i in nodes if depth[i] <= lvl and all(depth[a] < lvl for a in ancestors(i))
                 and not any(nodes[x].get("views") for x in [i] + ancestors(i))]
        leaves = [i for i in shown if not (nodes[i].get("children") and depth[i] < lvl)]
        # The deepest level shows everything by design (explored by zooming); earlier levels should
        # stay readable at a glance.
        if lvl < max_level and len(leaves) > 45:
            W(f"level {lvl} shows {len(leaves)} components; nest more so each level stays readable")

    top = len(data["nodes"])
    if top > 10:
        W(f"level 0 shows {top} components; group them so the overview has about 3 to 9")

    certs = data.get("certs") or {}
    if not isinstance(certs, dict):
        E("`certs` must be a mapping of id -> certificate")
        certs = {}
    for cid, c in certs.items():
        if not ID_RE.match(str(cid)):
            E(f"cert `{cid}`: id must be lowercase, digits, - and _")
        if not isinstance(c, dict):
            E(f"cert `{cid}`: must be a mapping of {', '.join(CERT_KEYS)}")
            continue
        for k in c:
            if k not in CERT_KEYS:
                E(f"cert `{cid}`: unknown key `{k}` (use {', '.join(CERT_KEYS)})")
        for k in CERT_REQUIRED:
            if k == "issuer" and c.get("type") == "key":
                continue
            if not str(c.get(k) or "").strip():
                E(f"cert `{cid}`: needs `{k}`")
        if c.get("type") and c["type"] not in CERT_TYPES:
            E(f"cert `{cid}`: type must be one of {sorted(CERT_TYPES)}")
    used_certs, no_certs = set(), []

    def trust_of(i):
        for x in [i] + ancestors(i):
            if nodes[x].get("trust"):
                return nodes[x]["trust"]
        return None

    crossing = []
    edge_ids = set()
    modes = [m["id"] for m in (data.get("tour") or {}).get("modes", [])] or ["default"]
    for i, e in enumerate(data.get("edges") or []):
        eid = e.get("id", f"e{i}")
        if eid in edge_ids:
            E(f"duplicate edge id `{eid}`")
        edge_ids.add(eid)
        a, b = e.get("from"), e.get("to")
        if a not in nodes or b not in nodes:
            E(f"edge `{eid}`: unknown end {a!r} -> {b!r}")
            continue
        if a == b or a in ancestors(b) or b in ancestors(a):
            E(f"edge `{eid}`: {a} -> {b} joins a component to its own group, so it is never drawn")
        if "data" in e:
            check_data(f"edge `{eid}`", e["data"])
        # An arrow from one trust zone to another passes through a gateway (firewall, NAT, VPN,
        # ExpressRoute, an API gateway): name it in `via`.
        za, zb = trust_of(a), trust_of(b)
        if za and zb and za != zb and not e.get("via"):
            crossing.append(f"`{eid}` ({za} -> {zb})")
        if e.get("kind") and e["kind"] not in KINDS:
            E(f"edge `{eid}`: kind must be one of {sorted(KINDS)}")
        if e.get("proto") and not proto_kind(e):
            W(f"edge `{eid}`: no kind known for proto {e['proto']!r}; set kind:")
        if not e.get("proto") and not e.get("kind") and not e.get("label"):
            W(f"edge `{eid}`: no proto, kind or label, so the arrow explains nothing")
        why = str(e.get("why") or "").strip()
        if not why:
            E(f"edge `{eid}` ({a} -> {b}): needs `why`: 1-2 short sentences on when this path is used or why it exists")
        elif len(why) > 220:
            W(f"edge `{eid}`: `why` is {len(why)} chars; keep it to 1-2 short sentences (under ~220)")
        if e.get("port") is not None and not (isinstance(e["port"], int) and 0 < e["port"] < 65536):
            E(f"edge `{eid}`: port must be 1..65535")
        for k in ("packet", "reply"):
            if e.get(k) is not None:
                check_packet(e[k], f"edge `{eid}` {k}", E, W)
        if e.get("reply") is not None and e.get("oneway"):
            W(f"edge `{eid}`: has a `reply` but is `oneway`")
        for c in e.get("cards") or []:
            if c not in CARDS:
                E(f"edge `{eid}`: unknown card {c!r} (cards: {sorted(CARDS)})")
        if e.get("tone") and e["tone"] not in TONES:
            E(f"edge `{eid}`: tone must be one of {sorted(TONES)}")
        c = e.get("certs")
        if c is None:
            no_certs.append(eid)
        else:
            if isinstance(c, str):
                c = {"server": c}
            if not isinstance(c, dict) or set(c) - {"server", "client", "note", "none", "planned"}:
                E(f"edge `{eid}`: certs must be a cert id, {{server, client?, note?}} or {{none: \"why there is no TLS\"}} or {{planned: \"…\"}}")
                c = {}
            ids = [x for k in ("server", "client") for x in ([c[k]] if isinstance(c.get(k), str) else list(c.get(k) or []))]
            if c.get("none") and ids:
                E(f"edge `{eid}`: certs has both `none` and certificates")
            if not c.get("none") and not c.get("planned") and not ids and c:
                E(f"edge `{eid}`: certs needs `server` (a cert id) or `none`")
            for x in ids:
                used_certs.add(x)
                if x not in certs:
                    E(f"edge `{eid}`: unknown cert `{x}` (add it to the top-level `certs:`)")
            p = re.split(r"[\s/+.-]", str(e.get("proto") or "").upper())[0]
            if c.get("none") and (p in TLS_PROTOS or e.get("port") == 443 or e.get("tls")):
                W(f"edge `{eid}`: {e.get('proto') or 'port 443'} is TLS, but certs says none")

    if no_certs and level >= 2:
        W(f"{len(no_certs)} connection(s) without `certs` (which certificate secures the hop, or none: why): {', '.join(no_certs[:12])}{' …' if len(no_certs) > 12 else ''}")
    for cid in certs if level >= 2 else []:
        if cid not in used_certs:
            W(f"cert `{cid}` is not used by any edge")

    # Views (tabs) for cross-cutting connections.
    views = {v.get("id") for v in data.get("views") or []}
    for v in data.get("views") or []:
        if not v.get("id") or not ID_RE.match(str(v["id"])):
            E(f"view {v!r}: needs an id (lowercase, digits, - and _)")
        if not v.get("label"):
            E(f"view `{v.get('id')}`: needs a label (the tab text)")
        if v.get("icon") and v["icon"] not in ICONS:
            E(f"view `{v.get('id')}`: icon must be a built-in icon")
    only_in = {}  # component -> the views it is limited to (its own or an ancestor's)
    for nid, n in nodes.items():
        for x in [nid] + ancestors(nid):
            if nodes[x].get("views"):
                only_in[nid] = set(nodes[x]["views"])
                break
        for v in nodes[nid].get("views") or []:
            if v not in views:
                E(f"`{nid}`: views lists unknown view {v!r} (views: {sorted(views)})")
    if crossing:
        W(f"{len(crossing)} arrow(s) cross a trust boundary without `via` (the gateway, firewall, NAT, VPN or "
          f"ExpressRoute they pass through): {', '.join(crossing[:12])}{' …' if len(crossing) > 12 else ''}")
    for cid in classes:
        if cid not in used_classes:
            W(f"data class `{cid}` is not used by any component or arrow")

    # Acronyms: every one a reader might not know needs a glossary entry (code spans are skipped).
    texts = []
    for n in nodes.values():
        texts += [n.get("label"), n.get("sub"), n.get("detail")]
        f = n.get("facts") if isinstance(n.get("facts"), dict) else {}
        texts += [f.get("summary"), f.get("how"), f.get("where"), f.get("when")]
    for e in data.get("edges") or []:
        texts += [e.get("label"), e.get("why"), e.get("detail")]
    for c in classes.values():
        if isinstance(c, dict):
            texts += [c.get("label"), c.get("note")]
    if isinstance(meta, dict):
        texts += [meta.get("scope")]
    for sc in list(data.get("scenarios") or []):
        texts += [sc.get("title"), sc.get("summary")]
        for st in sc.get("steps") or []:
            if isinstance(st, dict):
                texts += [st.get("title"), st.get("action"), st.get("text"), st.get("detail")]
    known = {str(k).upper() for k in gloss} | KNOWN_ACRONYMS | {k.upper() for k in PROTO_KIND}
    seen = {}
    for x in texts:
        if not x:
            continue
        s = re.sub(r"`[^`]*`", " ", x if isinstance(x, str) else " ".join(map(str, x)))
        s = re.sub(r"https?://\S+", " ", s)
        for m in re.finditer(r"(?<![\w/.-])([A-Z][A-Z0-9]{1,6})s?(?![\w/-])", s):
            w = m.group(1)
            if sum(ch.isalpha() for ch in w) >= 2 and w.upper() not in known:
                seen[w] = seen.get(w, 0) + 1
    if seen:
        top_terms = sorted(seen, key=lambda k: -seen[k])
        W(f"{len(seen)} acronym(s) have no `glossary:` entry: {', '.join(top_terms[:20])}{' …' if len(top_terms) > 20 else ''}")
    for k in gloss:
        if not any(re.search(rf"(?<![\w-]){re.escape(str(k))}(?![\w-])", str(x)) for x in texts if x):
            W(f"glossary term `{k}` does not appear in the diagram's text")

    main_count = 0
    per_view = {v: 0 for v in views}
    for i, e in enumerate(data.get("edges") or []):
        eid = e.get("id", f"e{i}")
        vl = [e["view"]] if isinstance(e.get("view"), str) else list(e.get("view") or [])
        for v in vl:
            if v not in views:
                E(f"edge `{eid}`: view {v!r} is not defined in `views`")
            else:
                per_view[v] += 1
        if e.get("main") and not vl:
            W(f"edge `{eid}`: `main: true` only matters together with `view:`")
        if not vl or e.get("main"):
            main_count += 1
        for end in (e.get("from"), e.get("to")):
            lim = only_in.get(end)
            if lim and not (set(vl) & lim):
                E(f"edge `{eid}`: `{end}` only exists in views {sorted(lim)}, so the edge must be in one of them (view: …)")
            if lim and e.get("main"):
                E(f"edge `{eid}`: `{end}` only exists in views {sorted(lim)}, so the edge cannot be `main: true`")
        streaming = e.get("stream") if e.get("stream") is not None else proto_kind(e) in ("stream", "telemetry")
        if vl and not e.get("main") and streaming and not any(only_in.get(x) for x in (e.get("from"), e.get("to"))):
            W(f"edge `{eid}`: an always-on stream between main-view components is hidden from the main view; add `main: true` so its moving dots show")
    if main_count > 45:
        W(f"the main view has {main_count} arrows; move cross-cutting ones (logs, secrets, DNS, image pulls) into `views`")
    for v, c in per_view.items():
        if c < 2:
            W(f"view `{v}` has {c} arrow(s); a tab should reveal at least 2 to 3, or drop it")

    # Scenarios (use cases). A legacy single `tour:` counts as one scenario.
    scenarios = list(data.get("scenarios") or [])
    if data.get("tour"):
        scenarios.append({"id": "tour", "title": data["tour"].get("title", "tour"), **data["tour"]})
    if level >= 3 and not scenarios:
        E("level 3 needs at least one use case (`scenarios:`); use --level 2 for a diagram without stories")
    if level < 3 and (scenarios or data.get("map")):
        W(f"uses level-3 features (scenarios, tour or map) but is validated at level {level}")
    if level < 2 and (certs or data.get("views")):
        W(f"uses level-2 features (certs or views) but is validated at level {level}")
    seen = set()
    edge_by = {e.get("id", f"e{i}"): e for i, e in enumerate(data.get("edges") or [])}
    for sc in scenarios:
        sid = sc.get("id")
        name = f"scenario {sid!r}"
        if not sid or not ID_RE.match(str(sid)):
            E(f"{name}: needs an id (lowercase, digits, - and _)")
        if sid in seen:
            E(f"{name}: duplicate scenario id")
        seen.add(sid)
        if not sc.get("title"):
            E(f"{name}: needs a title (it is the picker button)")
        tm = sc.get("modes") or [{"id": "default"}]
        mode_ids = [m["id"] for m in tm]
        if len(tm) > 2:
            E(f"{name}: at most two modes")
        if len(tm) == 2 and not tm[1].get("label"):
            E(f"{name}: the second mode needs a label (the checkbox text)")
        steps = sc.get("steps") or []
        if not steps:
            E(f"{name}: has no steps")
        if len(steps) > 12:
            W(f"{name}: {len(steps)} steps; a use case reads best in 3 to 10 (split it into two use cases)")
        for k, st in enumerate(steps):
            tag = f"{name} step {k + 1} ({st.get('title', '?')!r})"
            if not st.get("title") or not st.get("text"):
                E(f"{tag} needs a title and text")
            if st.get("when") and st["when"] not in mode_ids:
                E(f"{tag}: when {st['when']!r} is not one of this scenario's modes {mode_ids}")
            eids = st.get("edges") or []
            for eid in eids:
                if eid not in edge_ids:
                    E(f"{tag}: unknown edge `{eid}`")
            for nid in st.get("lights") or []:
                if nid not in nodes:
                    E(f"{tag}: unknown component `{nid}`")
            # One action per step: several arrows are fine only when they happen together, i.e. they
            # share a component (fan-out from one sender or fan-in to one receiver).
            known = [edge_by[x] for x in eids if x in edge_by]
            if len(known) > 1 and not set.intersection(*[{e["from"]} for e in known]) and not set.intersection(*[{e["to"]} for e in known]):
                E(f"{tag}: its arrows ({', '.join(eids)}) neither start nor end at the same component, so it combines separate actions; split it into one step per action")
            if len(str(st.get("text", ""))) > 230:
                W(f"{tag}: text is {len(str(st['text']))} chars; keep it to 1 or 2 sentences under ~230 (longer explanations go in `detail`)")
            # The longer description shown while Details is on: 3 to 10 lines.
            if "detail" in st:
                if not isinstance(st["detail"], str) or not st["detail"].strip():
                    E(f"{tag}: `detail` must be text (Markdown: sentences, or `- ` lines for a list)")
                else:
                    lines = [x for x in st["detail"].strip().splitlines() if x.strip()]
                    words = len(st["detail"].split())
                    if len(lines) > 10 or words > 160:
                        W(f"{tag}: detail is {len(lines)} lines and {words} words; keep it to 3 to 10 short lines (under ~160 words)")
                    elif words < 20:
                        W(f"{tag}: detail is only {words} words; it should say more than `text`, or leave it out")
                    if " ".join(st["detail"].split()) == " ".join(str(st.get("text", "")).split()):
                        W(f"{tag}: detail repeats text; add what the step does and why, or leave it out")
            # Packets for the inspector, keyed by a hop this step makes (`id`, or `~id` for the reply).
            pks = st.get("packets")
            if pks is not None:
                hops = {str(r) for r in list(st.get("edges") or []) + list(st.get("path") or [])}
                if not isinstance(pks, dict):
                    E(f"{tag}: `packets` must map a hop of this step (`edge-id` or `~edge-id`) to its packet")
                else:
                    for ref, pk in pks.items():
                        if str(ref) not in hops:
                            E(f"{tag}: packets has `{ref}`, which is not a hop of this step ({', '.join(sorted(hops)) or 'none'})")
                        check_packet(pk, f"{tag} packet `{ref}`", E, W)
            # The banner line: what this step does, short.
            if not st.get("action"):
                E(f"{tag}: needs `action`, the short banner line saying what the step does (\"API ↔ database: read the order\")")
            elif len(str(st["action"])) > 90:
                W(f"{tag}: action is {len(st['action'])} chars; keep the banner line under ~90")
            if st.get("result") and st["result"] not in ("success", "done", "fail"):
                E(f"{tag}: result must be success, done or fail")
            # A path is a chain of hops: each must start where the previous one ended.
            prev = None
            for ref in st.get("path") or []:
                rev = str(ref).startswith("~")
                pid = str(ref)[1:] if rev else str(ref)
                if pid not in edge_by:
                    E(f"{tag}: path has unknown edge `{pid}`")
                    prev = None
                    continue
                e = edge_by[pid]
                start, end = (e["to"], e["from"]) if rev else (e["from"], e["to"])
                if prev and start != prev:
                    E(f"{tag}: path hop `{ref}` starts at `{start}` but the previous hop ended at `{prev}`; a path must be one continuous route")
                prev = end
        missing = [i + 1 for i, st in enumerate(steps) if isinstance(st, dict) and not st.get("detail")]
        if steps and len(missing) == len(steps):
            W(f"{name}: no step has `detail`; with the Details box the card only lists each step's hops. Give every step 3 to 10 lines")
        elif missing:
            W(f"{name}: steps {', '.join(map(str, missing))} have no `detail`; with the Details box they only list their hops. Give every step 3 to 10 lines")
        # Every request that gets a reply should show the reply travelling back (~id), and a use case
        # should end with its outcome (`result`).
        for mode in mode_ids:
            mine = [st for st in steps if not st.get("when") or st["when"] == mode]
            if mine and not mine[-1].get("result"):
                W(f"{name} ({mode}): the last step has no `result` (success / done / fail), so the outcome is not shown")
            fwd, back = [], set()
            for st in mine:
                for ref in list(st.get("edges") or []) + list(st.get("path") or []):
                    r = str(ref)
                    (back.add(r[1:]) if r.startswith("~") else fwd.append(r))
            for r in dict.fromkeys(fwd):
                e = edge_by.get(r)
                if not e or e.get("oneway"):
                    continue
                if proto_kind(e) in (None, "request", "data", "control") and r not in back:
                    W(f"{name} ({mode}): `{r}` ({e['from']} -> {e['to']}) never shows its response; add `~{r}` to a later path, or mark the edge `oneway: true` if nothing comes back")
    return errors, warns


def layout_path(path):
    """The hand placement file that belongs to a diagram YAML file: layout.yml or <stem>.layout.yml."""
    path = Path(path)
    return path.with_name("layout.yml" if path.stem == "diagram" else f"{path.stem}.layout.yml")


def num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def validate_placement(placement, data, name="layout.yml"):
    """Check a hand placement file (written by the studio) against the diagram it belongs to."""
    errors, warns = [], []
    E, W = errors.append, warns.append
    if not isinstance(placement, dict):
        return [f"{name}: must be a mapping with `containers` and/or `sizes`"], warns
    unknown = set(placement) - {"version", "containers", "sizes"}
    if unknown:
        E(f"{name}: unknown key(s) {', '.join(sorted(unknown))} (expected version, containers, sizes)")
    if placement.get("version", 1) != 1:
        E(f"{name}: `version` must be 1")
    nodes, kids = {}, {"__root": [n.get("id") for n in data.get("nodes") or [] if isinstance(n, dict)]}

    def walk(ns):
        for n in ns or []:
            if not isinstance(n, dict):
                continue
            nodes[n.get("id")] = n
            if n.get("children"):
                kids[n["id"]] = [c.get("id") for c in n["children"] if isinstance(c, dict)]
                walk(n["children"])

    walk(data.get("nodes"))
    if data.get("layout") == "auto" or data.get("map"):
        W(f"{name}: hand placement only applies to the stable layout (not `layout: auto` or a `map:`); it is ignored")
    containers = placement.get("containers") or {}
    if not isinstance(containers, dict):
        E(f"{name}: `containers` must map a container id (`__root` or a group) to its children's positions")
        containers = {}
    for cid, pins in containers.items():
        if cid not in kids:
            E(f"{name}: container `{cid}` is not `__root` or a component with children (renamed or removed?); run the studio again or delete it")
            continue
        if not isinstance(pins, dict):
            E(f"{name}: `{cid}` must map child ids to {{x, y}}")
            continue
        for kid, p in pins.items():
            if kid not in kids[cid]:
                E(f"{name}: `{kid}` is not a child of `{cid}` (moved, renamed or removed?); delete it or arrange `{cid}` again")
            elif not (isinstance(p, dict) and num(p.get("x")) and num(p.get("y"))):
                E(f"{name}: `{cid}.{kid}` needs numeric `x` and `y`")
        missing = [k for k in kids[cid] if k not in pins]
        if missing:
            W(f"{name}: `{cid}` has no position for {', '.join(missing)}; they go in a column to the right until arranged")
        node = nodes.get(cid) or {}
        if (node.get("arrange") if cid != "__root" else data.get("arrange")) == "flow" or (cid == "__root" and data.get("bands")):
            W(f"{name}: `{cid}` is arranged by hand, so its `arrange: flow` / bands no longer place it")
    sizes = placement.get("sizes") or {}
    if not isinstance(sizes, dict):
        E(f"{name}: `sizes` must map component ids to {{scale}} or {{w, h}}")
        sizes = {}
    for nid, sz in sizes.items():
        if nid not in nodes:
            E(f"{name}: size for unknown component `{nid}`")
            continue
        if not isinstance(sz, dict) or set(sz) - {"scale", "w", "h"}:
            E(f"{name}: `sizes.{nid}` takes only `scale` (any component) and `w`, `h` (a group's open frame)")
            continue
        if "scale" in sz and not (num(sz["scale"]) and 0.5 <= sz["scale"] <= 3):
            E(f"{name}: `sizes.{nid}.scale` must be a number from 0.5 to 3")
        for key in ("w", "h"):
            if key in sz and not (num(sz[key]) and sz[key] > 0):
                E(f"{name}: `sizes.{nid}.{key}` must be a positive number")
        if ("w" in sz or "h" in sz) and not nodes[nid].get("children"):
            W(f"{name}: `sizes.{nid}` has w/h but `{nid}` has no children; only an open group's frame uses them (use `scale`)")
    return errors, warns


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path")
    ap.add_argument("--level", type=int, choices=(1, 2, 3))
    ap.add_argument("--layout", help="hand placement file to check (default: layout.yml next to the diagram, if any)")
    ap.add_argument("--no-layout", action="store_true", help="don't check a hand placement file")
    a = ap.parse_args()
    path = a.path
    try:
        data = yaml.safe_load(Path(path).read_text())
    except yaml.YAMLError as err:
        print(f"ERROR not valid YAML: {str(err).splitlines()[0][:300]}")
        sys.exit(1)
    if not SRC:
        print(f"ERROR {ENGINE_JS} not found (the scripts folder must sit next to engine/)")
        sys.exit(1)
    level = a.level or detect_level(data)
    print(f"Level {level}{'' if a.level else ' (detected)'}")
    errors, warns = validate(data, path, level)
    lay = None if a.no_layout else Path(a.layout) if a.layout else layout_path(path)
    if lay and lay.is_file() and isinstance(data, dict):
        try:
            placement = yaml.safe_load(lay.read_text())
        except yaml.YAMLError as err:
            placement, _ = None, errors.append(f"{lay.name}: not valid YAML: {str(err).splitlines()[0][:200]}")
        if placement is not None:
            le, lw = validate_placement(placement, data, lay.name)
            errors += le
            warns += lw
            print(f"Hand placement: {lay}")
    elif a.layout:
        errors.append(f"layout file {a.layout} not found")
    for w in warns:
        print(f"WARN  {w}")
    for e in errors:
        print(f"ERROR {e}")
    print(f"{'FAILED' if errors else 'OK'}: {len(errors)} error(s), {len(warns)} warning(s) in {path}")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
