import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import AgentAssist from '../components/AgentAssist'
import { PriorityBadge, StatusBadge, Tag } from '../components/Badges'
import SlaBadge from '../components/SlaBadge'
import WorkflowPanel from '../components/WorkflowPanel'
import { Alert, ErrorState, Loading, Spinner } from '../components/States'
import { useFetch } from '../hooks/useFetch'
import { CATEGORIES, PRIORITIES, STATUSES } from '../lib/constants'
import { formatDateTime } from '../lib/format'

function Meta({ label, children }) {
  return (
    <div>
      <dt className="text-xs text-neutral-600">{label}</dt>
      <dd className="mt-0.5 text-sm">{children}</dd>
    </div>
  )
}

// ---- Staff-only controls (agents and admins). Employees never see this component. ----
function StaffActions({ ticket, user, onChanged }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [escalating, setEscalating] = useState(false)
  const [reason, setReason] = useState('')
  const [closing, setClosing] = useState(null) // a resolved/closed status waiting for an optional note
  const [note, setNote] = useState('')
  const agents = useFetch(() => (user.role === 'admin' ? api.get('/users/agents') : Promise.resolve([])), [user.role])

  async function run(action, message) {
    setBusy(true)
    setError('')
    try {
      await action()
      setEscalating(false)
      setReason('')
      await onChanged(message)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }
  const patch = (changes, message) => run(() => api.patch(`/tickets/${ticket.id}`, changes), message)
  const closed = ['resolved', 'closed'].includes(ticket.status)
  const mine = ticket.assignee?.id === user.id

  return (
    <section className="card p-4" aria-label="Ticket actions">
      <h2 className="mb-3 text-sm font-semibold">Actions</h2>
      {error && <div className="mb-3"><Alert tone="error">{error}</Alert></div>}
      <div className="grid gap-3 sm:grid-cols-3">
        <div>
          <label className="label" htmlFor="a-status">Status</label>
          <select id="a-status" className="field" value={ticket.status} disabled={busy} onChange={(e) => {
            if (['resolved', 'closed'].includes(e.target.value)) {
              setClosing(e.target.value)
              setNote(ticket.resolution_note ?? '')
            } else {
              setClosing(null)
              patch({ status: e.target.value }, 'Status updated.')
            }
          }}>
            {STATUSES.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="a-priority">Priority</label>
          <select id="a-priority" className="field" value={ticket.priority} disabled={busy} onChange={(e) => patch({ priority: e.target.value }, 'Priority updated.')}>
            {PRIORITIES.map((p) => <option key={p}>{p}</option>)}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="a-category">Category</label>
          <select id="a-category" className="field" value={ticket.category} disabled={busy} onChange={(e) => patch({ category: e.target.value }, 'Category updated.')}>
            {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
          </select>
        </div>
      </div>

      <div className="mt-4 flex flex-wrap items-end gap-3">
        {user.role === 'agent' && (
          mine ? (
            <button type="button" className="btn btn-outline btn-sm" disabled={busy} onClick={() => patch({ assignee_id: null }, 'Ticket unassigned.')}>Unassign me</button>
          ) : (
            <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => patch({ assignee_id: user.id }, 'Ticket assigned to you.')}>Assign to me</button>
          )
        )}
        {user.role === 'admin' && (
          <div className="min-w-48">
            <label className="label" htmlFor="a-assignee">Assignee</label>
            <select
              id="a-assignee"
              className="field"
              value={ticket.assignee?.id ?? ''}
              disabled={busy || !agents.data}
              onChange={(e) => patch({ assignee_id: e.target.value ? Number(e.target.value) : null }, 'Assignee updated.')}
            >
              <option value="">Unassigned</option>
              {(agents.data ?? []).map((a) => <option key={a.id} value={a.id}>{a.full_name}</option>)}
            </select>
          </div>
        )}
        {ticket.escalated ? (
          <Tag tone="red">Escalated</Tag>
        ) : (
          !closed && !escalating && (
            <button type="button" className="btn btn-danger btn-sm" disabled={busy} onClick={() => setEscalating(true)}>Escalate…</button>
          )
        )}
      </div>

      {closing && (
        <form
          className="mt-4 space-y-2 border-t border-neutral-200 pt-4"
          onSubmit={(e) => {
            e.preventDefault()
            run(async () => {
              await api.patch(`/tickets/${ticket.id}`, { status: closing, resolution_note: note.trim() || null })
              setClosing(null)
            }, closing === 'resolved' ? 'Ticket resolved.' : 'Ticket closed.')
          }}
        >
          <label className="label" htmlFor="resolution-note">
            How was it fixed? (optional, shown to staff and used for similar-ticket suggestions; not shown to the employee)
          </label>
          <textarea id="resolution-note" className="field" rows={3} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="flex gap-2">
            <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
              {busy && <Spinner className="h-4 w-4" />}Mark as {closing === 'resolved' ? 'resolved' : 'closed'}
            </button>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => setClosing(null)}>Cancel</button>
          </div>
        </form>
      )}
      {closed && !closing && (
        <p className="mt-4 border-t border-neutral-200 pt-3 text-sm">
          <span className="text-xs text-neutral-600">Resolution note: </span>
          {ticket.resolution_note || <span className="text-neutral-500">none recorded</span>}
        </p>
      )}

      {escalating && (
        <form
          className="mt-4 space-y-2 border-t border-neutral-200 pt-4"
          onSubmit={(e) => {
            e.preventDefault()
            run(() => api.post(`/tickets/${ticket.id}/escalate`, { reason }), 'Ticket escalated. Priority raised one level.')
          }}
        >
          <label className="label" htmlFor="reason">Why is this being escalated? (recorded as an internal note)</label>
          <textarea id="reason" className="field" rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} required />
          <div className="flex gap-2">
            <button type="submit" className="btn btn-danger btn-sm" disabled={busy || reason.trim().length < 3}>
              {busy && <Spinner className="h-4 w-4" />}Confirm escalation
            </button>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => setEscalating(false)}>Cancel</button>
          </div>
        </form>
      )}
    </section>
  )
}

// ---- Comments. The server already strips internal notes for employees; we never render
// ---- the "internal" option to them either (defence in depth, not the only protection).
function Comments({ ticket, user, onChanged }) {
  const [body, setBody] = useState('')
  const [internal, setInternal] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const staff = user.role !== 'employee'

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api.post(`/tickets/${ticket.id}/comments`, { body, is_internal: staff && internal })
      setBody('')
      setInternal(false)
      await onChanged('')
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card" aria-label="Comments">
      <h2 className="border-b border-neutral-200 px-4 py-3 text-sm font-semibold">Conversation ({ticket.comments.length})</h2>
      <ul className="divide-y divide-neutral-100">
        {ticket.comments.length === 0 && <li className="p-4 text-sm text-neutral-600">No comments yet.</li>}
        {ticket.comments.map((c) => (
          <li key={c.id} className={`p-4 ${c.is_internal ? 'bg-yellow-50' : ''}`}>
            <div className="flex flex-wrap items-center gap-2 text-xs text-neutral-600">
              <strong className="text-sm text-carbon-gray-100">{c.author.full_name}</strong>
              {c.is_internal && <Tag tone="yellow">Internal note</Tag>}
              <time dateTime={c.created_at}>{formatDateTime(c.created_at)}</time>
            </div>
            <p className="mt-1 whitespace-pre-wrap text-sm">{c.body}</p>
          </li>
        ))}
      </ul>
      <form onSubmit={submit} className="space-y-2 border-t border-neutral-200 p-4">
        {error && <Alert tone="error">{error}</Alert>}
        <label className="label" htmlFor="comment">{staff ? 'Add a reply or note' : 'Add a comment'}</label>
        <textarea id="comment" className="field" rows={3} maxLength={5000} value={body} disabled={busy} onChange={(e) => setBody(e.target.value)} />
        <div className="flex flex-wrap items-center gap-4">
          <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !body.trim()}>
            {busy && <Spinner className="h-4 w-4" />}Post
          </button>
          {staff && (
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={internal} onChange={(e) => setInternal(e.target.checked)} />
              Internal note (hidden from the employee)
            </label>
          )}
        </div>
      </form>
    </section>
  )
}

export default function TicketDetailPage() {
  const { id } = useParams()
  const { user } = useAuth()
  const { data: ticket, error, reload } = useFetch(() => api.get(`/tickets/${id}`), [id])
  const [flash, setFlash] = useState('')

  async function changed(message) {
    setFlash(message)
    await reload()
  }

  const back = { to: '/tickets', label: 'Back to tickets' }
  if (error) {
    return (
      <ErrorState
        error={error.status === 404 ? { status: 404, message: 'This ticket does not exist, or you do not have access to it.' } : error}
        onRetry={reload}
        backTo={back}
      />
    )
  }
  if (!ticket || String(ticket.id) !== id) return <Loading label="Loading ticket…" />

  const staff = user.role !== 'employee'
  return (
    <>
      <Link to="/tickets" className="text-sm text-carbon-blue hover:underline">← Back to tickets</Link>
      <div className="mt-3 mb-6">
        <p className="text-sm text-neutral-600">{ticket.ticket_number}</p>
        <h1 className="text-2xl font-light">{ticket.title}</h1>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <StatusBadge status={ticket.status} />
          <PriorityBadge priority={ticket.priority} />
          {ticket.escalated && <Tag tone="red">Escalated</Tag>}
        </div>
      </div>

      {flash && <div className="mb-4"><Alert tone="success">{flash}</Alert></div>}

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <section className="card p-4" aria-label="Description">
            <h2 className="mb-2 text-sm font-semibold">Description</h2>
            <p className="whitespace-pre-wrap text-sm">{ticket.description}</p>
          </section>

          {(ticket.ai_summary || ticket.suggested_resolution) && (
            <section className="card space-y-3 border-l-4 border-l-carbon-blue p-4" aria-label="AI analysis">
              <h2 className="text-sm font-semibold">AI analysis</h2>
              {ticket.ai_summary && <Meta label="Summary">{ticket.ai_summary}</Meta>}
              {ticket.suggested_resolution && <Meta label="Suggested resolution">{ticket.suggested_resolution}</Meta>}
            </section>
          )}

          {staff && <StaffActions ticket={ticket} user={user} onChanged={changed} />}
          {staff && <AgentAssist ticket={ticket} onChanged={changed} />}
          {staff && <WorkflowPanel ticket={ticket} onChanged={changed} />}
          <Comments ticket={ticket} user={user} onChanged={changed} />
        </div>

        <aside className="card h-fit p-4" aria-label="Ticket details">
          <h2 className="mb-3 text-sm font-semibold">Details</h2>
          <dl className="space-y-3">
            <Meta label="Requester">{ticket.requester.full_name}</Meta>
            <Meta label="Assigned to">{ticket.assignee ? ticket.assignee.full_name : <span className="text-neutral-500">Not yet assigned</span>}</Meta>
            <Meta label="Category">{ticket.category}</Meta>
            {staff && ticket.sla && <Meta label="SLA"><SlaBadge sla={ticket.sla} /></Meta>}
            <Meta label="Created">{formatDateTime(ticket.created_at)}</Meta>
            <Meta label="Last updated">{formatDateTime(ticket.updated_at)}</Meta>
            {ticket.resolved_at && <Meta label="Resolved">{formatDateTime(ticket.resolved_at)}</Meta>}
          </dl>
        </aside>
      </div>
    </>
  )
}
