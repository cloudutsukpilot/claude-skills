# Level 1 rules: structure

Every diagram, at every level, follows these rules. Levels 2 and 3 add to them; they never relax them.

## The source of truth

Facts come from the user, their docs, their code or their running systems: names, ports, hostnames,
schedules. Never invent one. When a fact is missing, ask the user (see "Intake" in the skill) or leave
the optional key out. For something that doesn't exist yet, set `status: planned` and say "Planned:".

## 1. Model the system as a tree

Think C4. **Level 0** is the system in its context: the people, the system itself and the external
systems it talks to, about 3 to 9 components. Each level below opens one more layer: clusters or
containers → areas → services → components.

- **Group by where it is hosted, always.** Every component sits inside the group for the place it
  runs, nested the way hosting nests, and only then by **purpose** (frontend, data, model serving):
  - **Cloud provider** (or subscription, region): `Microsoft Azure`, `AWS`, `Google Cloud`. Its managed
    services go in a group inside it (`Azure services`, then `AI services`, `Fax Intake data` …), and so
    do its identity service and its clusters: AKS is an Azure service, so the cluster sits inside Azure.
  - **Cluster** (named after the cluster): a `Control plane and add-ons` group (API server, autoscaler,
    CSI drivers, ingress controller) and **one group per namespace** holding that namespace's
    workloads. A Helm release that lives in one namespace goes in that namespace's group.
  - **Pod**: what runs in the same pod or container stays inside that pod's group, labelled as code or
    a container, never drawn as a pod of its own.
  - **SaaS vendor**: one group per vendor (`GitHub` for the repo and Actions, `JFrog` for Artifactory,
    `Datadog` …), even when it holds a single component, so the reader sees what runs outside the cloud.
  - **On-prem network or data centre**: its own group (`Corporate network`).
  - Only **people** (and their devices) stand on their own at the top level. `validate.py` warns about
    any other top-level component that is not a group. Process maps (`arrange: flow`, bands) are exempt.

  A group with 2 to 7 children reads best (a SaaS vendor with one component is the exception). If a
  level would show more than about 45 components, add an intermediate group.
- `arrange: flow` (top level, or on one group) lays components out like a flowchart page: in the
  order they are written, left to right in rows of `cols`, rows top to bottom, every row top-aligned.
  The top level defaults to one row; a group to rows of up to 4. An opened group grows right and down
  from its closed box, pushing the rest of its row right and the rows below down. Use it for process
  maps and step-by-step flows, where reading order matters more than arrow length. The default
  (`layered`) places components by their arrows (ELK).
- **Bands for hubs** (with `arrange: flow`). A component that many others point at (a ticket queue,
  an outcome, "move to the next item") drawn in the middle of the main row pulls every arrow into one
  knot. Lay the diagram out like a swimlane chart instead: list horizontal `bands:` on the top level
  (`{id, label, main?}`, top to bottom) and give each component a `band:`. The main band holds the main
  path in rows; every other band is one row, its components in the order written, each slid under the
  components it connects to, so arrows run straight down between bands. Labelled top-level bands are
  drawn as swimlanes with a header column. A good split: **Main path** (the happy path), then
  **Checks and follow-up** (side work that returns to the main path), then **Outcomes** (where flows
  end). Order each band so components that link to each other sit next to each other. Without any
  `band:`, components that receive arrows from 3 or more siblings and lead to at most one move to a
  band of their own below the main path automatically (`hubs: false` turns that off).
- `direction: down` on a group stacks its children top to bottom. Use it when a group would otherwise
  be a very wide row (for example a host with 6 or more clusters).
- Name the levels: `levels: [Context, Containers, Components]` (one name per level, Level 0 first).
- `level:` is the level every load opens at. Keep the default, 1, unless the user asks for another.
- `id`: lowercase letters, digits, `-` and `_`. Keep `label` under about 28 characters; put the rest
  in `sub` (a second line) or in the facts.

## 1a. Shape: a rectangle, not a strip

Every level, and above all the deepest one with every group open, should read as a rectangle: drawn
width ÷ height between **0.5 and 2.0** (a 16:9 screen is 1.78). `preview.cjs` measures it at every level
and fails outside that range from level 1 (or the start level) down; level 0 only gets a note. Plan the
shape in the model, before the first build:

- **Place groups by their open size, not their closed size.** Closed, every group is one small box, so a
  row of them looks fine at level 1. Each one grows around its center when it opens, and siblings in a
  row add their **widths**, siblings in a column add their **heights**. Before writing a container,
  estimate how wide and tall each child group gets with its children open.
- **Stack the big sibling groups.** When two or more children of one container open into large boxes
  (two namespaces in a cluster, two regions, two data stores with many children), give the container
  `direction: down` so they sit one below the other. Example: a cluster with a *PF1 Backstage*
  namespace and a *fax-intake* namespace side by side made the open diagram about 3.5 times as wide as
  it was tall, and pushed the cloud services far from the people box on the left. Stacked (plus the
  two steps below), the cloud services sit right next to the cluster and the diagram is about 1.3 to 1.
- **Wrap a long top row.** When the top level is more than about four components in one row, set
  `wrap: true` (with `aspect: 1.6`, the target ratio) at the top: ELK breaks the row into rows and still
  places components by their arrows. Don't set top-level `arrange: flow` just to wrap: it switches every
  group to rows as well, unless each group says `arrange: layered`.
- **Grid a fan-out.** A group whose children are one source and three or more siblings it feeds (a
  runtime and its parts, a gateway and its services) lays out as one long row; give it
  `arrange: flow` and `cols: 2` (or 3) so it opens as a block.
- **Check it, then adjust.** Build, run the preview, and read each level's `shape … width ÷ height`
  line. Too wide: stack more siblings or wrap the top. Too tall (below 0.5): put stacked groups back
  side by side, or raise `cols`. Change one container at a time and measure again.

## 2. Facts on every component

**Every component has `status` and `facts`, leaves and groups alike.** The side panel shows them by
importance: the name with a status badge, `where` and `when` as chips, the lead sentence, "How it
works", link buttons, then the API.

```yaml
- id: api
  label: Orders API
  icon: api
  status: built                 # built | planned | deferred | external; planned/deferred may add `phase: 2`
  facts:
    summary: "Owns carts and orders, and takes payments."
    how: "A REST API on Kubernetes; reads and writes PostgreSQL, caches sessions in Redis."
    where: "cluster `prod` · ns `shop`"
    when: "always on"
    url: {Swagger: https://api.example.com/docs}
    api: "`api.shop.svc:8080`"
```

| Key | Shows as | Rules |
|---|---|---|
| `status` (+ `phase`) | Badge next to the name | `built`, `planned`, `deferred` (amber on the canvas) or `external` (someone else's service). `phase` only with planned or deferred |
| `summary` | Lead sentence | Required. What it is **and** why it's here, one sentence, under ~200 characters. Don't restate the name |
| `how` | "How it works" | Required. Mechanism, protocol, auth, what it owns; 1 or 2 sentences, under ~280 characters |
| `where` | Chip | Optional, under ~60 characters: cluster · namespace, host:port, region. Leave it out when the group already says it |
| `when` | Chip | Optional, under ~60 characters: "always on", "every 6 h", "on deploy" |
| `url` | Link buttons | What a person opens: a map of button label to address (`{Console: https://…}`) or a bare address |
| `api` | Lines with Copy | What a program calls: a string or a list of Markdown; a single `code` span gets a Copy button |

Give at least one of `url` and `api`. A component without an address of its own says what reaches it
instead ("None of its own: `kubectl` against the cluster API"). Leave out an optional fact rather
than pad it. A group's facts describe the group (groups open their panel with the ⓘ button).

- `detail`: optional extra notes under the facts (numbers, caveats, 1 to 4 sentences, Markdown). Don't
  repeat the facts.
- `config`: `{title, lang, code}`, only when the user or the repo gives the real snippet; copy it
  exactly and say where it comes from in `title`.

## 3. Icons and colours

- `icon`: a built-in name (`validate.py` lists them when one is wrong): api, balancer, bell, bolt,
  browser, bucket, cert, chart, check, clock, cloud, cluster, code, container, cpu, cross, database,
  file, firewall, function, gear, git, globe, key, laptop, lock, mail, message, package, phone, queue,
  rocket, router, search, server, shield, terminal, user, users.
- A real logo: `si:<slug>` (a [Simple Icons](https://simpleicons.org) slug such as `si:kubernetes`,
  `si:postgresql`), or a file path relative to the YAML (`logos/acme.svg`, inlined at build time), or
  an https address.
- Colours: explicit `color` (blue, sky, teal, green, lime, amber, orange, red, rose, pink, violet,
  indigo, slate or `#RRGGBB`), else `tone` (ok, warn, fail), else the icon's role, else one per
  top-level component. `accent` and `accent2` at the top level colour the focus and the tour pointer.

## 4. Connect the deepest components

Write each arrow between the **deepest** components that really talk to each other. When a group is
collapsed the engine redraws the arrow to the group and merges parallel arrows (`HTTPS ×3`,
`2 links`), so one data set serves every level.

- **`why` on every arrow (required):** 1 or 2 short sentences, under ~220 characters, saying **when
  this path is used or why it exists**, from the reader's point of view. Start with the trigger
  (`Used when…`, `Every 6 hours…`, `Always on:`, `On a cache miss…`, `Planned:`), then the purpose.
- **Protocol and port** on every arrow between systems: `proto: PostgreSQL, port: 5432`. Use the
  source's values, else the product's default port ([protocols-ports.md](protocols-ports.md)).
- **Kind and colour** come from `proto`. Set `kind:` (request, stream, event, data, telemetry,
  control) when there is no protocol or it is unusual.
- **Movement:** streams and telemetry get continuous moving dots (`stream: true/false` overrides);
  WebSocket moves both ways (`both: true` for other duplex links).
- `label` is a short verb or note (`sync`, `every 6 h`). `detail` is an extra technical note shown in
  the arrow's card and panel. Quote flow-map values that contain a comma
  (`label: "metrics, logs, traces"`).
- `oneway: true` on fire-and-forget arrows (a commit, a notification, a queued event).

At level 1 the arrow panel already shows the protocol exchange it can infer from `proto` (TCP → TLS →
HTTP and so on). Level 2 adds the certificates, explicit cards and view tabs.
