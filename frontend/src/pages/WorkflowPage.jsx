import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { Tag } from '../components/Badges'
import Pagination from '../components/Pagination'
import RunSteps from '../components/RunSteps'
import { Alert, EmptyState, ErrorState, Loading, PageHeader, Spinner } from '../components/States'
import { useFetch } from '../hooks/useFetch'
import { RUN_STATUS, WORKFLOW_LABEL } from '../lib/constants'
import { formatDateTime } from '../lib/format'

const LIMIT = 15

function RunsTab({ admin }) {
  const [filters, setFilters] = useState({ workflow: '', status: '' })
  const [offset, setOffset] = useState(0)
  const [openId, setOpenId] = useState(null)
  const [busy, setBusy] = useState('')
  const [flash, setFlash] = useState(null)
  const { data, error, loading, reload } = useFetch(() => api.get('/workflow/runs', { ...filters, limit: LIMIT, offset }), [filters, offset])

  const set = (key) => (e) => {
    setFilters((f) => ({ ...f, [key]: e.target.value }))
    setOffset(0)
  }

  async function act(label, fn) {
    setBusy(label)
    setFlash(null)
    try {
      setFlash({ tone: 'success', text: await fn() })
      reload()
    } catch (err) {
      setFlash({ tone: 'error', text: err.message })
    } finally {
      setBusy('')
    }
  }

  const checkNow = () =>
    act('check', async () => {
      const r = await api.post('/workflow/sla-check')
      return `SLA check done: ${r.breaches} breach(es), ${r.warnings} warning(s), ${r.retried} retried, ${r.resumed} resumed, ${r.expired} expired.`
    })
  const retry = (run) =>
    act(run.run_id, async () => {
      const r = await api.post(`/workflow/runs/${run.run_id}/retry`)
      return `Run restarted: now ${r.status}.`
    })

  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <div>
          <label className="label" htmlFor="f-workflow">Workflow</label>
          <select id="f-workflow" className="field" value={filters.workflow} onChange={set('workflow')}>
            <option value="">All</option>
            {Object.entries(WORKFLOW_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="f-status">Status</label>
          <select id="f-status" className="field" value={filters.status} onChange={set('status')}>
            <option value="">All</option>
            {Object.entries(RUN_STATUS).map(([v, [l]]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </div>
        {admin && (
          <button type="button" className="btn btn-outline btn-sm ml-auto" disabled={busy !== ''} onClick={checkNow}>
            {busy === 'check' && <Spinner className="h-4 w-4" />}Run SLA check now
          </button>
        )}
      </div>
      {flash && <div className="mb-4"><Alert tone={flash.tone}>{flash.text}</Alert></div>}
      {error && <ErrorState error={error} onRetry={reload} />}
      {!error && (loading && !data ? <Loading label="Loading runs…" /> : data && (
        <div className="card">
          {data.items.length === 0 ? (
            <EmptyState title="No workflow runs yet">Runs appear here when tickets are created or the SLA clock acts.</EmptyState>
          ) : (
            <ul>
              {data.items.map((run) => {
                const [label, tone] = RUN_STATUS[run.status] ?? [run.status, 'neutral']
                const open = openId === run.run_id
                return (
                  <li key={run.run_id} className="border-b border-neutral-200 last:border-0">
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3">
                      <button
                        type="button"
                        className="cursor-pointer text-left text-sm font-medium hover:underline"
                        aria-expanded={open}
                        onClick={() => setOpenId(open ? null : run.run_id)}
                      >
                        {open ? '▾' : '▸'} {WORKFLOW_LABEL[run.workflow] ?? run.workflow}
                      </button>
                      <Link to={`/tickets/${run.ticket_id}`} className="text-sm text-carbon-blue hover:underline">
                        {run.ticket_number}: {run.ticket_title}
                      </Link>
                      <Tag tone={tone}>{label}</Tag>
                      <span className="text-xs text-neutral-600">
                        {formatDateTime(run.started_at)} · {run.trigger.replaceAll('_', ' ')}
                        {run.attempt > 1 && ` · attempt ${run.attempt}`}
                        {run.duration_ms != null && ` · ${run.duration_ms} ms`}
                      </span>
                      {admin && run.status === 'failed' && (
                        <button type="button" className="btn btn-outline btn-sm ml-auto" disabled={busy !== ''} onClick={() => retry(run)}>
                          {busy === run.run_id && <Spinner className="h-4 w-4" />}Retry
                        </button>
                      )}
                    </div>
                    {run.outcome && !open && <p className="px-4 pb-3 text-xs text-neutral-600">{run.outcome}</p>}
                    {open && <div className="bg-neutral-50 px-4 py-3"><RunSteps runId={run.run_id} /></div>}
                  </li>
                )
              })}
            </ul>
          )}
          <Pagination total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
        </div>
      ))}
    </>
  )
}

function ApprovalCard({ approval, onDone }) {
  const [mode, setMode] = useState('')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function decide(kind) {
    setBusy(true)
    setError('')
    try {
      await api.post(`/workflow/approvals/${approval.id}/${kind}`, { reason: reason.trim() || null })
      onDone(kind === 'approve' ? 'Approved. The workflow resumed.' : 'Rejected. Nothing was changed.')
    } catch (err) {
      setError(err.message)
      onDone(null)
    } finally {
      setBusy(false)
    }
  }

  return (
    <li className="card p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Tag tone="yellow">{approval.action === 'escalate_critical' ? 'Escalate to Critical' : 'Reassign ticket'}</Tag>
        <Link to={`/tickets/${approval.ticket_id}`} className="text-sm text-carbon-blue hover:underline">
          {approval.ticket_number}: {approval.ticket_title}
        </Link>
      </div>
      <p className="mt-2 text-sm">{approval.summary}</p>
      <p className="mt-1 text-xs text-neutral-600">Requested {formatDateTime(approval.requested_at)} · expires {formatDateTime(approval.expires_at)}</p>
      {error && <div className="mt-2"><Alert tone="error">{error}</Alert></div>}
      {mode === '' ? (
        <div className="mt-3 flex gap-2">
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setMode('approve')}>Approve…</button>
          <button type="button" className="btn btn-outline btn-sm text-red-700" onClick={() => setMode('reject')}>Reject…</button>
        </div>
      ) : (
        <div className="mt-3 space-y-2">
          <label className="label" htmlFor={`reason-${approval.id}`}>{mode === 'reject' ? 'Reason (required)' : 'Note (optional)'}</label>
          <input id={`reason-${approval.id}`} className="field" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
          <div className="flex gap-2">
            <button type="button" className="btn btn-primary btn-sm" disabled={busy || (mode === 'reject' && reason.trim().length < 3)} onClick={() => decide(mode)}>
              {busy && <Spinner className="h-4 w-4" />}Confirm {mode}
            </button>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => setMode('')}>Cancel</button>
          </div>
        </div>
      )}
    </li>
  )
}

const APPROVAL_TONE = { approved: 'green', rejected: 'red', expired: 'neutral', pending: 'yellow' }

function ApprovalsTab() {
  const { data, error, reload } = useFetch(() => api.get('/workflow/approvals', { limit: 100 }), [])
  const [flash, setFlash] = useState('')
  if (error) return <ErrorState error={error} onRetry={reload} />
  if (!data) return <Loading label="Loading approvals…" />
  const pending = data.filter((a) => a.status === 'pending')
  const decided = data.filter((a) => a.status !== 'pending')
  return (
    <>
      {flash && <div className="mb-4"><Alert tone="success">{flash}</Alert></div>}
      <h2 className="mb-2 text-sm font-semibold">Waiting for a decision ({pending.length})</h2>
      {pending.length === 0 ? (
        <div className="card mb-6">
          <EmptyState title="Nothing to approve">Escalations to Critical and reassignments of assigned tickets will wait here.</EmptyState>
        </div>
      ) : (
        <ul className="mb-6 space-y-3">
          {pending.map((a) => (
            <ApprovalCard key={a.id} approval={a} onDone={(msg) => { if (msg) setFlash(msg); reload() }} />
          ))}
        </ul>
      )}
      {decided.length > 0 && (
        <>
          <h2 className="mb-2 text-sm font-semibold">Decided</h2>
          <ul className="card">
            {decided.map((a) => (
              <li key={a.id} className="border-b border-neutral-200 px-4 py-3 text-sm last:border-0">
                <div className="flex flex-wrap items-center gap-2">
                  <Tag tone={APPROVAL_TONE[a.status]}>{a.status}</Tag>
                  <span>{a.summary}</span>
                </div>
                <p className="mt-1 text-xs text-neutral-600">
                  {a.decided_by ? `By ${a.decided_by.full_name}` : 'No decision'} · {formatDateTime(a.decided_at)}
                  {a.reason && ` · "${a.reason}"`}
                  {a.result && ` · ${a.result}`}
                </p>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  )
}

export default function WorkflowPage() {
  const { user } = useAuth()
  const admin = user.role === 'admin'
  const [tab, setTab] = useState('runs')
  return (
    <>
      <PageHeader
        title={admin ? 'Workflow and approvals' : 'Workflow history'}
        subtitle="What the automation did to tickets, step by step. Everything runs locally; nothing is sent outside this system."
      />
      {admin && (
        <div role="tablist" aria-label="Workflow sections" className="mb-4 flex gap-1 border-b border-neutral-200">
          {[['runs', 'Runs'], ['approvals', 'Approvals']].map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              id={`tab-${id}`}
              aria-selected={tab === id}
              aria-controls={`panel-${id}`}
              className={`cursor-pointer border-b-2 px-4 py-2 text-sm ${tab === id ? 'border-carbon-blue font-medium' : 'border-transparent text-neutral-600'}`}
              onClick={() => setTab(id)}
            >
              {label}
            </button>
          ))}
        </div>
      )}
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {tab === 'runs' || !admin ? <RunsTab admin={admin} /> : <ApprovalsTab />}
      </div>
    </>
  )
}
