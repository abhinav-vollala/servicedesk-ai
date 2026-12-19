# Architecture

ServiceDesk AI is a local-first IT support desk: employees report problems or ask the AI assistant, agents work a
queue with AI help, and a rule-based workflow engine routes tickets and watches SLAs. **Everything runs on one machine.
There is no cloud service, no paid API, no email or SMS, and no IBM product is called** (see "What this is not" below).

## System context

```mermaid
flowchart LR
    subgraph Browser
        UI["React 19 + Vite + Tailwind<br/>role-based pages"]
    end
    subgraph "FastAPI process (one machine)"
        API["REST API<br/>JWT auth, role checks"]
        WF["Workflow engine<br/>+ 60 s scheduler thread"]
        AI["Local AI stack<br/>classifier, retrieval,<br/>extractive answers, triage"]
    end
    DB[("SQLite<br/>tickets, users, runs,<br/>KB chunks + vectors")]
    FS[["Upload folder<br/>PDF / TXT files"]]
    EMB["Embedder<br/>BGE-small (fastembed, local)<br/>or hashing fallback"]

    UI -- "HTTPS/JSON, Bearer token" --> API
    API --> DB
    API --> FS
    API --> AI
    AI --> EMB
    AI --> DB
    WF --> DB
    API -- "after commit" --> WF
```

In development the browser talks to Vite on port 5173, which proxies `/api` to FastAPI on port 8000.

## Backend layout

| Package | Responsibility |
|---|---|
| `app/routers/` | HTTP only: validate input, check the caller's role, call a service, shape the response. |
| `app/deps.py`, `app/security.py` | Who is calling (JWT, bcrypt) and `require_roles(...)`. |
| `app/models.py`, `app/schemas.py` | SQLAlchemy tables and Pydantic request/response models. |
| `app/ai/` | Extraction, chunking, embedders, vector store, retrieval and extractive answers (`rag.py`, `generation.py`), the keyword classifier, agent assist (summary, triage, similar resolved tickets with personal details redacted). Behind interfaces so another provider could be added later. |
| `app/workflow/` | Engine, steps, SLA clock, routing rules, approvals, notifications, scheduler. |
| `app/migrations.py` | Adds missing columns to an existing SQLite file at startup (no data is dropped). |
| `eval/` | Repeatable evaluation of retrieval, answers and classification, with separate development and held-out sets. |

## What happens when an employee creates a ticket

```mermaid
sequenceDiagram
    actor E as Employee
    participant API as FastAPI
    participant DB as SQLite
    participant W as Workflow engine
    actor A as Agent
    E->>API: POST /api/tickets
    API->>DB: insert ticket, commit
    API-->>E: 201 Created (the ticket exists no matter what follows)
    API->>W: trigger intake (errors are caught and recorded)
    W->>DB: run row with UNIQUE idempotency key
    loop classify, prioritise, set SLA, route, notify
        W->>DB: step changes + audit event in ONE transaction
    end
    Note over W,DB: Fields a person set are never overwritten
    W->>DB: notifications (ticket number and title only)
    A->>API: GET /api/tickets/{id}
    API-->>A: ticket + SLA state + automation history
```

## Workflow runs

A run is a fixed list of named steps. The audit rows stored under the run id are the checkpoint, so re-executing a
run skips finished steps and repeats nothing.

```mermaid
stateDiagram-v2
    [*] --> running: start (UNIQUE idempotency key)
    running --> succeeded: all steps done
    running --> failed: a step raised (rolled back, recorded)
    running --> awaiting_approval: Critical escalation or reassignment
    failed --> running: automatic retry at 60 / 120 / 240 s
    failed --> running: admin presses Retry (after 3 attempts)
    running --> running: no heartbeat for 2 min, recovered by the scheduler
    awaiting_approval --> running: admin approves
    awaiting_approval --> cancelled: admin rejects, or 48 h pass
    succeeded --> [*]
    cancelled --> [*]
```

Duplicate protection comes from the database, not from timing: a unique key on the run, compare-and-set `UPDATE ... WHERE status = ...`
(checked with `rowcount`) for every claim and approval decision, and unique constraints on approvals and notifications.
Details and limits: [WORKFLOW_AUTOMATION.md](WORKFLOW_AUTOMATION.md).

## Knowledge-base question answering (RAG, no language model)

```mermaid
flowchart TB
    subgraph Ingest["Upload (admin)"]
        U[PDF or TXT] --> X[Extract text per page]
        X --> C[Split into section-sized passages]
        C --> V[Embed each passage]
        V --> S[("SQLite: text + vector BLOB<br/>audience: all or staff")]
    end
    subgraph Ask["Question (any signed-in user)"]
        Q[Question] --> QE[Embed]
        QE --> K["Cosine top-k<br/>(only passages the caller may see)"]
        K --> G1{"Similarity gate"}
        G1 -- below --> R[Refuse: not enough information]
        G1 -- ok --> G2{"Question-term coverage gate"}
        G2 -- low --> R
        G2 -- ok --> A["Answer = verbatim passage<br/>+ citation (document, page)"]
        A --> VER[Verify each citation matches stored text]
    end
    S --> K
```

Answers are **extractive** (quoted from the documents), so the system cannot invent a fact. The price is that it can
only answer questions whose answer is stated in a document, and it can be fooled by a question on the same topic as a
document that does not actually contain the answer. The held-out evaluation measures exactly that:
[EVALUATION.md](EVALUATION.md).

## Data model

Generated from the SQLAlchemy models by `python -m tools.er_diagram --compact` (only keys and a few identifying columns are shown).
A test fails if this diagram is out of date.

```mermaid
erDiagram
    conversations ||--o{ messages : "conversation_id"
    conversations ||--o{ tickets : "conversation_id"
    kb_documents ||--o{ kb_chunks : "document_id"
    tickets ||--o{ ai_suggestions : "ticket_id"
    tickets ||--o{ approvals : "ticket_id"
    tickets ||--o{ notifications : "ticket_id"
    tickets ||--o{ ticket_comments : "ticket_id"
    tickets ||--o{ ticket_embeddings : "ticket_id"
    tickets ||--o{ workflow_events : "ticket_id"
    tickets ||--o{ workflow_runs : "ticket_id"
    users ||--o{ ai_suggestions : "reviewed_by"
    users ||--o{ approvals : "decided_by"
    users ||--o{ conversations : "user_id"
    users ||--o{ kb_documents : "uploaded_by"
    users ||--o{ notifications : "user_id"
    users ||--o{ ticket_comments : "author_id"
    users ||--o{ tickets : "assignee_id"
    users ||--o{ tickets : "requester_id"
    automation_rules {
        int id PK
        string name
    }
    integration_settings {
        int id PK
        string key UK
    }
    sla_policies {
        int id PK
        string priority UK
    }
    users {
        int id PK
        string email UK
        string role
    }
    conversations {
        int id PK
        int user_id FK
        string status
    }
    kb_documents {
        int id PK
        int uploaded_by FK
        string status
    }
    kb_chunks {
        int id PK
        int document_id FK
    }
    messages {
        int id PK
        int conversation_id FK
    }
    tickets {
        int id PK
        string ticket_number UK
        int requester_id FK
        int assignee_id FK
        int conversation_id FK,UK
        string title
        string priority
        string status
    }
    ai_suggestions {
        int id PK
        int ticket_id FK
        string status
        int reviewed_by FK
    }
    approvals {
        int id PK
        int ticket_id FK
        string status
        int decided_by FK
    }
    notifications {
        int id PK
        int user_id FK
        int ticket_id FK
    }
    ticket_comments {
        int id PK
        int ticket_id FK
        int author_id FK
    }
    ticket_embeddings {
        int id PK
        int ticket_id FK,UK
    }
    workflow_events {
        int id PK
        int ticket_id FK
        string status
    }
    workflow_runs {
        int id PK
        string run_id UK
        int ticket_id FK
        string status
        string idempotency_key UK
    }
```

Conventions that matter:

* **Roles** are stored on `users.role`; the JWT carries only the user id, so changing a role or deactivating a user
  takes effect on the very next request.
* **Field provenance**: `tickets.category_source`, `priority_source` and `assignee_source` record whether a value is
  `default`, `human` or `automation`. Automation never overwrites `human`.
* **SLA** columns on `tickets` hold the window start, due time, paused time and escalation level. Legacy rows have a
  NULL due time and are simply not tracked.

## Security model

| Concern | How it is handled | Tested in |
|---|---|---|
| Authentication | bcrypt password hashes; HS256 JWT with a required expiry; the same error and similar timing for unknown user and wrong password | `test_auth.py`, `test_security.py` |
| Authorisation | Every endpoint has an explicit role rule; employee sees own tickets, agent sees assigned + unassigned, admin sees all; an invisible ticket is a 404, not a 403 | `test_security.py` (access matrix over all 51 operations) |
| Privilege changes | Role is read from the database per request; an admin cannot demote or deactivate themselves; public registration can only create employees | `test_security.py`, `test_users.py` |
| Mass assignment | Request models list only the fields a client may send; internal notes cannot be written by employees even if asked | `test_security.py` |
| Data isolation | Staff-only documents are filtered **in the retrieval query**; notifications are per user; internal comments and SLA data are never sent to employees | `test_security.py`, `test_chat_api.py` |
| Injection | SQLAlchemy parameters only; search wildcards are escaped; markup is stored as text and React escapes it on render | `test_security.py` |
| Uploads | Type, size and content checks; stored under random names; path traversal in a file name is neutralised | `test_kb_api.py` |
| Secrets | `.env` is git-ignored; outside development the API refuses to start with a placeholder or short signing key; `/api/health` only says whether IBM credentials exist, never what they are | `test_health.py`, `test_security.py` |

## Decisions and trade-offs

* **SQLite and an in-process scheduler** keep setup to one command and make tests fast. The cost: one writer at a time and
  automation only runs while the API runs. A real deployment would use PostgreSQL and a separate worker.
* **Rule-based AI** instead of a language model: deterministic, testable and explainable, with no data leaving the machine.
  The cost is brittleness to wording (see the held-out results).
* **People always win**: provenance columns instead of a "last write wins" rule, so automation can be re-run safely at any time.
* **Approvals are fixed policy**, not per-rule configuration, to keep the demo understandable.

## What this is not

* **No IBM integration.** The project is aimed at IBM-style Cognitive Process Automation work (workflow, rules, approvals,
  AI assistance), but no watsonx or Orchestrate service is called, configured or tested. `AI_MODE=ibm` returns 503 by design.
* **Not production hardened.** There is no rate limiting or lockout on sign-in, no HTTPS termination, no audit-log export,
  no multi-tenant support, and tokens live in `localStorage`. The README lists what would be needed.
* **Not load tested.** The numbers in the docs are from a laptop and a seven-document corpus.
