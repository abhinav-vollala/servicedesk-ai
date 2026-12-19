import { useState } from 'react'
import { api } from '../api/client'
import { useFetch } from '../hooks/useFetch'
import { RUN_STATUS, WORKFLOW_LABEL } from '../lib/constants'
import { formatDateTime } from '../lib/format'
import { Tag } from './Badges'
import RunSteps from './RunSteps'
import { Alert, ErrorState, Loading, Spinner } from './States'

// Staff only: what automation did to THIS ticket.
export default function WorkflowPanel({ ticket, onChanged }) {
  const { data, error, loading, reload } = useFetch(
    () => api.get('/workflow/runs', { ticket_id: ticket.id, limit: 10 }),
    [ticket.id, ticket.updated_at, ticket.comments.length],
  )
  const [openId, setOpenId] = useState(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  async function rerun() {
    setBusy(true)
    setErr('')
    try {
      await api.post(`/tickets/${ticket.id}/automation/run`)
      await onChanged('Automation re-run. Anything a person set was left alone.')
      reload()
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card p-4" aria-label="Workflow history for this ticket">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold">Automation history</h2>
        <button type="button" className="btn btn-outline btn-sm" disabled={busy} onClick={rerun}>
          {busy && <Spinner className="h-4 w-4" />}Re-run automation
        </button>
      </div>
      {err && <div className="mt-3"><Alert tone="error">{err}</Alert></div>}
      {error && <div className="mt-3"><ErrorState error={error} onRetry={reload} /></div>}
      {loading && !data && <Loading label="Loading…" />}
      {data && data.items.length === 0 && <p className="mt-3 text-sm text-neutral-600">No automation has run on this ticket.</p>}
      {data && data.items.length > 0 && (
        <ul className="mt-3 space-y-2">
          {data.items.map((run) => {
            const [label, tone] = RUN_STATUS[run.status] ?? [run.status, 'neutral']
            const open = openId === run.run_id
            return (
              <li key={run.run_id} className="border border-neutral-200 p-2">
                <button type="button" className="flex w-full cursor-pointer flex-wrap items-center gap-2 text-left text-sm" aria-expanded={open} onClick={() => setOpenId(open ? null : run.run_id)}>
                  <span>{open ? '▾' : '▸'}</span>
                  <span className="font-medium">{WORKFLOW_LABEL[run.workflow] ?? run.workflow}</span>
                  <Tag tone={tone}>{label}</Tag>
                  <span className="text-xs text-neutral-600">{formatDateTime(run.started_at)}</span>
                </button>
                {open && <div className="mt-2"><RunSteps runId={run.run_id} /></div>}
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
