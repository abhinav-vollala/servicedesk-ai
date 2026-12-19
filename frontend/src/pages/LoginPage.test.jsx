import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { renderApp, reply, USERS } from '../test/utils'

const STATS = { total: 0, open: 0, resolved: 0, avg_resolution_hours: null, by_status: {}, by_priority: {}, by_category: {} }
const dash = { 'GET /tickets/stats': STATS, 'GET /tickets': { items: [], total: 0, limit: 5, offset: 0 } }

describe('sign in', () => {
  it('keeps the button disabled until both fields are filled', async () => {
    renderApp({ role: null, route: '/login' })
    const button = await screen.findByRole('button', { name: 'Sign in' })
    expect(button).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Email'), 'emp@example.com')
    expect(button).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Password'), 'x')
    expect(button).toBeEnabled()
  })

  it('logs in, stores the token and lands on the dashboard', async () => {
    const app = renderApp({
      role: null, route: '/login',
      handlers: { ...dash, 'POST /auth/login': { access_token: 'tok-123' }, 'GET /auth/me': USERS.employee },
    })
    await userEvent.type(await screen.findByLabelText('Email'), 'emp@example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'Passw0rd!')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText(/Welcome, Priya/)).toBeInTheDocument()
    expect(localStorage.getItem('servicedesk.token')).toBe('tok-123')
    expect(app.called('POST', '/auth/login')[0].body).toEqual({ username: 'emp@example.com', password: 'Passw0rd!' })
  })

  it('shows the server message for a wrong password and stays signed out', async () => {
    renderApp({ role: null, route: '/login', handlers: { 'POST /auth/login': reply(401, { detail: 'Incorrect email or password' }) } })
    await userEvent.type(await screen.findByLabelText('Email'), 'emp@example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'wrong')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Incorrect email or password')
    expect(localStorage.getItem('servicedesk.token')).toBeNull()
  })

  it('tells the user when the backend cannot be reached', async () => {
    renderApp({ role: 'agent', handlers: { 'GET /auth/me': () => { throw new TypeError('down') } } })
    expect(await screen.findByText(/backend is not responding/i)).toBeInTheDocument()
    expect(localStorage.getItem('servicedesk.token')).toBe('test-token') // kept, so Retry can recover
  })
})

describe('registration', () => {
  it('sends only the fields the form owns (never a role) and signs the new employee in', async () => {
    const app = renderApp({
      role: null, route: '/login',
      handlers: { ...dash, 'POST /auth/register': reply(201, USERS.employee), 'POST /auth/login': { access_token: 't' }, 'GET /auth/me': USERS.employee },
    })
    await userEvent.click(await screen.findByRole('button', { name: /create an account|register|sign up/i }))
    await userEvent.type(screen.getByLabelText('Full name'), 'Priya Employee')
    await userEvent.type(screen.getByLabelText('Email'), 'new@example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'Passw0rd!')
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
    await waitFor(() => expect(app.called('POST', '/auth/register')).toHaveLength(1))
    expect(Object.keys(app.called('POST', '/auth/register')[0].body).sort()).toEqual(['department', 'email', 'full_name', 'password'])
    expect(await screen.findByText(/Welcome, Priya/)).toBeInTheDocument()
  })
})
