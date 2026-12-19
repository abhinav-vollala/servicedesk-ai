import { useState } from 'react'
import { api } from '../api/client'
import { Tag } from '../components/Badges'
import { Alert, EmptyState, ErrorState, Loading, PageHeader, Spinner } from '../components/States'
import { useFetch } from '../hooks/useFetch'
import { CATEGORIES, PRIORITIES } from '../lib/constants'

const ORDER = ['Critical', 'High', 'Medium', 'Low']

function SlaForm() {
  const { data, error, reload } = useFetch(() => api.get('/automation/sla'), [])
  const [draft, setDraft] = useState(null)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)
  if (error) return <ErrorState error={error} onRetry={reload} />
  if (!data) return <Loading label="Loading SLA hours…" />
  const hours = draft ?? data.hours

  async function save(e) {
    e.preventDefault()
    setBusy(true)
    setMsg(null)
    try {
      const body = Object.fromEntries(ORDER.map((p) => [p, Number(hours[p])]))
      await api.put('/automation/sla', { hours: body })
      setDraft(null)
      reload()
      setMsg({ tone: 'success', text: 'SLA hours saved. They apply to windows calculated from now on.' })
    } catch (err) {
      setMsg({ tone: 'error', text: err.message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={save} className="card mb-6 p-4" noValidate>
      <h2 className="text-sm font-semibold">SLA: hours allowed to resolve a ticket</h2>
      <p className="mt-1 text-xs text-neutral-600">
        {data.customised ? 'Custom values.' : 'Built-in demo defaults (not an industry standard).'} The clock pauses while a ticket is Waiting.
      </p>
      {msg && <div className="mt-3"><Alert tone={msg.tone}>{msg.text}</Alert></div>}
      <div className="mt-3 grid gap-3 sm:grid-cols-5">
        {ORDER.map((p) => (
          <div key={p}>
            <label className="label" htmlFor={`sla-${p}`}>{p}</label>
            <input id={`sla-${p}`} type="number" min={1} max={720} className="field" value={hours[p]} onChange={(e) => setDraft({ ...hours, [p]: e.target.value })} />
          </div>
        ))}
        <div className="flex items-end">
          <button type="submit" className="btn btn-primary w-full" disabled={busy || draft === null}>
            {busy && <Spinner className="h-4 w-4" />}Save hours
          </button>
        </div>
      </div>
    </form>
  )
}

function describeConditions(c) {
  const parts = []
  if (c.categories?.length) parts.push(`category is ${c.categories.join(' or ')}`)
  if (c.priorities?.length) parts.push(`priority is ${c.priorities.join(' or ')}`)
  if (c.keywords?.length) parts.push(`text has ${c.keywords.map((k) => `"${k}"`).join(' or ')}`)
  return parts.length ? parts.join(' and ') : 'any ticket'
}

const EMPTY_FORM = { kind: 'routing', name: '', position: 100, categories: [], priorities: [], keywords: '', assign: 'least_loaded', agent_id: '', set_priority: 'High' }

function NewRuleForm({ agents, onCreated }) {
  const [f, setF] = useState(EMPTY_FORM)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const toggle = (key, value) =>
    setF((v) => ({ ...v, [key]: v[key].includes(value) ? v[key].filter((x) => x !== value) : [...v[key], value] }))

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    const conditions = {
      categories: f.categories,
      priorities: f.priorities,
      keywords: f.keywords.split(',').map((k) => k.trim()).filter(Boolean),
    }
    let action = { assign: 'least_loaded' }
    if (f.kind === 'priority') action = { set_priority: f.set_priority }
    else if (f.assign === 'agent') action = { assign: 'agent', agent_id: Number(f.agent_id) }
    try {
      await api.post('/automation/rules', { kind: f.kind, name: f.name, position: Number(f.position), conditions, action })
      setF(EMPTY_FORM)
      onCreated('Rule added.')
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const incomplete = f.name.trim().length < 2 || (f.kind === 'routing' && f.assign === 'agent' && !f.agent_id)

  return (
    <form onSubmit={submit} className="card mt-6 space-y-3 p-4" noValidate>
      <h2 className="text-sm font-semibold">Add a rule</h2>
      <p className="text-xs text-neutral-600">
        Rules are checked in order (lowest position first). All the conditions you tick or fill in must match; leave them empty to match every ticket. A rule never overrides something a person set.
      </p>
      {error && <Alert tone="error">{error}</Alert>}
      <div className="grid gap-3 sm:grid-cols-3">
        <div>
          <label className="label" htmlFor="r-kind">Type</label>
          <select id="r-kind" className="field" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
            <option value="routing">Routing (who gets the ticket)</option>
            <option value="priority">Priority (how urgent)</option>
          </select>
        </div>
        <div>
          <label className="label" htmlFor="r-name">Name</label>
          <input id="r-name" className="field" value={f.name} maxLength={120} onChange={(e) => setF({ ...f, name: e.target.value })} />
        </div>
        <div>
          <label className="label" htmlFor="r-pos">Position</label>
          <input id="r-pos" type="number" min={0} className="field" value={f.position} onChange={(e) => setF({ ...f, position: e.target.value })} />
        </div>
      </div>
      <fieldset>
        <legend className="label">When the category is</legend>
        <div className="flex flex-wrap gap-3 text-sm">
          {CATEGORIES.map((c) => (
            <label key={c} className="flex items-center gap-1"><input type="checkbox" checked={f.categories.includes(c)} onChange={() => toggle('categories', c)} />{c}</label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend className="label">and the priority is</legend>
        <div className="flex flex-wrap gap-3 text-sm">
          {PRIORITIES.map((p) => (
            <label key={p} className="flex items-center gap-1"><input type="checkbox" checked={f.priorities.includes(p)} onChange={() => toggle('priorities', p)} />{p}</label>
          ))}
        </div>
      </fieldset>
      <div>
        <label className="label" htmlFor="r-kw">and the ticket text contains any of these words (comma separated)</label>
        <input id="r-kw" className="field" value={f.keywords} onChange={(e) => setF({ ...f, keywords: e.target.value })} />
      </div>
      {f.kind === 'routing' ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="label" htmlFor="r-assign">Then assign to</label>
            <select id="r-assign" className="field" value={f.assign} onChange={(e) => setF({ ...f, assign: e.target.value })}>
              <option value="least_loaded">The least-loaded agent</option>
              <option value="agent">A specific agent</option>
            </select>
          </div>
          {f.assign === 'agent' && (
            <div>
              <label className="label" htmlFor="r-agent">Agent</label>
              <select id="r-agent" className="field" value={f.agent_id} onChange={(e) => setF({ ...f, agent_id: e.target.value })}>
                <option value="">Choose…</option>
                {agents.map((a) => <option key={a.id} value={a.id}>{a.full_name}</option>)}
              </select>
            </div>
          )}
        </div>
      ) : (
        <div className="max-w-xs">
          <label className="label" htmlFor="r-prio">Then set the priority to</label>
          <select id="r-prio" className="field" value={f.set_priority} onChange={(e) => setF({ ...f, set_priority: e.target.value })}>
            {PRIORITIES.map((p) => <option key={p}>{p}</option>)}
          </select>
        </div>
      )}
      <button type="submit" className="btn btn-primary" disabled={busy || incomplete}>
        {busy && <Spinner className="h-4 w-4" />}Add rule
      </button>
    </form>
  )
}

export default function AutomationPage() {
  const rules = useFetch(() => api.get('/automation/rules'), [])
  const agents = useFetch(() => api.get('/users/agents'), [])
  const [flash, setFlash] = useState(null)
  const [busyId, setBusyId] = useState(null)
  const agentName = (id) => agents.data?.find((a) => a.id === id)?.full_name ?? `agent #${id}`

  async function act(id, fn, text) {
    setBusyId(id)
    setFlash(null)
    try {
      await fn()
      setFlash({ tone: 'success', text })
      rules.reload()
    } catch (err) {
      setFlash({ tone: 'error', text: err.message })
    } finally {
      setBusyId(null)
    }
  }

  const actionText = (r) => {
    if (r.kind === 'priority') return `set the priority to ${r.action.set_priority}`
    return r.action.assign === 'agent' ? `assign to ${agentName(r.action.agent_id)}` : 'assign to the least-loaded agent'
  }

  return (
    <>
      <PageHeader
        title="Automation rules"
        subtitle="Local rules for routing, priority and SLA. They run when a ticket is created and never override a decision a person made."
      />
      <SlaForm />
      {flash && <div className="mb-4"><Alert tone={flash.tone}>{flash.text}</Alert></div>}
      {rules.error && <ErrorState error={rules.error} onRetry={rules.reload} />}
      {!rules.error && (!rules.data ? <Loading label="Loading rules…" /> : (
        <section className="card" aria-label="Rules">
          <div className="flex items-center justify-between border-b border-neutral-200 px-4 py-3">
            <h2 className="text-sm font-semibold">Rules ({rules.data.length})</h2>
            {rules.data.length === 0 && (
              <button
                type="button"
                className="btn btn-outline btn-sm"
                disabled={busyId === 'starter'}
                onClick={() => act('starter', () => api.post('/automation/rules/starter'), 'Starter rules added.')}
              >
                Add starter rules
              </button>
            )}
          </div>
          {rules.data.length === 0 ? (
            <EmptyState title="No rules yet">
              Without a routing rule, new tickets stay unassigned and admins are told. Add the starter rules or create your own below.
            </EmptyState>
          ) : (
            <ul>
              {rules.data.map((r) => (
                <li key={r.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-neutral-200 px-4 py-3 text-sm last:border-0">
                  <Tag tone={r.kind === 'routing' ? 'blue' : 'yellow'}>{r.kind}</Tag>
                  <div className="min-w-0 flex-1">
                    <p className="font-medium">{r.name} <span className="font-normal text-neutral-500">· position {r.position}</span></p>
                    <p className="text-xs text-neutral-600">If {describeConditions(r.conditions)}, then {actionText(r)}.</p>
                  </div>
                  <label className="flex items-center gap-1 text-xs">
                    <input
                      type="checkbox"
                      checked={r.enabled}
                      disabled={busyId === r.id}
                      onChange={(e) => act(r.id, () => api.patch(`/automation/rules/${r.id}`, { enabled: e.target.checked }), e.target.checked ? 'Rule enabled.' : 'Rule disabled.')}
                    />
                    Enabled
                  </label>
                  <button type="button" className="btn btn-outline btn-sm text-red-700" disabled={busyId === r.id} onClick={() => act(r.id, () => api.delete(`/automation/rules/${r.id}`), 'Rule deleted.')}>
                    Delete
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      ))}
      <NewRuleForm agents={agents.data ?? []} onCreated={(text) => { setFlash({ tone: 'success', text }); rules.reload() }} />
    </>
  )
}
