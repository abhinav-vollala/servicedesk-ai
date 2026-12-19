# ServiceDesk AI: Roadmap

Architecture is unchanged from Phase 1. Four additions, scoped to stay student-manageable.

## Additions

### 1. Evaluation module (Phase 5, small extension)
- `backend/eval/` with three small JSON datasets (about 20-30 labelled items each, hand-written):
  - **Retrieval**: question -> expected source document. Metrics: hit@k, MRR.
  - **Classification**: ticket text -> expected category and priority. Metrics: accuracy, per-class confusion table.
  - **Answer relevance**: question + answer + retrieved context -> score. Local mode uses embedding similarity and a "cites a source" check. IBM mode may add an LLM-as-judge score. This is labelled as a heuristic, not ground truth.
- Run via CLI (`python -m eval.run`) and shown on an admin "Evaluation" page. Results are stored in an `eval_runs` table.

### 2. Local vs IBM comparison (Phase 6)
- The same eval datasets run against both provider modes. A comparison table covers accuracy, MRR, latency, and failures.
- Reported honestly: if IBM credentials are not available, the IBM column shows "not run", never an estimate.

### 3. Workflow execution history page (Phase 7)
- Built on the `workflow_events` table. Add columns: `run_id`, `status` (`success`/`failed`/`skipped`), `outcome`, `duration_ms`.
- UI: list of runs, expandable to show each step with timestamp, status, outcome, and provider (`local` or `watsonx_orchestrate`).

### 4. Keeping scope manageable
- Eval sets stay small and hand-written. No benchmarking framework.
- One workflow engine (a plain Python step list), one vector store, no queues.
- Each phase ends with a working, tested slice. Anything that doesn't fit is cut, not rushed.

## Phase 5 deviations from the Phase 1 plan
- **Vector store**: SQLite + numpy (exact cosine, vectors stored as BLOBs next to the chunk text) replaced ChromaDB.
  At this scale it is simpler, transactional with the metadata, and avoids a heavy dependency. It sits behind a
  `VectorStore` interface, so Chroma or watsonx.data could be swapped in later.
- **Local answers are extractive** (verbatim passages with citations), not generated. A generative model is not part of the local-only plan.
- **Evaluation**: the CLI and datasets are done. The admin "Evaluation" page and the `eval_runs` table are deferred
  (results are written to Markdown/JSON files instead); answer relevance is covered by key-fact recall and faithfulness.

## Revised plan: local-only completion
From Phase 6 the project follows a local-only roadmap. **No IBM Cloud account or paid API is used and no IBM product
integration is claimed.** The provider interfaces from Phase 5 still leave room for IBM services later; nothing is
implemented or tested against them. The earlier "local vs IBM comparison" is therefore not part of this plan.

- **Phase 6 - Agent Assist and Intelligent Support** (done, see `docs/AGENT_ASSIST.md`): ticket summaries, triage
  suggestions with confidence and explanations, knowledge-base help with citations, suggested replies with human
  review/edit/regenerate/copy/approve/reject (never auto-sent), privacy-safe similar resolved tickets, multi-turn chat
  and conversation-to-ticket.
- **Phase 7 - Cognitive Process Automation** (implemented, awaiting review, see `docs/WORKFLOW_AUTOMATION.md`): local workflow engine (definitions, executions, steps, statuses, retries,
  errors, audit history), automatic classification/prioritisation/routing/notifications/SLA escalation with
  configurable rules, human approvals, restart-safe escalation and duplicate-execution protection, workflow history.
- **Phase 8 - Quality, documentation and portfolio** (implemented, awaiting review): Vitest + React Testing Library, backend security/integration tests,
  evaluation with separate development and test sets, README, architecture and ER diagrams, screenshots, resume text.

## Phase checklist
- [x] 1 Architecture
- [x] 2 Project setup
- [x] 3 Core backend (models, auth, RBAC, tickets)
- [x] 4 Frontend (layout, dashboards, tickets)
- [x] 5 AI and RAG (+ evaluation module, KB management UI, AI chat UI)
- [x] 6 Agent Assist and intelligent support (local only) - implemented and tested, awaiting review
- [x] 7 Cognitive process automation (local workflow engine, routing, SLA escalation, workflow history) - implemented and tested, awaiting review
- [x] 8 Quality, documentation and portfolio - implemented and tested, awaiting review (see `docs/PORTFOLIO.md`)
