import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { NAV } from '../lib/constants'
import { renderApp } from './utils'

const STATS = { total: 0, open: 0, resolved: 0, critical_or_high_open: 0, escalated: 0, unassigned: 0, sla_breached: 0, sla_at_risk: 0, avg_resolution_hours: null, by_status: {}, by_priority: {}, by_category: {} }
const quiet = { 'GET /tickets/stats': STATS, 'GET /tickets': { items: [], total: 0, limit: 8, offset: 0 } }
const DENIED = /You do not have access to this page/

async function sidebarLabels() {
  const nav = await screen.findByRole('navigation')
  return within(nav).getAllByRole('link').map((a) => a.textContent)
}

describe('signed-out visitors', () => {
  it('are sent to the sign-in page and no protected API is called', async () => {
    const app = renderApp({ role: null, route: '/workflow' })
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(app.calls.filter((c) => c.path !== '/auth/me')).toEqual([])
  })
})

describe.each([
  ['employee', ['/workflow', '/automation', '/users', '/knowledge-base']],
  ['agent', ['/automation', '/users', '/tickets/new']],
])('a signed-in %s', (role, forbidden) => {
  it.each(forbidden)('is refused at %s without any data being requested', async (route) => {
    const app = renderApp({ role, route, handlers: quiet })
    expect(await screen.findByText(DENIED)).toBeInTheDocument()
    const sensitive = app.calls.filter((c) => /^\/(workflow|automation|users|kb)/.test(c.path))
    expect(sensitive).toEqual([])
  })
})

describe('navigation matches the role', () => {
  it('employees do not see staff or admin links', async () => {
    renderApp({ role: 'employee', handlers: quiet })
    const labels = await sidebarLabels()
    expect(labels).toEqual(NAV.employee.map((n) => n.label))
    expect(labels.join()).not.toMatch(/Workflow|Automation|Users|Knowledge/)
  })

  it('agents see workflow history but not admin tools', async () => {
    renderApp({ role: 'agent', handlers: quiet })
    const labels = await sidebarLabels()
    expect(labels).toContain('Workflow history')
    expect(labels.join()).not.toMatch(/Automation|Users/)
  })

  it('admins see everything, including approvals and automation rules', async () => {
    renderApp({ role: 'admin', handlers: quiet })
    const labels = await sidebarLabels()
    expect(labels).toEqual(expect.arrayContaining(['Workflow and approvals', 'Automation rules', 'Users']))
  })
})

describe('allowed areas still load', () => {
  it('an agent can open the workflow page', async () => {
    renderApp({ role: 'agent', route: '/workflow', handlers: { 'GET /workflow/runs': { items: [], total: 0, limit: 15, offset: 0 } } })
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Workflow history' })).toBeInTheDocument())
    expect(screen.queryByText(DENIED)).not.toBeInTheDocument()
  })

  it('an unknown address shows the not-found page, not a blank screen', async () => {
    renderApp({ role: 'agent', route: '/nope/nothing', handlers: quiet })
    expect(await screen.findByText('Page not found')).toBeInTheDocument()
  })
})
