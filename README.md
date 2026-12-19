# ServiceDesk AI

An IT service desk with AI assistance and rule-based process automation, built as a portfolio project for
**Cognitive Process Automation** work: employees report problems or ask an AI assistant, support agents work a queue
with AI help, and a local workflow engine classifies, routes, escalates and tracks SLAs with human approvals.

**Everything runs on one machine.** There is no cloud service, no paid API, no email or SMS, and **no IBM product is
called or integrated** (the "AI" is deterministic and rule-based; see [what this is not](#what-this-is-not)).

| | |
|---|---|
| Backend | Python 3.13, FastAPI, SQLAlchemy 2, SQLite, Pydantic v2, JWT + bcrypt |
| Frontend | React 19, Vite, Tailwind CSS 4, React Router 7 |
| AI (local) | PDF/TXT ingestion, BGE-small embeddings (or a hashing fallback), cosine retrieval, extractive cited answers, keyword classifier |
| Tests | 524 backend tests, 92 frontend tests, 40+ scripted browser checks, a held-out evaluation set |

![Agent view of a ticket: SLA, AI assist, automation history](docs/screenshots/05-agent-ticket-assist-sla-automation.png)

## What it does

**Employees**
- Report an issue, follow their own tickets, comment.
- Ask the AI assistant an IT question. Answers are quoted from the uploaded knowledge base **with the document and page**, or the assistant says it does not know. A conversation can become a ticket.

**Support agents**
- A queue of assigned and unassigned tickets with SLA state (On track, At risk, Breached, Paused while waiting).
- **Agent assist**: ticket summary, suggested category/priority with a stated reason and confidence, knowledge-base passages, similar resolved tickets (personal details redacted), and a suggested reply that is **never sent until the agent approves it**.
- A step-by-step history of what the automation did to each ticket.

**Administrators**
- Knowledge-base management (upload, audience `all` or `staff`, re-index), users and roles.
- **Automation rules** for routing and priority, and editable SLA hours.
- **Approvals**: raising a ticket to Critical through SLA escalation, or reassigning an already-assigned ticket, waits for an admin.
- Workflow run history with retry, and an on-demand SLA check.

**Automation (Phase 7)**: classify, prioritise, start an SLA clock, route to the least-loaded agent, notify, warn at 75% of the SLA, escalate on breach. A human's decision is never overwritten, a failed step never blocks ticket creation, and duplicate or concurrent runs are prevented by database constraints. Details: [docs/WORKFLOW_AUTOMATION.md](docs/WORKFLOW_AUTOMATION.md).

| | |
|---|---|
| ![AI assistant](docs/screenshots/03-ai-assistant-cited-answer.png) | ![Approvals](docs/screenshots/06b-approvals.png) |
| Cited answer from the knowledge base | An escalation waiting for an admin |
| ![Workflow runs](docs/screenshots/06-workflow-runs.png) | ![Dashboard](docs/screenshots/09-admin-dashboard.png) |
| Workflow run history with steps | Admin dashboard with SLA counters |

More: [login](docs/screenshots/01-login.png), [employee dashboard](docs/screenshots/02-employee-dashboard.png), [employee ticket view](docs/screenshots/04-employee-ticket-view.png), [automation rules](docs/screenshots/07-automation-rules.png), [knowledge base](docs/screenshots/08-knowledge-base.png), [mobile](docs/screenshots/10-mobile-ticket.png). All screenshots use synthetic demo data.

## Run it locally (Windows PowerShell)

Needs Python 3.13 and Node 24. Nothing else, and no accounts.

```powershell
# 1. Backend
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
copy .env.example .env
#    Edit .env: set SECRET_KEY (python -c "import secrets; print(secrets.token_urlsafe(48))") and SEED_PASSWORD.
python -m app.seed --demo-tickets --demo-history
uvicorn app.main:app --port 8000

# 2. Frontend (a second terminal)
cd frontend
npm install
npm run dev          # http://localhost:5173
```

Demo accounts (password = `SEED_PASSWORD` from your `.env`): `admin@example.com`, `agent1@example.com`, `agent2@example.com`, `employee1@example.com`, `employee2@example.com`.

The first knowledge-base upload downloads a small embedding model (about 65 MB, one time) unless you set `EMBEDDER=lexical` in `.env`. A new admin should go to **Automation rules** and press **Add starter rules**; without a routing rule new tickets stay unassigned (and admins are told).

Upgrading an existing database: columns and tables are added automatically at startup and nothing is deleted. **Back up `backend/data` first** anyway.

## Tests

```powershell
cd backend;  python -m pytest -q                    # 524 tests, in-memory databases only
cd frontend; npm test                               # 92 tests (Vitest + React Testing Library)
cd frontend; npm run lint; npm run build
cd backend;  python -m eval.run --markdown ..\docs\EVALUATION.md   # evaluation (regenerates the report)
```

What the tests are, and are not:

- **Security matrix**: every one of the 51 API operations has a written rule for anonymous, employee, agent and admin callers, and a new endpoint fails the suite until a rule is added. Also forged/expired/odd JWTs, mass assignment, cross-user access, injection-shaped input and response leaks.
- **Workflow engine**: duplicate and concurrent starts (including a real two-thread race), crash recovery, retries, approvals, SLA pause and resume, and "people win" protection.
- **Frontend**: the real app is rendered with only the network faked, covering role-based access, login, notifications, approvals, automation rules and the ticket page for each role.
- **Mutation checks**: I deliberately broke the code in 14 backend places, 2 access rules and 5 frontend places; the tests caught every one. That shows the tests *can* fail, not that nothing is missed.
- **Browser checks**: scripted Playwright runs against throw-away data, kept outside the repository.
- Tests never touch a real database: they use in-memory or temporary SQLite files.

## Evaluation: development vs held-out results

The retrieval thresholds were tuned on a **development** question set, so those numbers are optimistic. A separate **held-out** set (written afterwards, never used for tuning) gives the honest figure:

| Answered / correct refusals of unanswerable questions | Development | Held-out |
|---|---|---|
| Lexical embedder | 92% / 6 of 7 | 81% / 4 of 8 |
| Semantic embedder (BGE-small) | 100% / 6 of 7 | 71% / 4 of 8 |

Retrieval itself holds up (the right document is in the top 3 for every question) and citations are always valid, but on questions phrased differently from the documents the assistant sometimes refuses unnecessarily, and for **near-miss questions** (same topic, answer not in the documents) it answers 4 of 8 when it should refuse. This is a real weakness, left unfixed on purpose so the numbers stay honest. The rule-based classifier scores 93% (category) and 87% (priority) on its held-out set. Full tables, failures and limits: [docs/EVALUATION.md](docs/EVALUATION.md), [backend/eval/README.md](backend/eval/README.md). The sets are small (21 + 8 questions), so one question moves a result by 3 to 5 points.

## Project structure

```
backend/
  app/            routers/ (HTTP), ai/ (retrieval, classifier, assist), workflow/ (engine, SLA, rules, scheduler), models, schemas
  tests/          pytest suites (security matrix, workflow, SLA, approvals, RAG, API)
  eval/           evaluation corpus, development + held-out datasets, runner
  tools/          generates the ER diagram from the models
frontend/src/     pages/, components/, auth/, api/ (one client), lib/, test/ (harness)
docs/             ARCHITECTURE, WORKFLOW_AUTOMATION, AGENT_ASSIST, EVALUATION, ROADMAP, PORTFOLIO, screenshots/
```

## Documentation

- [Architecture](docs/ARCHITECTURE.md): system diagram, request flow, workflow states, RAG pipeline, generated ER diagram, security model, trade-offs
- [Workflow automation](docs/WORKFLOW_AUTOMATION.md): engine, SLA, approvals, rules, limits
- [Agent assist](docs/AGENT_ASSIST.md): what agents see and the safety rules
- [Evaluation](docs/EVALUATION.md) and [method](backend/eval/README.md)
- [Roadmap](docs/ROADMAP.md) and [portfolio notes](docs/PORTFOLIO.md) (resume text, interview talking points, honest limits)

## What this is not

- **Not an IBM integration.** It is designed around the kind of work done in IBM-style Cognitive Process Automation roles (workflow, rules, human approvals, AI assistance), but no watsonx or Orchestrate service is called, configured or tested here. `AI_MODE=ibm` returns an error by design.
- **Not production hardened.** No rate limiting or lockout on sign-in, no HTTPS termination, access tokens are kept in `localStorage`, one SQLite file, and the scheduler only runs while the API runs. A real deployment would add PostgreSQL, a worker process, rate limiting, HTTPS and proper migrations.
- **Not a language-model assistant.** Answers are verbatim passages with citations; it cannot summarise across documents or answer from general knowledge.
- **Not load tested**, and the evaluation corpus is seven synthetic documents about a fictional company.

## Known limitations

- Intake priority set to Critical by a rule is not approval-gated (only SLA escalation to Critical and reassigning an assigned ticket are).
- No first-response SLA; only a resolution SLA.
- Tickets created before Phase 7 have no SLA clock until automation is re-run on them.
- Two tickets created at the same instant can both pick the same "least-loaded" agent.
- The ordinary comment endpoint still allows comments on closed tickets.
- Step history shows due times as raw ISO text while the SLA badge shows local time.

## License

No license has been chosen yet; all rights reserved by default.
