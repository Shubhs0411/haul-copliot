# Haul Copilot

Multi-agent transportation compliance intelligence for FMCSA, DOT, CSA, and CFR workflows.

## What This Project Delivers

Haul Copilot turns high-stakes compliance questions into evidence-backed recommendations with citations, traceability, and human approval controls where needed.

Core outcome:
- Not just question answering.
- A decision-support system with provenance, specialist routing, evaluation, and auditability.

## Architecture (All Stages)

### Stage 1: System of Understanding

Purpose:
- Convert regulations, inspections, and operational documents into searchable, typed evidence.

What is implemented:
- Text/PDF/image/audio-transcript ingestion.
- Semantic retrieval via ChromaDB.
- Knowledge graph context for carriers, drivers, violations, regulations.
- Source provenance typing via source_type:
  - regulation
  - guidance
  - policy
  - inspection

### Stage 2: System of Velocity

Purpose:
- Route each query to the right specialist and produce actionable output quickly.

What is implemented:
- LangGraph orchestrator with specialist agents.
- Router -> specialist -> synthesizer flow.
- API-first runtime via FastAPI.
- Async ingestion jobs for heavier ingestion workloads.
- HITL interrupt/resume flow with checkpointed thread state (SQLite-persisted when configured).
- API-key and JWT auth with per-route scopes.
- MCP server exposing compliance tools to agent clients.

### Stage 3: System of Continuous Improvement

Purpose:
- Make quality measurable and improve behavior safely over time.

What is implemented:
- Agent tracing to JSONL.
- Node-level orchestration timeline metadata.
- Eval harness with 29 cases across major compliance categories.
- Evaluator-optimizer endpoint for response quality rewrite pass.
- DQF auditor module for rule-linked missing/stale checks and next steps.

## Precise System Figure

```mermaid
flowchart LR
    U[User Query] --> R[Router]
    R -->|carrier_vetting| CV[Carrier Vetting Agent]
    R -->|driver_qualification| DQ[Driver Qualification Agent]
    R -->|csa_scoring| CSA[CSA Scoring Agent]
    R -->|regulation_lookup/risk/multi_domain| CO[Compliance Oracle Agent]

    CV --> AG[Approval Gate: HITL when required]
    DQ --> AG
    CSA --> AG
    CO --> AG

    AG --> S[Synthesizer]
    S --> O[Final Response + Citations]

    O --> T[Trace + Node Timeline]
    O --> E[Eval Harness / Optimizer]
    O --> API[FastAPI Endpoints]
```

## Project Structure

```text
on-moving-things/
├── README.md
├── pyproject.toml
├── data/
│   ├── regulations/
│   └── mock/
├── demo/
│   ├── cli.py
│   └── project_demo.sh
├── evals/
│   ├── test_unit.py
│   └── results/
└── src/
    ├── agents/
    ├── api/
    │   ├── main.py
    │   └── ingest_jobs.py
    ├── compliance/
    │   ├── __init__.py
    │   └── dqf.py
    ├── eval/
    ├── graph/
    │   └── orchestrator.py
    ├── knowledge/
    │   └── ingester.py
    ├── models/
    └── observability/
        └── tracer.py
```

## Installation

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# set GOOGLE_API_KEY in .env
```

## UI Setup and Run

```bash
source .venv/bin/activate
uvicorn src.api.main:app --reload
```

UI endpoints:
- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc

## One-Command Capability Demo

```bash
source .venv/bin/activate
./demo/project_demo.sh
```

This runs:
- LangGraph architecture export.
- HITL start/resume flow.
- DQF audit endpoint.
- Async ingest job.
- Quick eval sample.

## API Surface (Key Endpoints)

Compliance and orchestration:
- POST /v1/compliance/query
- POST /v1/compliance/query/optimized
- POST /v1/compliance/query/hitl
- POST /v1/compliance/query/hitl/{thread_id}/resume
- GET /v1/compliance/query/hitl/{thread_id}

Observability and graph:
- GET /v1/observability/stats
- GET /v1/observability/traces
- GET /v1/observability/traces/{trace_id}
- GET /v1/graph/architecture
- GET /v1/graph/carrier/{dot_number}
- GET /v1/graph/driver/{license_number}

Ingestion:
- POST /v1/ingest/text
- POST /v1/ingest/pdf
- POST /v1/ingest/image
- POST /v1/ingest/audio
- POST /v1/ingest/inspection
- POST /v1/ingest/jobs
- GET /v1/ingest/jobs/{job_id}
- GET /v1/ingest/jobs

Compliance ops:
- POST /v1/dqf/audit
- POST /v1/eval/run
- GET /v1/eval/cases

## Demo Queries (All Possibilities)

### A) Core Compliance Query

```bash
curl -s -X POST http://localhost:8000/v1/compliance/query \
  -H "Content-Type: application/json" \
  -d '{"query":"Run a full safety check on DOT 2345678"}'
```

### B) Optimized Evaluator Pass

```bash
curl -s -X POST http://localhost:8000/v1/compliance/query/optimized \
  -H "Content-Type: application/json" \
  -d '{"query":"Assess DOT 2345678 for high-value hazmat load risk"}'
```

### C) HITL Interrupt and Resume

```bash
curl -s -X POST http://localhost:8000/v1/compliance/query/hitl \
  -H "Content-Type: application/json" \
  -d '{"query":"Should we approve DOT 2345678 for hazmat today?"}'

curl -s -X POST http://localhost:8000/v1/compliance/query/hitl/<THREAD_ID>/resume \
  -H "Content-Type: application/json" \
  -d '{"approved": true, "reviewer_note": "Approved after manual review"}'

curl -s http://localhost:8000/v1/compliance/query/hitl/<THREAD_ID>
```

### D) DQF Auditor

```bash
curl -s -X POST http://localhost:8000/v1/dqf/audit \
  -H "Content-Type: application/json" \
  -d '{
    "packet": {
      "employment_application": true,
      "mvr_initial": false,
      "mvr_annual_review_date": "2024-01-10",
      "medical_certificate_expiration": "2025-01-05",
      "road_test_or_cdl_copy": true,
      "clearinghouse_preemployment_query": false
    }
  }'
```

### E) Multimodal Ingestion

```bash
# text
curl -s -X POST "http://localhost:8000/v1/ingest/text?text=49%20CFR%20395.3(a)(1)%20driving%20limit&title=HOS%20Rule&source_type=regulation"

# pdf
curl -s -X POST "http://localhost:8000/v1/ingest/pdf?path=/absolute/path/to/file.pdf&category=REGULATION&source_type=regulation"

# image
curl -s -X POST "http://localhost:8000/v1/ingest/image?path=/absolute/path/to/scan.png&category=INSPECTION&source_type=inspection"

# audio transcript
curl -s -X POST "http://localhost:8000/v1/ingest/audio?transcript=Driver%20call%20notes%20about%20HOS&title=Call%20Transcript&source_type=guidance"
```

### F) Async Ingestion Jobs

```bash
curl -s -X POST "http://localhost:8000/v1/ingest/jobs?modality=text&source=49%20CFR%20391.23%20MVR%20requirement&category=REGULATION"
curl -s "http://localhost:8000/v1/ingest/jobs/<JOB_ID>"
curl -s "http://localhost:8000/v1/ingest/jobs?n=10"
```

### G) Architecture + Trace Introspection

```bash
curl -s http://localhost:8000/v1/graph/architecture
curl -s http://localhost:8000/v1/observability/stats
curl -s http://localhost:8000/v1/observability/traces
curl -s http://localhost:8000/v1/observability/traces/<TRACE_ID>
```

## Why This Architecture Works

- It distinguishes evidence type and provenance, not just embeddings.
- It keeps sensitive decisions human-controlled via checkpointed HITL.
- It is modular enough to evolve quickly without rewriting the stack.
- It has measurable feedback loops via traces, timelines, and evals.

## Human Approval (HITL)

Carrier vetting, driver qualification and multi-domain answers pause for a reviewer:

`router -> specialist -> approval_gate -> synthesizer | halted`

- The gate sits after the specialist, so the reviewer approves the actual draft recommendation (returned as `draft_recommendation` in the interrupt payload).
- Resuming replays only the gate; the specialist's LLM work is checkpointed and not repeated.
- Set `HITL_CHECKPOINT_DB` to persist paused reviews in SQLite so they survive restarts (`pip install -e ".[persist]"`). Without it, state is in memory.
- The reviewer's identity is recorded in `metadata.human_review.decision_payload.reviewer`.

## Authentication and Least Privilege

All routes except `/health` and the docs require credentials. See `src/api/auth.py`.

| Credential | How to send | Scopes |
|---|---|---|
| Service API key (`HAUL_API_KEYS`) | `X-API-Key` header | `query`, `ingest`, `eval` |
| Reviewer API key (`HAUL_REVIEWER_API_KEYS`) | `X-API-Key` header | `query`, `hitl:approve` |
| JWT, HS256 (`JWT_SECRET`) | `Authorization: Bearer <token>` | from the token's `scope` claim |

- Approving a held recommendation needs `hitl:approve`, which service keys don't have, so an automated caller can't approve its own output.
- With no credentials configured, protected routes fail closed (401).
- `AUTH_PUBLIC_READ=true` opens only `query` routes (used by the public demo UI); ingest, eval runs and approvals still need credentials.
- `AUTH_DISABLED=true` is for local development only.
- File ingestion (`/v1/ingest/pdf`, `/v1/ingest/image`, jobs) is limited to `INGEST_ALLOWED_DIR` (default `./data`).

```bash
curl -s -X POST http://localhost:8000/v1/compliance/query/hitl/<THREAD_ID>/resume \
  -H "X-API-Key: $REVIEWER_KEY" -H "Content-Type: application/json" \
  -d '{"approved": true, "reviewer_note": "Checked insurance on SAFER"}'
```

## MCP Server

`src/mcp_server.py` exposes the system to MCP clients (Claude Code, Claude Desktop, custom agents) over stdio.

```bash
pip install -e ".[mcp,persist]"
claude mcp add haul-copilot -- python -m src.mcp_server
```

| Tool | What it does |
|---|---|
| `compliance_query` | Runs the HITL graph; sensitive answers return `waiting_for_human` with a draft and `thread_id` |
| `review_status` | Pending, rejected or released for a `thread_id` |
| `search_regulations` | Semantic search over indexed regulations |
| `audit_driver_qualification_file` | DQF packet audit under 49 CFR 391 |
| `carrier_violation_history` | Knowledge-graph violation history for a DOT number |

Resource: `regulation://{name}` (for example `regulation://fmcsa_hos`).

There is deliberately no approve tool: approvals go through the API with the `hitl:approve` scope. Point the API and MCP server at the same `HITL_CHECKPOINT_DB` so a review started from an agent can be approved by a person.

## Deployment

- **Render** (`render.yaml`): public demo with `AUTH_PUBLIC_READ=true`. Set the key secrets in the dashboard. Note that Render's free plan has ephemeral disk, so paused reviews persist across restarts only with a persistent disk.
- **OpenShift** (`deploy/`):
  - `Containerfile`: non-root image compatible with the restricted SCC.
  - `deploy/openshift/`: Deployment, Service, TLS Route and PVC (Kustomize).
  - `deploy/tekton/pipeline.yaml`: OpenShift Pipelines CI that clones, runs unit tests, builds with buildah, and commits the new image tag.
  - `deploy/argocd/application.yaml`: OpenShift GitOps (Argo CD) syncs `deploy/openshift` with auto-prune and self-heal.

```bash
oc new-project haul-copilot
oc create secret generic haul-copilot-secrets --from-literal=GOOGLE_API_KEY=... \
  --from-literal=HAUL_API_KEYS=... --from-literal=HAUL_REVIEWER_API_KEYS=... --from-literal=JWT_SECRET=...
oc apply -f deploy/tekton/pipeline.yaml
oc apply -f deploy/argocd/application.yaml
oc create -f deploy/tekton/pipelinerun.yaml
```

## CI

`.github/workflows/eval-gate.yml` runs unit tests on every push and PR, and on `main` runs the live eval harness against Gemini (needs the `GOOGLE_API_KEY` repo secret; the job fails if it's missing instead of silently skipping).

## Test

```bash
source .venv/bin/activate
python -m pytest evals -q -m "not integration"
```
