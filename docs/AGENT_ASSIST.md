# Agent Assist (Phase 6)

Help for support agents on the ticket page, plus smarter AI chat for employees. Everything is **local and
deterministic**: there is no language model, no IBM service and no network call. Output is built from the ticket's own
words, verbatim knowledge-base passages (always cited) and fixed templates, so it cannot invent facts.

## What an agent sees (agents and admins only)

| Panel section | How it is produced |
|---|---|
| Summary | Extractive: the title, the opening sentences of the description, and the latest *public* update. |
| Suggested triage | The Phase 5 keyword classifier on the requester's words. Shows a confidence and which phrases matched. A suggestion with no keyword evidence, or an ambiguous category, is marked **low confidence** and cannot be applied. |
| Knowledge base | The Phase 5 retrieval pipeline (similarity gate + term-coverage gate + verification). Quotes the passage with document and page. When nothing matches it says so. Staff-only documents may appear here. |
| Similar resolved tickets | See below. |
| Suggested reply | A draft that is **never sent** until an agent approves it. |

## Safety rules (enforced on the server)

1. **No automatic public reply.** Drafts are stored as `pending` suggestions. Only `POST .../approve` creates a comment.
2. **Approve publishes the exact approved or edited text** as a *public* comment under the **approving agent's** name.
   Claiming the draft and creating the comment happen in one transaction. The claim is a compare-and-set
   (`UPDATE ... WHERE status = 'pending'`), so a double click or two agents approving at once produce exactly one
   comment and the loser gets `409`. If publishing fails, the draft stays `pending` (tested by injecting a failure).
3. **Internal notes are never read** by the summary, the draft, the knowledge-base query or the resolution fallback.
4. **A draft uses public knowledge-base documents only.** The requester will read it, so staff-only documents can
   never be copied into it (they can still appear in the agent-only knowledge-base panel).
5. **Role and visibility checks come first.** Employees get `403` on every assist endpoint, even for their own ticket.
   Agents get `404` for tickets they cannot see (assigned to someone else), exactly as in the ticket API.
6. **Triage is applied only on request** and re-computed on the server. A low-confidence suggestion returns `409`.
7. Every draft, approval, rejection and applied suggestion is written to the audit log (`workflow_events`).
8. **A closed ticket cannot receive an approved draft.** `approve` returns `409` when the stored ticket status is `closed`
   (checked on the server, before the claim, so the draft stays `pending` and no comment or audit event is created). Reject is
   still allowed, and approval works again once the ticket is reopened. Open, in-progress, waiting and resolved tickets are unaffected.
   Note: the ordinary comment endpoint (`POST /api/tickets/{id}/comments`) has never blocked comments on closed tickets, and
   this change leaves that behaviour alone; only AI-draft publishing is restricted.

## Endpoints

| Method and path | Purpose |
|---|---|
| `GET /api/tickets/{id}/assist` | Summary, triage, knowledge-base help, similar tickets, draft history. Read-only apart from caching search vectors. |
| `POST /api/tickets/{id}/assist/reply` | Create or regenerate a draft. Optional `hint` (refines the search) and `tone` (`standard`/`concise`). Replaces any pending draft (it becomes `superseded`). |
| `POST /api/tickets/{id}/suggestions/{sid}/approve` | Publish the draft, optionally edited (`{"text": ...}`). Status becomes `approved` or `edited`. |
| `POST /api/tickets/{id}/suggestions/{sid}/reject` | Reject with a required reason. Posts nothing. |
| `POST /api/tickets/{id}/assist/apply-triage` | Apply the suggested category and/or priority (confident suggestions only). |
| `PATCH /api/tickets/{id}` | Now also accepts `resolution_note` (only on resolved/closed tickets). |
| `POST /api/chat/conversations/{id}/ticket` | Turn the caller's own conversation into a ticket (once). |

Draft statuses: `pending`, `approved`, `edited`, `rejected`, `superseded`.

## Similar resolved tickets and privacy

Only **resolved or closed** tickets that have a recorded fix are considered. The fix is the ticket's `resolution_note`;
if that is empty, **only the last public comment written by an agent or admin** (never an internal note, never the
employee's own comment).

*Privacy by construction.* The response model has only: ticket number, title, category, resolution, score and resolved
date. There is no requester, assignee, email, phone or comment field, so nothing else can leak. Title and resolution
are redacted on the server (`app/ai/redact.py`) before they leave the API. Agents may see these tickets regardless of
assignment, because the redacted fix is knowledge, not access to a case.

*Matching.* Each resolved ticket's title and description is embedded with the active embedder and cached in
`ticket_embeddings` (rebuilt when the model changes). A ticket is recommended only when:
1. its similarity reaches the embedder's `min_score`, **and**
2. it shares at least **two distinctive words** with the current ticket, or exactly one when the score is at least
   `min_score + 0.15`. Generic helpdesk words ("every", "minutes", "keeps", "please", "help", ...) do not count.

Why: measured on the demo data, an Outlook password ticket scored 0.63 against a VPN ticket (above the 0.6 cut-off)
purely because both say "every few minutes". Genuine matches share words such as "vpn", "disconnect", "battery",
"charge". Regression tests cover that exact pair.

### What the redaction removes
Email addresses, phone numbers (including `+44 20 7946 0958`, `(555) 123-4567`, `555-0142`, `555.123.4567`), IPv4
addresses, URLs with embedded credentials, runs of 6+ digits, `password/token/secret/api key is ...` values, and the
names of the people on the platform: full display name, each name part, and the email local part.

What it deliberately keeps: dates (`2026-12-19`, `12/19/2026`), year ranges, dotted versions (`5.2.1`,
`10.0.19045.1234`), ports and error codes, and short numbers such as "10-15 minutes". Display-name parts that are job
titles or ordinary words (`Employee`, `Admin`, `Agent`, `Support`, ...) and stop words are **not** treated as names,
so "the employee called" survives while `Priya Employee` and `Priya` are removed.

**Limits:** it cannot recognise a name of someone who is not a platform user ("my manager Dave"), free-text addresses
or company-specific identifiers. A user whose name part is an ordinary word not on the list (say "Will") causes that word
to be redacted everywhere. Treat it as a strong safety net, not a guarantee.

## Chat improvements

* **Follow-ups.** A message such as "and on a wired connection?" or "what about Outlook?" (continuation phrase, or very
  short with a pronoun) is searched together with the previous effective query, so a chain of follow-ups keeps its
  topic. The UI says "Understood as a follow-up". A message that stands alone is searched alone, so topics do not
  bleed together. Abstention and citations work as before.
* **Conversation to ticket.** "Create a ticket from this conversation" (after a confirmation) creates one ticket for the
  owner, containing the transcript and the sources the assistant cited. The conversation becomes `ticketed`; a second
  attempt returns `409`; other users get `404`.

## Data model changes
`tickets.resolution_note`; `ai_suggestions` gained `kind`, `edited_text`, `rejection_reason`, `regenerated_from`,
`published_comment_id`, `confidence`, `created_by`, `generator`; new table `ticket_embeddings`. Existing databases are
upgraded in place at startup by `app/migrations.py` (and by the seed command).

## Try it (PowerShell)
```powershell
cd backend; .\.venv\Scripts\Activate.ps1
python -m app.seed --demo-tickets --demo-history     # sample tickets, including resolved ones with fixes
python -m uvicorn app.main:app --port 8000           # terminal 1
cd ..\frontend; npm run dev                          # terminal 2
```
Sign in as `agent1@example.com` (password: `SEED_PASSWORD` in `backend\.env`), upload `backend\eval\corpus\*` on the
Knowledge base page (as `admin@example.com`), open ticket `TKT-0001` and use the Agent assist panel.

## Tests
`backend/tests/test_assist.py`, `test_chat_phase6.py`, `test_phase6_misc.py`: permissions, low confidence, abstention,
approval/rejection/double approval/atomic rollback, internal-note and staff-document protection, citations, similar-ticket
privacy and filtering, redaction edge cases, follow-ups, conversation to ticket, migrations.

## Known limitations
* Drafts are templates plus quoted passages, not fluent prose, and are only as good as the knowledge base.
* Triage is keyword-based (see the held-out accuracy in `docs/EVALUATION.md`); the similar-ticket gate is tuned on a
  handful of demo tickets, not a labelled set.
* Wording sensitivity from Phase 5 applies: a differently-worded ticket may find no knowledge-base help.
* Redaction limits are listed above.
