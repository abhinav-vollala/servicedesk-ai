import { useState } from 'react'
import { api } from '../api/client'
import { Tag } from './Badges'
import { Alert, ErrorState, Loading, Spinner } from './States'
import { useFetch } from '../hooks/useFetch'

const pct = (x) => `${Math.round(x * 100)}%`
const pageLabel = (page) => (page == null ? 'text file' : `page ${page}`)

const STATUS_TONE = { pending: 'blue', approved: 'blue', edited: 'blue', rejected: 'red', superseded: 'neutral' }
const STATUS_LABEL = {
  pending: 'Awaiting review',
  approved: 'Approved and published',
  edited: 'Edited, then published',
  rejected: 'Rejected',
  superseded: 'Replaced by a newer draft',
}

function Section({ title, children, hint }) {
  return (
    <section className="border-t border-neutral-200 pt-4 first:border-t-0 first:pt-0">
      <h3 className="text-sm font-semibold">{title}</h3>
      {hint && <p className="mt-0.5 text-xs text-neutral-600">{hint}</p>}
      <div className="mt-2">{children}</div>
    </section>
  )
}

function TriageRow({ label, current, value, confidence, confident, explanation, onApply, busy }) {
  const same = current === value
  return (
    <div className="border border-neutral-200 p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs text-neutral-600">{label}</span>
        <strong>{value}</strong>
        <Tag tone={confident ? 'blue' : 'yellow'}>
          {confident ? `Confidence ${pct(confidence)}` : 'Low confidence: decide yourself'}
        </Tag>
        {same && <span className="text-xs text-neutral-600">(matches the current value)</span>}
      </div>
      <p className="mt-1 text-neutral-700">{explanation}</p>
      {confident && !same && (
        <button type="button" className="btn btn-outline btn-sm mt-2" disabled={busy} onClick={onApply}>
          Apply {label.toLowerCase()}
        </button>
      )}
    </div>
  )
}

function ReplyDraft({ ticket, bundle, onChanged, reload }) {
  const pending = bundle.suggestions.find((s) => s.status === 'pending')
  // Edits and the open confirmation panel belong to ONE draft: when a different draft arrives
  // (generated or regenerated) they are ignored, so stale edits can never be published by mistake.
  const [edit, setEdit] = useState({ id: null, text: '' })
  const [panel, setPanel] = useState({ id: null, mode: '' }) // mode: '' | 'approve' | 'reject'
  const text = pending && edit.id === pending.id ? edit.text : pending?.draft_text ?? ''
  const setText = (value) => setEdit({ id: pending?.id ?? null, text: value })
  const mode = pending && panel.id === pending.id ? panel.mode : ''
  const setMode = (value) => setPanel({ id: pending?.id ?? null, mode: value })
  const [hint, setHint] = useState('')
  const [tone, setTone] = useState('standard')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [reason, setReason] = useState('')
  const [copied, setCopied] = useState(false)

  async function run(name, fn, message) {
    setBusy(name)
    setError('')
    try {
      await fn()
      setMode('')
      setReason('')
      reload() // always refresh the assist data: a reject changes drafts but not the ticket itself
      if (message) await onChanged(message)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy('')
    }
  }

  const generate = () => run('generate', () => api.post(`/tickets/${ticket.id}/assist/reply`, { hint: hint.trim() || null, tone }))
  const approve = () =>
    run('approve', () => api.post(`/tickets/${ticket.id}/suggestions/${pending.id}/approve`, { text }), 'Reply published as a public comment.')
  const reject = () =>
    run('reject', () => api.post(`/tickets/${ticket.id}/suggestions/${pending.id}/reject`, { reason }), 'Draft rejected. Nothing was sent.')

  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      setError('Copy was blocked by the browser. Select the text and copy it manually.')
    }
  }

  const edited = pending && text.trim() !== pending.draft_text.trim()
  return (
    <div>
      {error && <div className="mb-2"><Alert tone="error">{error}</Alert></div>}
      {!pending && (
        <p className="mb-2 text-sm text-neutral-600">No draft yet. A draft is only a suggestion: it is never sent until you approve it.</p>
      )}
      {pending && (
        <>
          {!pending.grounded && pending.note && <div className="mb-2"><Alert tone="warning">{pending.note}</Alert></div>}
          {pending.grounded && (
            <p className="mb-2 text-xs text-neutral-600">
              Built from: {pending.citations.map((c) => `${c.document_name} (${pageLabel(c.page_number)})`).join(', ')}
            </p>
          )}
          <label className="label" htmlFor="draft-text">Draft reply (you can edit it)</label>
          <textarea id="draft-text" className="field" rows={12} maxLength={5000} value={text} disabled={busy !== ''} onChange={(e) => setText(e.target.value)} />
          {edited && <p className="mt-1 text-xs text-neutral-600">Edited: your wording will be published, not the original draft.</p>}
        </>
      )}

      {mode === 'approve' && pending && (
        <div className="mt-3 border-l-4 border-carbon-blue bg-blue-50 p-3 text-sm" role="alertdialog" aria-label="Confirm publishing">
          <p>
            This posts the text above as a <strong>public comment</strong>. The employee will see it, under your name. It cannot be unsent.
          </p>
          <div className="mt-2 flex gap-2">
            <button type="button" className="btn btn-primary btn-sm" disabled={busy !== '' || !text.trim()} onClick={approve}>
              {busy === 'approve' && <Spinner className="h-4 w-4" />}Yes, publish it
            </button>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => setMode('')}>Cancel</button>
          </div>
        </div>
      )}
      {mode === 'reject' && pending && (
        <div className="mt-3 border-l-4 border-red-600 bg-red-50 p-3 text-sm">
          <label className="label" htmlFor="reject-reason">Why is this draft not suitable? (recorded)</label>
          <input id="reject-reason" className="field" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
          <div className="mt-2 flex gap-2">
            <button type="button" className="btn btn-danger btn-sm" disabled={busy !== '' || reason.trim().length < 3} onClick={reject}>
              {busy === 'reject' && <Spinner className="h-4 w-4" />}Reject draft
            </button>
            <button type="button" className="btn btn-outline btn-sm" onClick={() => setMode('')}>Cancel</button>
          </div>
        </div>
      )}

      {pending && ticket.status === 'closed' && (
        <p className="mt-3 text-xs text-amber-800">This ticket is closed, so this draft cannot be published. Reopen the ticket to approve it, or reject the draft.</p>
      )}
      {pending && mode === '' && (
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" className="btn btn-primary btn-sm" disabled={busy !== '' || !text.trim() || ticket.status === 'closed'} onClick={() => setMode('approve')}
            title={ticket.status === 'closed' ? 'This ticket is closed. Reopen it to publish a reply.' : undefined}>
            Approve and publish…
          </button>
          <button type="button" className="btn btn-outline btn-sm" disabled={busy !== ''} onClick={copy}>{copied ? 'Copied' : 'Copy'}</button>
          <button type="button" className="btn btn-outline btn-sm text-red-700" disabled={busy !== ''} onClick={() => setMode('reject')}>Reject…</button>
        </div>
      )}

      <div className="mt-4 grid gap-2 sm:grid-cols-[1fr_9rem_auto] sm:items-end">
        <div>
          <label className="label" htmlFor="draft-hint">Extra detail to improve the draft (optional)</label>
          <input id="draft-hint" className="field" maxLength={300} value={hint} onChange={(e) => setHint(e.target.value)} placeholder="e.g. user is on a Mac" />
        </div>
        <div>
          <label className="label" htmlFor="draft-tone">Length</label>
          <select id="draft-tone" className="field" value={tone} onChange={(e) => setTone(e.target.value)}>
            <option value="standard">Standard</option>
            <option value="concise">Concise</option>
          </select>
        </div>
        <button type="button" className="btn btn-secondary btn-sm" disabled={busy !== ''} onClick={generate}>
          {busy === 'generate' && <Spinner className="h-4 w-4" />}{pending ? 'Regenerate' : 'Generate draft'}
        </button>
      </div>
      {pending && <p className="mt-1 text-xs text-neutral-600">Regenerating replaces the current draft and discards your edits.</p>}

      {bundle.suggestions.filter((s) => s.status !== 'pending').length > 0 && (
        <details className="mt-4 text-sm">
          <summary className="cursor-pointer text-neutral-700">Earlier drafts ({bundle.suggestions.filter((s) => s.status !== 'pending').length})</summary>
          <ul className="mt-2 space-y-1">
            {bundle.suggestions.filter((s) => s.status !== 'pending').map((s) => (
              <li key={s.id} className="flex flex-wrap items-center gap-2">
                <Tag tone={STATUS_TONE[s.status]}>{STATUS_LABEL[s.status]}</Tag>
                <span className="text-xs text-neutral-600">
                  {s.reviewed_by ? `by ${s.reviewed_by.full_name}` : ''}
                  {s.rejection_reason ? ` · reason: ${s.rejection_reason}` : ''}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}

export default function AgentAssist({ ticket, onChanged }) {
  // Re-fetch when the ticket changes (a new comment, a status change, ...).
  const { data, loading, error, reload } = useFetch(() => api.get(`/tickets/${ticket.id}/assist`), [ticket.id, ticket.updated_at, ticket.comments.length])
  const [busy, setBusy] = useState(false)
  const [applyError, setApplyError] = useState('')

  async function applyTriage(which) {
    setBusy(true)
    setApplyError('')
    try {
      await api.post(`/tickets/${ticket.id}/assist/apply-triage`, { [`apply_${which}`]: true })
      await onChanged(`Suggested ${which} applied.`)
    } catch (err) {
      setApplyError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card border-l-4 border-l-carbon-blue p-4" aria-label="Agent assist">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-semibold">Agent assist</h2>
        {data && <span className="text-xs text-neutral-600">{data.ai.mode_label} · deterministic, no language model</span>}
      </div>
      <p className="mt-1 text-xs text-neutral-600">
        Suggestions only. Nothing is sent or changed until you choose to apply or approve it.
      </p>

      {loading && !data && <Loading label="Analysing ticket…" />}
      {error && <div className="mt-3"><ErrorState error={error} onRetry={reload} /></div>}

      {data && (
        <div className="mt-4 space-y-4">
          <Section title="Summary">
            <p className="text-sm">{data.summary}</p>
          </Section>

          <Section title="Suggested triage" hint="Based on the requester's words. Low-confidence suggestions cannot be applied.">
            {applyError && <div className="mb-2"><Alert tone="error">{applyError}</Alert></div>}
            <div className="grid gap-2 md:grid-cols-2">
              <TriageRow
                label="Category" current={ticket.category} value={data.triage.category}
                confidence={data.triage.category_confidence} confident={data.triage.category_confident}
                explanation={data.triage.category_explanation} busy={busy} onApply={() => applyTriage('category')}
              />
              <TriageRow
                label="Priority" current={ticket.priority} value={data.triage.priority}
                confidence={data.triage.priority_confidence} confident={data.triage.priority_confident}
                explanation={data.triage.priority_explanation} busy={busy} onApply={() => applyTriage('priority')}
              />
            </div>
          </Section>

          <Section title="Knowledge base" hint="Quoted from uploaded documents, with the source. Staff-only documents may appear here.">
            {!data.kb.found && <p className="text-sm text-neutral-700">{data.kb.message} Nothing was guessed.</p>}
            {data.kb.found && (
              <>
                <div className="space-y-2">
                  {data.kb.steps.map((s, i) => (
                    <p key={i} className="whitespace-pre-line border-l-2 border-neutral-300 pl-3 text-sm">{s.text}</p>
                  ))}
                </div>
                <ul className="mt-2 space-y-1 text-xs text-neutral-700">
                  {data.kb.articles.map((a) => (
                    <li key={a.n}>
                      <span className="mr-1 inline-flex h-4 min-w-4 items-center justify-center rounded-sm bg-blue-100 px-1 text-blue-900">{a.n}</span>
                      {a.document_name} · {pageLabel(a.page_number)}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </Section>

          <Section title="Similar resolved tickets" hint="Personal details are removed on the server. Shown to staff only.">
            {data.similar.length === 0 && <p className="text-sm text-neutral-700">No similar resolved tickets with a recorded fix.</p>}
            <ul className="space-y-2">
              {data.similar.map((s) => (
                <li key={s.ticket_number} className="border border-neutral-200 p-3 text-sm">
                  <p className="flex flex-wrap items-center gap-2">
                    <strong>{s.ticket_number}</strong> {s.title}
                    <Tag>{s.category}</Tag>
                    <span className="text-xs text-neutral-600">match {pct(s.score)}</span>
                  </p>
                  <p className="mt-1 text-neutral-700"><span className="text-xs text-neutral-600">How it was fixed: </span>{s.resolution}</p>
                </li>
              ))}
            </ul>
          </Section>

          <Section title="Suggested reply" hint="Built only from public knowledge-base documents and the ticket. You review, edit and approve it.">
            <ReplyDraft key={ticket.id} ticket={ticket} bundle={data} onChanged={onChanged} reload={reload} />
          </Section>
        </div>
      )}
    </section>
  )
}
