import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { renderApp, reply } from '../test/utils'

const run = (over = {}) => ({
  run_id: 'r1', workflow: 'intake', status: 'succeeded', ticket_id: 5, ticket_number: 'TKT-0005', ticket_title: 'VPN drops',
  started_at: '2026-12-19T10:00:00Z', trigger: 'ticket_created', attempt: 1, duration_ms: 42, outcome: 'Routed and notified', ...over,
})
const list = (items) => ({ items, total: items.length, limit: 15, offset: 0 })
const detail = (over = {}) => ({
  ...run(), error: null, next_retry_at: null, max_attempts: 3,
  steps: [
    { step: 'classify', status: 'success', outcome: 'Category Other -> Network', detail: 'Matched "vpn"', duration_ms: 3, created_at: '2026-12-19T10:00:00Z' },
    { step: 'route', status: 'skipped', outcome: 'No routing rule', detail: null, duration_ms: 1, created_at: '2026-12-19T10:00:01Z' },
  ], ...over,
})
const approval = (over = {}) => ({
  id: 9, action: 'escalate_critical', status: 'pending', ticket_id: 5, ticket_number: 'TKT-0005', ticket_title: 'VPN drops',
  summary: 'Raise TKT-0005 from High to Critical after an SLA breach (escalation level 2)',
  requested_at: '2026-12-19T10:00:00Z', expires_at: '2026-12-21T10:00:00Z', ...over,
})

describe('workflow runs', () => {
  it('lists runs with status text, and shows steps only when a run is opened', async () => {
    const app = renderApp({ role: 'agent', route: '/workflow', handlers: { 'GET /workflow/runs': list([run()]), 'GET /workflow/runs/:id': detail() } })
    await screen.findByRole('link', { name: /TKT-0005/ })
    expect(app.called('GET', '/workflow/runs/r1')).toHaveLength(0)
    await userEvent.click(screen.getByRole('button', { name: /Ticket intake/ }))
    expect(await screen.findByText('Category Other -> Network')).toBeInTheDocument()
    expect(screen.getByText('Skipped')).toBeInTheDocument()
    expect(screen.getByText('No routing rule')).toBeInTheDocument()
  })

  it('shows an empty state instead of a blank table', async () => {
    renderApp({ role: 'agent', route: '/workflow', handlers: { 'GET /workflow/runs': list([]) } })
    expect(await screen.findByText('No workflow runs yet')).toBeInTheDocument()
  })

  it('filters by workflow and status through the API, not in the browser', async () => {
    const app = renderApp({ role: 'agent', route: '/workflow', handlers: { 'GET /workflow/runs': list([]) } })
    await userEvent.selectOptions(await screen.findByLabelText('Workflow'), 'sla_breach')
    await userEvent.selectOptions(screen.getByLabelText('Status'), 'failed')
    await waitFor(() => {
      const last = app.called('GET', '/workflow/runs').at(-1)
      expect(last.query).toMatchObject({ workflow: 'sla_breach', status: 'failed', offset: '0' })
    })
  })

  it('shows an error with a retry when the list cannot load', async () => {
    renderApp({ role: 'agent', route: '/workflow', handlers: { 'GET /workflow/runs': reply(500, { detail: 'boom' }) } })
    expect(await screen.findByRole('button', { name: /try again|retry/i })).toBeInTheDocument()
  })

  it('agents cannot retry runs or trigger an SLA check; admins can', async () => {
    const handlers = { 'GET /workflow/runs': list([run({ status: 'failed', outcome: null })]) }
    const { unmount } = renderApp({ role: 'agent', route: '/workflow', handlers })
    await screen.findByRole('link', { name: /TKT-0005/ })
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Run SLA check now/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'Approvals' })).not.toBeInTheDocument()
    unmount()

    renderApp({ role: 'admin', route: '/workflow', handlers })
    expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Run SLA check now/ })).toBeInTheDocument()
  })

  it('an admin SLA check reports what happened', async () => {
    renderApp({
      role: 'admin', route: '/workflow',
      handlers: { 'GET /workflow/runs': list([]), 'POST /workflow/sla-check': { breaches: 2, warnings: 1, retried: 0, resumed: 0, expired: 0, recovered: 0 } },
    })
    await userEvent.click(await screen.findByRole('button', { name: /Run SLA check now/ }))
    expect(await screen.findByText(/2 breach\(es\), 1 warning\(s\)/)).toBeInTheDocument()
  })
})

describe('approvals', () => {
  const adminHandlers = (extra = {}) => ({ 'GET /workflow/runs': list([]), 'GET /workflow/approvals': [approval()], ...extra })
  const openApprovals = async () => {
    await userEvent.click(await screen.findByRole('tab', { name: 'Approvals' }))
    return screen.findByText(/Raise TKT-0005 from High to Critical/)
  }

  it('describes the pending action in plain words with its expiry', async () => {
    renderApp({ role: 'admin', route: '/workflow', handlers: adminHandlers() })
    await openApprovals()
    expect(screen.getByText('Waiting for a decision (1)')).toBeInTheDocument()
    expect(screen.getByText('Escalate to Critical')).toBeInTheDocument()
    expect(screen.getByText(/expires/)).toBeInTheDocument()
  })

  it('approving needs a confirmation step and then calls the API once', async () => {
    const app = renderApp({ role: 'admin', route: '/workflow', handlers: adminHandlers({ 'POST /workflow/approvals/:id/approve': { id: 9, status: 'approved' } }) })
    await openApprovals()
    await userEvent.click(screen.getByRole('button', { name: 'Approve…' }))
    expect(app.called('POST', '/workflow/approvals/9/approve')).toHaveLength(0) // nothing happened yet
    await userEvent.click(screen.getByRole('button', { name: 'Confirm approve' }))
    expect(await screen.findByText(/Approved. The workflow resumed./)).toBeInTheDocument()
    expect(app.called('POST', '/workflow/approvals/9/approve')).toHaveLength(1)
  })

  it('rejecting requires a reason of at least 3 characters, and sends it', async () => {
    const app = renderApp({ role: 'admin', route: '/workflow', handlers: adminHandlers({ 'POST /workflow/approvals/:id/reject': { id: 9, status: 'rejected' } }) })
    await openApprovals()
    await userEvent.click(screen.getByRole('button', { name: 'Reject…' }))
    const confirm = screen.getByRole('button', { name: 'Confirm reject' })
    expect(confirm).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Reason (required)'), 'ab')
    expect(confirm).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Reason (required)'), 'c')
    expect(confirm).toBeEnabled()
    await userEvent.click(confirm)
    expect(await screen.findByText(/Rejected. Nothing was changed./)).toBeInTheDocument()
    expect(app.called('POST', '/workflow/approvals/9/reject')[0].body).toEqual({ reason: 'abc' })
  })

  it('shows the server message when someone else already decided (409)', async () => {
    renderApp({ role: 'admin', route: '/workflow', handlers: adminHandlers({ 'POST /workflow/approvals/:id/approve': reply(409, { detail: 'This approval was already decided' }) }) })
    await openApprovals()
    await userEvent.click(screen.getByRole('button', { name: 'Approve…' }))
    await userEvent.click(screen.getByRole('button', { name: 'Confirm approve' }))
    const card = screen.getByText(/Raise TKT-0005/).closest('li')
    expect(await within(card).findByRole('alert')).toHaveTextContent('already decided')
  })

  it('lists decided approvals with who decided and why', async () => {
    renderApp({
      role: 'admin', route: '/workflow',
      handlers: adminHandlers({ 'GET /workflow/approvals': [approval({ status: 'rejected', decided_by: { id: 3, full_name: 'Asha Admin' }, decided_at: '2026-12-19T11:00:00Z', reason: 'Agent can handle it', result: null })] }),
    })
    await openApprovals()
    expect(await screen.findByText(/By Asha Admin/)).toBeInTheDocument()
    expect(screen.getByText(/Agent can handle it/)).toBeInTheDocument()
    expect(screen.getByText('Nothing to approve')).toBeInTheDocument()
  })
})
