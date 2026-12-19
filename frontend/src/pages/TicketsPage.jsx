import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import Pagination from '../components/Pagination'
import { EmptyState, ErrorState, Loading, PageHeader } from '../components/States'
import TicketTable from '../components/TicketTable'
import { useFetch } from '../hooks/useFetch'
import { CATEGORIES, PRIORITIES, STATUSES, TICKETS_TITLE } from '../lib/constants'

const PAGE_SIZE = 10

export default function TicketsPage() {
  const { user } = useAuth()
  const staff = user.role !== 'employee'
  // Filters live in the URL, so they survive refresh, work with the back button, and can be linked to.
  const [params, setParams] = useSearchParams()
  const status = params.get('status') ?? ''
  const priority = params.get('priority') ?? ''
  const category = params.get('category') ?? ''
  const mine = params.get('mine') === '1'
  const q = params.get('q') ?? ''
  const offset = Number(params.get('offset') ?? 0) || 0

  const [search, setSearch] = useState(q)

  const update = (changes) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        for (const [k, v] of Object.entries(changes)) {
          if (v === '' || v == null || v === false) next.delete(k)
          else next.set(k, v === true ? '1' : v)
        }
        if (!('offset' in changes)) next.delete('offset') // any filter change goes back to page 1
        return next
      },
      { replace: true },
    )

  // Wait for the user to stop typing before searching.
  useEffect(() => {
    if (search === q) return
    const timer = setTimeout(() => update({ q: search.trim() }), 300)
    return () => clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search])

  const { data, loading, error, reload } = useFetch(
    () =>
      api.get('/tickets', {
        status, priority, category, q,
        assignee_id: mine ? user.id : '',
        limit: PAGE_SIZE,
        offset,
      }),
    [status, priority, category, q, mine, offset, user.id],
  )

  const filtered = Boolean(status || priority || category || q || mine)
  const clear = () => {
    setSearch('')
    setParams({}, { replace: true })
  }

  return (
    <>
      <PageHeader
        title={TICKETS_TITLE[user.role]}
        subtitle={data ? `${data.total} ticket${data.total === 1 ? '' : 's'}${filtered ? ' match your filters' : ''}` : ' '}
        actions={user.role === 'employee' && <Link to="/tickets/new" className="btn btn-primary">Report an issue</Link>}
      />

      <div className="card mb-4 grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-5">
        <div className="sm:col-span-2 lg:col-span-2">
          <label className="label" htmlFor="search">Search</label>
          <input id="search" type="search" className="field" placeholder="Title, description or ticket number" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <div>
          <label className="label" htmlFor="f-status">Status</label>
          <select id="f-status" className="field" value={status} onChange={(e) => update({ status: e.target.value })}>
            <option value="">All</option>
            {STATUSES.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="f-priority">Priority</label>
          <select id="f-priority" className="field" value={priority} onChange={(e) => update({ priority: e.target.value })}>
            <option value="">All</option>
            {PRIORITIES.map((p) => <option key={p}>{p}</option>)}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="f-category">Category</label>
          <select id="f-category" className="field" value={category} onChange={(e) => update({ category: e.target.value })}>
            <option value="">All</option>
            {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
          </select>
        </div>
        {user.role === 'agent' && (
          <label className="flex items-center gap-2 text-sm sm:col-span-2 lg:col-span-5">
            <input type="checkbox" checked={mine} onChange={(e) => update({ mine: e.target.checked })} />
            Only tickets assigned to me
          </label>
        )}
      </div>

      <div className="card">
        {error && <ErrorState error={error} onRetry={reload} />}
        {!error && !data && loading && <Loading label="Loading tickets…" />}
        {data && data.items.length === 0 && (
          <EmptyState
            title={filtered ? 'No tickets match your filters' : 'No tickets yet'}
            action={
              filtered ? (
                <button type="button" className="btn btn-outline" onClick={clear}>Clear filters</button>
              ) : (
                user.role === 'employee' && <Link to="/tickets/new" className="btn btn-primary">Report an issue</Link>
              )
            }
          >
            {filtered ? 'Try removing a filter or searching for something else.' : 'Tickets will appear here.'}
          </EmptyState>
        )}
        {data && data.items.length > 0 && (
          <div className={loading ? 'opacity-60 transition-opacity' : ''} aria-busy={loading}>
            <TicketTable tickets={data.items} staff={staff} />
            <Pagination total={data.total} limit={data.limit} offset={data.offset} onChange={(o) => update({ offset: o || '' })} />
          </div>
        )}
      </div>
    </>
  )
}
