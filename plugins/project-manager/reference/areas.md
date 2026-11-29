# Standard areas: where work lands, and how a feature splits

Two questions decide where a request goes in `epic/`:

| Question | Answered by | In the files |
|---|---|---|
| **What is delivered?** A feature a person would name ("Jira sync", "Board view") | the **phase** | `epic/NN-slug/PHASE.md`: one phase per feature or big task |
| **Where in the repo does each piece land?** UI sidebar, backend API, database schema, CI secrets … | the **area** and **sub-area** | `component:` of each task, from the component tree in `docs/project.yaml` |
| **What is one pull request?** | the **task** | `epic/NN-slug/NNN-slug.md`, one per area the feature touches (a sub-task) |
| **When is it done?** | the **checks** | `## Done when` in the task |

So a feature is a phase, its sub-tasks are its tasks, and every task names the area it lands in. The phase list
follows the product; the areas are the same in every repo.

## The catalogue

`<PLUGIN>/templates/areas.yaml` holds the standard list: 10 areas, each with its sub-areas, a hint and the words that
point to it. In short:

| Area | Sub-areas |
|---|---|
| `ui` UI | `ui-shell` shell and navigation, `ui-sidebar` sidebar, `ui-main` main view (center console), `ui-tabs` tabs, `ui-panels` panels and dialogs, `ui-forms` forms and wizards, `ui-data-views` lists, tables and charts, `ui-settings` settings and admin, `ui-mobile` phone and PWA, `ui-design-system` design system and accessibility, `ui-state` client state and API calls |
| `backend` Backend | `backend-api` APIs, `backend-processing` request processing, `backend-jobs` jobs and workers, `backend-integrations` integrations, `backend-auth` authentication and authorization, `backend-realtime` live updates, `backend-config` configuration |
| `ai` AI and agents | `ai-agents` agents and stages, `ai-prompts` prompts and context, `ai-tools` tools and MCP, `ai-guardrails` guardrails, `ai-evals` evaluations, `ai-models` models and gateway |
| `data` Data and storage | `data-schema` schema, `data-migrations` migrations, `data-indexing` indexing and queries, `data-storage` files, cache and object storage, `data-lifecycle` retention, backup and restore |
| `cicd` CI/CD | `cicd-workflows` workflows, `cicd-checks` checks and gates, `cicd-build` build and artifacts, `cicd-secrets` secrets and identities, `cicd-release` versioning and release, `cicd-deploy` deploy and promotion |
| `infra` Infrastructure | `infra-runtime` runtime and clusters, `infra-network` network, DNS and TLS, `infra-iac` infrastructure as code, `infra-secrets` runtime secrets, `infra-environments` environments and config |
| `security` Security | `security-policies` policies, `security-supply-chain` supply chain and vulnerabilities, `security-threats` threat model and input safety |
| `observability` Observability | `obs-logs` logs, `obs-metrics` metrics and dashboards, `obs-traces` traces, `obs-alerts` alerts and SLOs |
| `quality` Quality | `quality-unit` unit and integration tests, `quality-e2e` end-to-end tests, `quality-performance` performance and load |
| `docs` Docs | `docs-guides` README and guides, `docs-decisions` architecture and decisions, `docs-runbooks` runbooks, `docs-api` API reference |

It is a template: each repo keeps only what it has, and may add sub-areas of its own.

## In `docs/project.yaml`

The areas are components; nothing new in the schema:

```yaml
components:
  - {id: ui, name: UI, path: frontend}
  - {id: ui-sidebar, name: "UI - sidebar", parent: ui, path: frontend/src/components/Sidebar.tsx}
  - {id: ui-tabs, name: "UI - tabs", parent: ui}
  - {id: backend, name: Backend, path: backend}
  - {id: backend-api, name: "Backend - APIs", parent: backend, path: backend/app/api}
  - {id: sources, name: Job sources, parent: backend, path: backend/app/sources}   # a domain component
  - {id: data, name: Data and storage}
  - {id: data-schema, name: "Database - schema", parent: data, path: supabase/migrations}
  - {id: cicd, name: CI/CD, path: .github/workflows}
  - {id: cicd-secrets, name: "CI/CD - secrets and identities", parent: cicd}
```

Rules:

- **Level 1 is the area, level 2 the sub-area or a domain component, level 3 a domain component under a sub-area.**
  portfolio-map allows three levels, so this is the deepest the tree goes.
- **Only what exists.** A sub-area goes in when the repo has code for it or a task for it. An area with no sub-areas
  yet is fine.
- **Domain components stay.** A repo's own parts (job sources, pattern packs, a cluster) keep their ids and get the
  area as `parent`. Never rename an existing component id: tasks name it.
- **`path`** is the main folder or file, so a request that names a file finds its component.
- **A task names the most specific component** that fits: `ui-sidebar`, not `ui`. A task that touches two areas is
  usually two tasks; when it really is one PR, name the area where most of the change is and add the other as a label
  (`labels: [area-backend-api]`).

## How a feature splits

A feature (a phase) usually gets one task per area it touches, in the order of `feature_template` in
`areas.yaml`: schema → API → processing and jobs → AI → UI → CI/CD → infra → observability → docs. Only the steps
that apply. Tests ride with each task, not as a task of their own. A small feature that is one PR is one task in an
existing phase.

Example: *"Show failed Jira syncs in a sidebar with a retry button"* in portfolio-map:

| Task | Component |
|---|---|
| 041 Keep the last sync error per issue | `data-schema` (or `data-storage` for the pod's state file) |
| 042 `GET /api/jira/failures` and `POST …/retry` | `backend-api` |
| 043 Retry a failed sync once with backoff | `backend-integrations` |
| 044 Failed syncs in the board's sidebar, with Retry | `ui-sidebar` |
| 045 Alert when failures stay above 5 for an hour | `obs-alerts` |

## Classifying a request (place)

1. Look for a named file or folder: the component whose `path` contains it.
2. Else match the request's words against the `signals` of each sub-area in `areas.yaml` and against the repo's
   component names; take the best match per part of the request.
3. One area → one task. Several areas → a phase (new, or the feature's existing one) with one task per area.
4. The area isn't in the repo's `docs/project.yaml` yet → add the sub-area component in the same commit as the
   task (and the area when missing).

## Checked against the onboarded repos (2026-11-29)

The 13 onboarded repos have 109 components, all named per repo (`infra`, `deploy`, `pipeline` and `ci` mean the same
thing in different repos), and no sub-areas. Every component, and every feature of four of them (portfolio-map 32, job-hunter-agent 33,
platform-wardens 31, homelab-gitops 28), fits one area:

| Repo components | Area |
|---|---|
| `ui`, `console` | `ui` |
| `api`, `backend`, `router`, `ingress`, `framework`, `cli`, `worker`, `workflow`, `pipeline` (job-hunter), `sources`, `auto-apply` | `backend` (`backend-api`, `backend-jobs`, `backend-integrations`, or a domain component under `backend`) |
| `agents`, `agent-workflow`, `stages`, `correlate`, `core`, `chat-stage`, `packs`, `tools`, `mcp-guard`, `safety`, `policies` (wardens agents), `evals` | `ai` |
| `data` | `data` |
| `infra`, `deploy`, `ci`, `pipeline` (infra-azure), `ci-tools`, `agent-template` | `cicd` (`cicd-build`, `cicd-workflows`) or `infra` |
| `cluster-*`, `bootstrap`, `subscriptions`, stacks, `*-modules`, `runtime-config`, `configmap-chart` | `infra` |
| `policies` (gitops), `policy-gates`, `approval-gate`, `mcp-grants` | `security` |
| `dashboards-alerts` | `observability` |
| `docs`, `adr`, `landing-zone-docs` | `docs` |
| `contracts`, `manifest`, `schema`, `deploy-config`, `agent-registry` | `backend-config` or `docs-api` (a contract is a reference) |

UI work in portfolio-map shows the need for sub-areas: of its 17 UI features, 5 change the sidebar or a side panel,
6 add a tab or view (Ideas, Roadmap, Issues, Insights, Operations, Terminals), 2 the main view (mind map, board),
2 a form (the Add feature wizard, the coding tool selector), 1 a chat panel and 1 the phone layout, and today all of
them sit on one `ui` component.
