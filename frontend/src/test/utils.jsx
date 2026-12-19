import { render } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import App from '../App'
import { AuthProvider } from '../auth/AuthContext'

export const USERS = {
  employee: { id: 1, email: 'emp@example.com', full_name: 'Priya Employee', role: 'employee', department: 'Sales', is_active: true },
  agent: { id: 2, email: 'agent@example.com', full_name: 'Ravi Agent', role: 'agent', department: 'IT', is_active: true },
  admin: { id: 3, email: 'admin@example.com', full_name: 'Asha Admin', role: 'admin', department: 'IT', is_active: true },
}

export const ticketFixture = (over = {}) => ({
  id: 7, ticket_number: 'TKT-0007', title: 'VPN keeps disconnecting', description: 'It drops every few minutes.',
  status: 'open', priority: 'Medium', category: 'Network', escalated: false, requester: USERS.employee, assignee: null,
  created_at: '2026-12-19T10:00:00Z', updated_at: '2026-12-19T10:00:00Z', resolved_at: null, ai_summary: null,
  suggested_resolution: null, comments: [], sla: null, ...over,
})

export const reply = (status, json) => ({ __reply: true, status, json })

// A fake backend. `handlers` maps "METHOD /path" (with :params allowed) to data, or to a function
// (call) => data | reply(status, json). Every request is recorded in `calls`; anything that is not
// mocked is recorded in `unmocked` and answered with 404, so a test can prove nothing unexpected was called.
export function mockApi(handlers = {}) {
  const calls = []
  const unmocked = []
  const table = Object.entries(handlers).map(([key, value]) => {
    const [method, pattern] = key.split(' ')
    const regex = new RegExp(`^${pattern.replace(/:[^/]+/g, '([^/]+)')}$`)
    return { method, regex, value }
  })
  const fn = vi.fn(async (url, init = {}) => {
    const u = new URL(url, 'http://test')
    const method = (init.method || 'GET').toUpperCase()
    const path = u.pathname.replace(/^\/api/, '')
    let body = init.body
    if (typeof body === 'string') body = JSON.parse(body)
    else if (body instanceof URLSearchParams) body = Object.fromEntries(body)
    const call = { method, path, query: Object.fromEntries(u.searchParams), body, headers: init.headers ?? {} }
    calls.push(call)
    const hit = table.find((h) => h.method === method && h.regex.test(path))
    if (!hit) {
      unmocked.push(`${method} ${path}`)
      return new Response(JSON.stringify({ detail: 'not mocked' }), { status: 404, headers: { 'Content-Type': 'application/json' } })
    }
    let out = typeof hit.value === 'function' ? await hit.value(call) : hit.value
    if (!out?.__reply) out = reply(out === null ? 204 : 200, out)
    if (out.status === 204) return new Response(null, { status: 204 })
    return new Response(JSON.stringify(out.json), { status: out.status, headers: { 'Content-Type': 'application/json' } })
  })
  vi.stubGlobal('fetch', fn)
  return {
    calls,
    unmocked,
    called: (method, path) => calls.filter((c) => c.method === method && c.path === path),
  }
}

// Render the real app at `route`, already signed in as `role` (or signed out if role is null).
export function renderApp({ route = '/', role = 'agent', handlers = {} } = {}) {
  const user = role ? USERS[role] : null
  if (user) localStorage.setItem('servicedesk.token', 'test-token')
  const api = mockApi({
    'GET /auth/me': user,
    'GET /notifications': { items: [], unread: 0 },
    ...handlers,
  })
  const view = render(
    <MemoryRouter initialEntries={[route]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  )
  return { ...api, ...view }
}
