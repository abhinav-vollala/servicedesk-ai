# Portfolio notes

How to talk about this project honestly: resume text, a five-minute demo, interview answers, and the claims to avoid.
Every number below was measured on this repository; the commands to reproduce them are in the README.

## The one-sentence version

> A full-stack IT service desk (FastAPI, React, SQLite) with a rule-based workflow engine that classifies, routes and
> escalates tickets against SLA clocks with human approvals, plus a citation-only AI assistant, all running locally.

## Resume bullets (pick three or four)

- Built a full-stack service desk (FastAPI, SQLAlchemy, React 19, Tailwind) with role-based access for employees, agents and admins, covering 51 API operations over 16 tables.
- Designed a **local workflow engine** for ticket intake, SLA warning and breach escalation: idempotent, restart-safe runs with per-step audit trail, bounded retries, crash recovery, and database-enforced protection against duplicate or concurrent executions (unique keys and compare-and-set updates, verified with a two-thread race test).
- Implemented **human-in-the-loop approvals** for high-impact automatic actions (escalate to Critical, reassign) and field-level provenance so automation can never overwrite a person's decision.
- Built a retrieval pipeline over PDF/TXT documents with **cited, extractive answers** and per-role document visibility enforced inside the retrieval query; refuses to answer when evidence is weak.
- Evaluated it with separate development and **held-out** question sets and reported the gap honestly (answered 100% on development vs 71% held-out for the semantic embedder; near-miss questions are a known weakness).
- Wrote 524 backend and 92 frontend tests, including a route-by-role access matrix that fails when an endpoint has no written access rule, and verified test strength by deliberately breaking the code in 21 places.

Avoid adding adjectives the evidence does not support (for example "production-ready", "enterprise", "AI-powered" without saying rule-based and extractive).

## Five-minute demo script

1. **Sign in as an employee** (`employee1@example.com`). Ask the assistant "My VPN keeps dropping every few minutes". Point at the quoted passage and the document + page citation. Ask something unrelated to show it refuses.
2. Press **Create a ticket from this conversation**. Show that the ticket now has a category and an assignee that nobody typed.
3. **Sign in as the assigned agent.** Open the ticket: SLA badge, the **Automation history** (classify, prioritise, set SLA, route, notify, each with its outcome and reason), and **Agent assist** (triage with confidence, knowledge-base passage, similar resolved ticket with names removed, a suggested reply that is never sent without approval).
4. Change the priority yourself, press **Re-run automation**, and show that your choice was kept ("people win").
5. Set the status to **Waiting** and show the SLA clock pause; set it back and show it resume.
6. **Sign in as the admin.** On **Workflow and approvals** press **Run SLA check now** twice on a backdated ticket (the e2e script does this) and show the first breach auto-escalating one level while the second waits on the **Approvals** tab. Approve one and reject the other with a reason.
7. Close with the **Evaluation** page and the held-out table: say what is weak.

## Interview talking points

**Why a workflow engine and not just `if` statements in the endpoint?**
The steps need to be recorded, retried, resumed after a crash and explained to a user later. Making the audit row and the state change one transaction means the history can never disagree with the data, and the stored events double as the checkpoint, so a retry never repeats a finished step.

**How do you stop two workers escalating the same ticket?**
Not with timing. The run has a `UNIQUE` idempotency key (for example `sla-breach:42:2`), and every claim (retry, resume, approval) is a compare-and-set `UPDATE ... WHERE status = ...` whose `rowcount` decides the winner. There is a test that races two real threads against a file database.

**What happens if automation fails during ticket creation?**
The ticket is committed first; intake runs afterwards and any exception is caught and recorded on the run. The employee always gets their ticket, and an admin sees the failed run and can retry.

**What stops automation from overriding an agent?**
Each of category, priority and assignee records its source (`default`, `human`, `automation`). Automation only writes fields that are not `human`. Rows from before the feature migrate as `human`, so old data is never touched.

**Why are the "AI" answers extractive?**
So the system cannot invent facts, and so every sentence can be traced to a document and page. The cost is that it can only answer what a document states, and it can be fooled by near-miss questions; I measured that instead of hiding it.

**What did the held-out set teach you?**
That my development numbers were optimistic by construction (I tuned the thresholds on them). On new wording the semantic embedder answered 71% rather than 100%, and 4 of 8 near-miss questions were wrongly answered by both embedders. A real fix needs a different mechanism and a fresh test set, so I left it and wrote it down.

**What would you change for production?**
PostgreSQL with Alembic, a separate worker instead of the in-process scheduler, rate limiting and lockout on sign-in, tokens in HTTP-only cookies, HTTPS, structured audit export, and load testing.

**How did you test security?**
A matrix of every operation against anonymous, employee, agent and admin callers (the suite fails if an endpoint is missing from it), forged and malformed JWTs, mass-assignment attempts, cross-user access, injection-shaped input and response-leak checks. It found one real gap (tokens without an expiry were accepted), which I fixed.

## Things I got wrong along the way (good to be able to say)

- A first design let a re-run propose a new reassignment every time loads shifted, flooding approvals and notifications; fixed with a "current assignee already satisfies the rule" check.
- Applying an AI triage suggestion that equalled the current value did not mark the field as human-set, so automation could later change it; fixed.
- My first evaluation reported numbers measured on the same questions the thresholds were tuned on. The held-out set was added to correct that.
- `requirements.txt` still installed two IBM SDKs that no code used, and comments said IBM providers were coming. Both were removed so the repository does not suggest an integration that does not exist.

## Claims not to make

- That it integrates with, or was tested against, **IBM watsonx, Orchestrate or Assistant**. It was not.
- That the assistant is a large-language-model system. It is retrieval plus verbatim quotation.
- That it is production-ready, scalable or secure "by default". See "What this is not" in the README.
- That the evaluation proves general accuracy. It is 7 synthetic documents and 21 + 8 held-out questions written by one person.
- Any experience with specific IBM products. What it does show is the shape of the work: workflows, rules, approvals, audit trails, SLAs, and AI that knows when to stay quiet.
