# Cognitive Process Automation (Phase 7)

A small, local workflow engine that handles the routine part of a ticket's life: classify it, set its priority, start an
SLA clock, route it to an agent, tell the right people, and escalate when the clock runs out. Everything is **local and
rule-based**. There is no language model, no IBM service, no email or SMS, and no network call. Notifications are
in-app only. Nothing here is, or claims to be, a watsonx Orchestrate integration.

## The one rule that governs everything: people win

Every ticket records **who last set** its category, priority and assignee: `default`, `human` or `automation`
(`category_source`, `priority_source`, `assignee_source`). Automation only writes a field whose source is not `human`.
Every human path (create form, edit, assign, escalate, applying an Agent Assist triage suggestion) stamps `human`.
Tickets that existed before Phase 7 migrate as `human`, so they are never changed behind anyone's back.

## Workflows

| Workflow | Triggered by | Steps |
|---|---|---|
| `intake` | A ticket is created (form or chat) or an agent presses "Re-run automation" | classify, prioritise, set SLA, route, notify |
| `sla_warning` | The scheduler, when 75% of the SLA window has passed | warn |
| `sla_breach` | The scheduler, when the due time has passed | evaluate, notify, escalate |
| `manual_escalation` | An agent presses Escalate | A completed record, written in the same transaction as the escalation |

* A **step** and its audit row (`workflow_events`) commit together, so a step is either fully recorded or not at all.
* **Completed steps are skipped** if a run is executed again. The events stored under the run id are the checkpoint.
* **Failures are contained.** A failing step is recorded and the run is marked `failed`. Ticket creation is never
  blocked: intake runs after the ticket is committed, and any error is swallowed into the run record.
* **Retries**: automatic, after 60 s, 120 s and 240 s (3 attempts). After that the run waits for an admin to press Retry.
* **Crash recovery**: a run that has shown no heartbeat for 2 minutes is treated as stalled and resumed.

## Duplicate and concurrent execution

* `workflow_runs.idempotency_key` is `UNIQUE` (for example `intake:42` or `sla-breach:42:2`). A second start of the same
  work hits the constraint and does nothing.
* Claiming a run for retry, resume or recovery is a compare-and-set `UPDATE ... WHERE status = ...`; only the caller with
  `rowcount == 1` proceeds. The same applies to approval decisions.
* `UNIQUE(run_id, action)` on approvals and `UNIQUE(user_id, dedupe_key)` on notifications are further backstops.
* Tested with two real threads racing on a file database (stable over repeated runs).

## SLA

* **Window** = start + hours for the priority + time spent paused. Default demo hours: Critical 4, High 8, Medium 24,
  Low 72. These are demo values, not an industry standard. Admins can change them under Automation rules; nothing is
  stored until they do.
* **Waiting pauses the clock.** Entering Waiting records the pause start. Leaving it adds the elapsed time to the total
  paused and moves the due time out by that amount, so the remaining time resumes exactly. A Waiting ticket never breaches.
* **States** shown to staff: On track, At risk (75%), Breached, Paused, SLA met, SLA missed, Not tracked.
* **Escalation**: a breach raises the priority one level and restarts the window at the new priority. Maximum level 3.
* **Legacy tickets** (created before Phase 7) have no due time and are **not tracked**, so deploying this does not mass-escalate
  old tickets. "Re-run automation" on a ticket starts tracking it.
* Employees never see SLA information.

## Human approval

Two actions never happen automatically; they wait on the admin Approvals tab:

1. **Raising a ticket to Critical** through SLA escalation.
2. **Reassigning an already-assigned ticket** when the current assignee was not set by a person.

Approving applies the action; rejecting (reason required, at least 3 characters) changes nothing. Before applying, the
server re-checks that the ticket is still open and that nobody has changed that field in the meantime. If they have, nothing
is applied and the approval records "Not applied...". Approvals expire after 48 hours, which cancels the run.

## Routing and priority rules

Admins manage rules in the UI (`/automation`). A rule has conditions (categories, priorities, keywords) and one action:
set priority, or assign to a specific agent or to the least-loaded agent. Rules are validated JSON (unknown fields are
rejected) and are checked in position order; the first match wins.

* **Least-loaded** counts open tickets per active agent and breaks ties by the **lowest user id**, so the result is
  deterministic. A ticket already assigned to any active agent in the rule's pool is left alone (no churn).
* **Starter rules** are installed only when an admin presses "Add starter rules", and only if no rules exist.
* With no routing rule, new tickets stay unassigned and admins are told.

## Notifications

In-app only, private to each user (the API can only return your own). Text is built from the ticket number and title
**only**: never descriptions, comments, internal notes, rule names or reasons. Employees receive just "we received your
ticket". SLA warnings, breaches, assignments and approval requests go to staff.

## API

| Endpoint | Who |
|---|---|
| `GET /api/workflow/runs`, `GET /api/workflow/runs/{id}` | Staff (agents see runs of tickets they can see; others 404) |
| `POST /api/workflow/runs/{id}/retry`, `POST /api/workflow/sla-check` | Admin |
| `POST /api/tickets/{id}/automation/run` | Staff |
| `GET /api/workflow/approvals`, `POST .../approve`, `POST .../reject` | Admin |
| `GET/POST/PATCH/DELETE /api/automation/rules`, `POST .../rules/starter`, `GET/PUT /api/automation/sla` | Admin |
| `GET /api/notifications`, `POST .../read-all`, `POST .../{id}/read` | Any signed-in user, own only |

## Scheduler

An in-process thread started with the API, every 60 seconds (configurable, minimum 5; `AUTOMATION_ENABLED` and
`SCHEDULER_ENABLED` switch it off). Each tick: expire approvals, resume decided approvals, recover stalled runs, retry
failed runs, then SLA breaches and warnings. Every item is guarded separately, and it is safe to run twice. State lives in
the database, so a restart loses nothing.

## Decisions and known limits (read these)

* **The initial priority at intake is not an "escalation"**, so a rule that sets Critical at creation is **not** gated by
  approval. Only SLA escalation to Critical and reassignment of assigned tickets are. This was my reading of the
  agreed scope; say if you want intake-Critical gated too.
* **First-response SLA is not implemented.** Only a resolution SLA exists (a deviation from the original plan).
* **There is no `requires_approval` rule column.** Approval requirements are fixed policy, not configurable per rule.
* **An expired approval cancels the run** and that escalation level is not retried automatically.
* **The scheduler only runs while the API runs.** After downtime it catches up on the next tick, and overdue tickets
  escalate one level per breach, not several at once.
* **Load balancing is best-effort under concurrency.** Two tickets created at the same instant can both pick the same agent.
  This can't corrupt data and never duplicates a run.
* **Reopened tickets resume with their existing due time.** It is not recalculated.
* The ordinary comment endpoint still allows comments on closed tickets (noted in Phase 6).
* Step outcome text recorded in history contains the due time as raw ISO text, while the SLA badge shows local time.

## Where the code is

`backend/app/workflow/` (`sla.py`, `rules.py`, `engine.py`, `steps.py`, `service.py`, `notify.py`, `scheduler.py`),
routers `workflow.py`, `automation.py`, `notifications.py`; tests `backend/tests/test_workflow_*.py`, `test_sla.py`,
`test_routing_rules.py`, `test_approvals.py`, `test_notifications.py`, `test_phase7_migration.py`. Frontend:
`pages/WorkflowPage.jsx`, `pages/AutomationPage.jsx`, `components/{WorkflowPanel,RunSteps,SlaBadge,NotificationBell}.jsx`.
