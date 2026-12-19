import { Link } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import BarList from '../components/BarList'
import StatCard from '../components/StatCard'
import { EmptyState, ErrorState, Loading, PageHeader } from '../components/States'
import TicketTable from '../components/TicketTable'
import { useFetch } from '../hooks/useFetch'
import { CATEGORIES, PRIORITIES, STATUSES } from '../lib/constants'
import { formatHours } from '../lib/format'

const q = (key, value) => `/tickets?${key}=${encodeURIComponent(value)}`

export default function DashboardPage() {
  const { user } = useAuth()
  const staff = user.role !== 'employee'
  const stats = useFetch(() => api.get('/tickets/stats'), [])
  const recent = useFetch(() => api.get('/tickets', { limit: staff ? 8 : 5 }), [staff])

  const subtitle = {
    employee: 'Your support requests at a glance.',
    agent: 'Your queue and the tickets waiting for an owner.',
    admin: 'Support activity across the organisation.',
  }[user.role]

  if (stats.error) return <ErrorState error={stats.error} onRetry={stats.reload} />
  if (!stats.data) return <Loading label="Loading dashboard…" />
  const s = stats.data

  return (
    <>
      <PageHeader
        title={`Welcome, ${user.full_name.split(' ')[0]}`}
        subtitle={subtitle}
        actions={user.role === 'employee' && <Link to="/tickets/new" className="btn btn-primary">Report an issue</Link>}
      />

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        {user.role === 'employee' && (
          <>
            <StatCard label="My tickets" value={s.total} />
            <StatCard label="Still open" value={s.open} />
            <StatCard label="Resolved" value={s.resolved} />
            <StatCard label="Avg. time to resolve" value={formatHours(s.avg_resolution_hours)} />
          </>
        )}
        {user.role === 'agent' && (
          <>
            <StatCard label="Open in my queue" value={s.open} hint="Assigned to me or unassigned" />
            <StatCard label="Critical / High (open)" value={s.critical_or_high_open} />
            <StatCard label="Unassigned" value={s.unassigned} hint="Waiting for an owner" />
            <StatCard label="Escalated" value={s.escalated} />
            <StatCard label="SLA breached" value={s.sla_breached} hint="Open tickets past their SLA" />
            <StatCard label="SLA at risk" value={s.sla_at_risk} hint="75% of the time used" />
          </>
        )}
        {user.role === 'admin' && (
          <>
            <StatCard label="Total tickets" value={s.total} />
            <StatCard label="Open" value={s.open} />
            <StatCard label="Resolved" value={s.resolved} />
            <StatCard label="Critical / High (open)" value={s.critical_or_high_open} />
            <StatCard label="Escalated" value={s.escalated} />
            <StatCard label="Unassigned" value={s.unassigned} />
            <StatCard label="SLA breached" value={s.sla_breached} hint="Open tickets past their SLA" />
            <StatCard label="SLA at risk" value={s.sla_at_risk} hint="75% of the time used" />
            <StatCard label="Avg. time to resolve" value={formatHours(s.avg_resolution_hours)} />
          </>
        )}
      </div>

      {staff && s.total > 0 && (
        <div className="mt-6 grid gap-4 lg:grid-cols-3">
          <BarList title="By status" items={STATUSES.map(([v, label]) => ({ label, value: s.by_status[v], to: q('status', v) }))} />
          <BarList title="By priority" items={PRIORITIES.map((p) => ({ label: p, value: s.by_priority[p], to: q('priority', p) }))} />
          <BarList title="By category" items={CATEGORIES.map((c) => ({ label: c, value: s.by_category[c], to: q('category', c) }))} />
        </div>
      )}

      <section className="card mt-6" aria-label="Recent tickets">
        <div className="flex items-center justify-between border-b border-neutral-200 px-4 py-3">
          <h2 className="text-sm font-semibold">{staff ? 'Recent support activity' : 'Recent tickets'}</h2>
          <Link to="/tickets" className="text-sm text-carbon-blue hover:underline">View all</Link>
        </div>
        {recent.error && <ErrorState error={recent.error} onRetry={recent.reload} />}
        {!recent.error && !recent.data && <Loading />}
        {recent.data && recent.data.items.length === 0 && (
          <EmptyState
            title="No tickets yet"
            action={user.role === 'employee' && <Link to="/tickets/new" className="btn btn-primary">Report an issue</Link>}
          >
            {user.role === 'employee' ? 'When you report an issue it will show up here.' : 'New tickets will appear here.'}
          </EmptyState>
        )}
        {recent.data && recent.data.items.length > 0 && <TicketTable tickets={recent.data.items} staff={staff} />}
      </section>
    </>
  )
}
