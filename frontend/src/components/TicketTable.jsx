import { Link } from 'react-router-dom'
import { formatDateTime } from '../lib/format'
import { PriorityBadge, StatusBadge, Tag } from './Badges'

// Shared by the Tickets page and the dashboards. `staff` adds the requester/assignee columns.
export default function TicketTable({ tickets, staff = false }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead className="border-b border-neutral-200 bg-neutral-50">
          <tr>
            <th className="th" scope="col">Ticket</th>
            <th className="th hidden sm:table-cell" scope="col">Status</th>
            <th className="th hidden sm:table-cell" scope="col">Priority</th>
            <th className="th hidden md:table-cell" scope="col">Category</th>
            {staff && <th className="th hidden lg:table-cell" scope="col">Requester</th>}
            {staff && <th className="th hidden lg:table-cell" scope="col">Assignee</th>}
            <th className="th hidden md:table-cell" scope="col">Created</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-neutral-100">
          {tickets.map((t) => (
            <tr key={t.id} className="hover:bg-neutral-50">
              <td className="td">
                <Link to={`/tickets/${t.id}`} className="font-medium text-carbon-blue hover:underline">
                  {t.ticket_number}
                </Link>
                <span className="ml-2">{t.title}</span>
                {t.escalated && <span className="ml-2"><Tag tone="red">Escalated</Tag></span>}
                {/* Small screens: badges move under the title instead of taking their own columns. */}
                <div className="mt-2 flex gap-2 sm:hidden">
                  <StatusBadge status={t.status} />
                  <PriorityBadge priority={t.priority} />
                </div>
              </td>
              <td className="td hidden sm:table-cell"><StatusBadge status={t.status} /></td>
              <td className="td hidden sm:table-cell"><PriorityBadge priority={t.priority} /></td>
              <td className="td hidden md:table-cell">{t.category}</td>
              {staff && <td className="td hidden lg:table-cell">{t.requester.full_name}</td>}
              {staff && (
                <td className="td hidden lg:table-cell">
                  {t.assignee ? t.assignee.full_name : <span className="text-neutral-500">Unassigned</span>}
                </td>
              )}
              <td className="td hidden whitespace-nowrap md:table-cell">{formatDateTime(t.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
