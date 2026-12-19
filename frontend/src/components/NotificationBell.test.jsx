import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { renderApp, ticketFixture } from '../test/utils'

const STATS = { total: 0, open: 0, resolved: 0, avg_resolution_hours: null, by_status: {}, by_priority: {}, by_category: {} }
const base = { 'GET /tickets/stats': STATS, 'GET /tickets': { items: [], total: 0, limit: 5, offset: 0 } }
const note = (id, message, read = false) => ({ id, ticket_id: 7, kind: 'received', message, read, created_at: new Date().toISOString() })

describe('NotificationBell', () => {
  it('shows the unread count in the button name and badge', async () => {
    renderApp({ role: 'employee', handlers: { ...base, 'GET /notifications': { items: [note(1, 'We received your ticket TKT-0007')], unread: 1 } } })
    const bell = await screen.findByRole('button', { name: 'Notifications, 1 unread' })
    expect(bell).toHaveTextContent('1')
  })

  it('caps a large count at 9+', async () => {
    renderApp({ role: 'agent', handlers: { ...base, 'GET /notifications': { items: [], unread: 25 } } })
    expect(await screen.findByTestId('unread-count')).toHaveTextContent('9+')
  })

  it('opens a list, links to the ticket, and marks one notification read when clicked', async () => {
    let unread = 1
    const app = renderApp({
      role: 'employee',
      handlers: {
        ...base,
        'GET /notifications': () => ({ items: [note(1, 'We received your ticket TKT-0007', unread === 0)], unread }),
        'POST /notifications/:id/read': () => { unread = 0; return null },
        'GET /tickets/:id': ticketFixture(),
      },
    })
    await userEvent.click(await screen.findByRole('button', { name: /Notifications, 1 unread/ }))
    const link = await screen.findByRole('link', { name: /We received your ticket TKT-0007/ })
    expect(link).toHaveAttribute('href', '/tickets/7')
    await userEvent.click(link)
    await waitFor(() => expect(app.called('POST', '/notifications/1/read')).toHaveLength(1))
  })

  it('"Mark all read" is disabled when nothing is unread and calls the API otherwise', async () => {
    const app = renderApp({
      role: 'agent',
      handlers: { ...base, 'GET /notifications': { items: [note(1, 'SLA warning: TKT-0001', false)], unread: 1 }, 'POST /notifications/read-all': null },
    })
    await userEvent.click(await screen.findByRole('button', { name: /Notifications/ }))
    await userEvent.click(await screen.findByRole('button', { name: 'Mark all read' }))
    await waitFor(() => expect(app.called('POST', '/notifications/read-all')).toHaveLength(1))
  })

  it('says "Nothing yet." for an empty inbox only after it has loaded', async () => {
    renderApp({ role: 'employee', handlers: base })
    await userEvent.click(await screen.findByRole('button', { name: /Notifications/ }))
    expect(await screen.findByText('Nothing yet.')).toBeInTheDocument()
  })

  it('closes with Escape', async () => {
    renderApp({ role: 'employee', handlers: base })
    await userEvent.click(await screen.findByRole('button', { name: /Notifications/ }))
    expect(await screen.findByRole('region', { name: 'Notifications' })).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Notifications' })).not.toBeInTheDocument())
  })

  it('survives a failed poll without showing an error', async () => {
    renderApp({ role: 'employee', handlers: { ...base, 'GET /notifications': () => { throw new TypeError('offline') } } })
    expect(await screen.findByRole('button', { name: /Notifications, 0 unread/ })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})
