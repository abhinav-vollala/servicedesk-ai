import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { renderApp, reply, ticketFixture } from '../test/utils'

const sla = { state: 'at_risk', due_at: '2026-12-20T10:00:00Z', remaining_seconds: 3600, paused: false, escalation_level: 1 }
const comments = [
  { id: 1, author: { id: 2, full_name: 'Ravi Agent' }, body: 'Try the wired network.', is_internal: false, created_at: '2026-12-19T10:05:00Z' },
  { id: 2, author: { id: 2, full_name: 'Ravi Agent' }, body: 'VIP customer, careful.', is_internal: true, created_at: '2026-12-19T10:06:00Z' },
]
const staffExtras = { 'GET /tickets/:id/assist': reply(500, { detail: 'assist unavailable' }), 'GET /workflow/runs': { items: [], total: 0, limit: 10, offset: 0 }, 'GET /users/agents': [] }

describe('ticket page for an employee', () => {
  it('shows their ticket and public conversation but none of the staff tools', async () => {
    const app = renderApp({ role: 'employee', route: '/tickets/7', handlers: { 'GET /tickets/:id': ticketFixture({ comments: [comments[0]] }) } })
    expect(await screen.findByRole('heading', { name: 'VPN keeps disconnecting' })).toBeInTheDocument()
    expect(screen.getByText('Try the wired network.')).toBeInTheDocument()
    for (const hidden of [/Ticket actions/, /Agent assist/, /Automation history/, /Re-run automation/, /Internal note/, /^SLA$/]) {
      expect(screen.queryByText(hidden)).not.toBeInTheDocument()
    }
    expect(screen.queryByRole('region', { name: 'Ticket actions' })).not.toBeInTheDocument()
    expect(app.calls.filter((c) => /assist|workflow|automation/.test(c.path))).toEqual([])
  })

  it('can add a comment, and the request cannot ask for an internal note', async () => {
    const app = renderApp({ role: 'employee', route: '/tickets/7', handlers: { 'GET /tickets/:id': ticketFixture(), 'POST /tickets/:id/comments': reply(201, comments[0]) } })
    await userEvent.type(await screen.findByLabelText('Add a comment'), 'Still broken')
    await userEvent.click(screen.getByRole('button', { name: 'Post' }))
    await waitFor(() => expect(app.called('POST', '/tickets/7/comments')).toHaveLength(1))
    expect(app.called('POST', '/tickets/7/comments')[0].body).toEqual({ body: 'Still broken', is_internal: false })
  })

  it('shows a friendly message, not a crash, for a ticket they cannot see', async () => {
    renderApp({ role: 'employee', route: '/tickets/99', handlers: { 'GET /tickets/:id': reply(404, { detail: 'Ticket not found' }) } })
    expect(await screen.findByText(/does not exist, or you do not have access/)).toBeInTheDocument()
  })
})

describe('ticket page for staff', () => {
  const staffTicket = () => ticketFixture({ sla, comments, assignee: { id: 2, full_name: 'Ravi Agent' } })

  it('shows the SLA badge, internal notes, actions and the automation history panel', async () => {
    renderApp({ role: 'agent', route: '/tickets/7', handlers: { 'GET /tickets/:id': staffTicket(), ...staffExtras } })
    expect(await screen.findByText('At risk')).toBeInTheDocument()
    expect(screen.getByText(/escalation level 1/)).toBeInTheDocument()
    expect(screen.getByText('Internal note')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Ticket actions' })).toBeInTheDocument()
    expect(await screen.findByText('No automation has run on this ticket.')).toBeInTheDocument()
  })

  it('an internal note is sent as internal only when the box is ticked', async () => {
    const app = renderApp({ role: 'agent', route: '/tickets/7', handlers: { 'GET /tickets/:id': staffTicket(), 'POST /tickets/:id/comments': reply(201, comments[1]), ...staffExtras } })
    await userEvent.type(await screen.findByLabelText('Add a reply or note'), 'private thought')
    await userEvent.click(screen.getByLabelText(/Internal note \(hidden from the employee\)/))
    await userEvent.click(screen.getByRole('button', { name: 'Post' }))
    await waitFor(() => expect(app.called('POST', '/tickets/7/comments')).toHaveLength(1))
    expect(app.called('POST', '/tickets/7/comments')[0].body).toEqual({ body: 'private thought', is_internal: true })
  })

  it('"Re-run automation" calls the API once and reports success', async () => {
    const app = renderApp({
      role: 'agent', route: '/tickets/7',
      handlers: { 'GET /tickets/:id': staffTicket(), 'POST /tickets/:id/automation/run': reply(201, { run_id: 'r2' }), ...staffExtras },
    })
    await userEvent.click(await screen.findByRole('button', { name: 'Re-run automation' }))
    expect(await screen.findByText(/Automation re-run. Anything a person set was left alone./)).toBeInTheDocument()
    expect(app.called('POST', '/tickets/7/automation/run')).toHaveLength(1)
  })

  it('a conflict on re-run (already running) is shown as an error, not swallowed', async () => {
    renderApp({
      role: 'agent', route: '/tickets/7',
      handlers: { 'GET /tickets/:id': staffTicket(), 'POST /tickets/:id/automation/run': reply(409, { detail: 'Automation is already running for this ticket' }), ...staffExtras },
    })
    await userEvent.click(await screen.findByRole('button', { name: 'Re-run automation' }))
    expect(await screen.findByText(/already running/)).toBeInTheDocument()
  })

  it('changing the status patches only the status field', async () => {
    const app = renderApp({ role: 'agent', route: '/tickets/7', handlers: { 'GET /tickets/:id': staffTicket(), 'PATCH /tickets/:id': ticketFixture({ status: 'waiting' }), ...staffExtras } })
    await userEvent.selectOptions(await screen.findByLabelText('Status'), 'waiting')
    await waitFor(() => expect(app.called('PATCH', '/tickets/7')).toHaveLength(1))
    expect(app.called('PATCH', '/tickets/7')[0].body).toEqual({ status: 'waiting' })
  })
})
