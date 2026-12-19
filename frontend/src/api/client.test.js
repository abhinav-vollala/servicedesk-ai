import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mockApi, reply } from '../test/utils'
import { api, ApiError, setUnauthorizedHandler, tokenStore } from './client'

describe('api client', () => {
  beforeEach(() => setUnauthorizedHandler(() => {}))

  it('sends the saved token as a Bearer header', async () => {
    tokenStore.set('abc')
    const fake = mockApi({ 'GET /tickets': { items: [] } })
    await api.get('/tickets')
    expect(fake.calls[0].headers.Authorization).toBe('Bearer abc')
  })

  it('sends no Authorization header when signed out', async () => {
    const fake = mockApi({ 'GET /tickets': { items: [] } })
    await api.get('/tickets')
    expect(fake.calls[0].headers.Authorization).toBeUndefined()
  })

  it('drops empty query values but keeps real ones, including 0', async () => {
    const fake = mockApi({ 'GET /tickets': {} })
    await api.get('/tickets', { q: '', status: null, offset: 0, limit: 15 })
    expect(fake.calls[0].query).toEqual({ offset: '0', limit: '15' })
  })

  it('sends JSON for post, patch and put with the right verb', async () => {
    const fake = mockApi({ 'POST /a': {}, 'PATCH /a': {}, 'PUT /a': {} })
    await api.post('/a', { x: 1 })
    await api.patch('/a', { x: 2 })
    await api.put('/a', { x: 3 })
    expect(fake.calls.map((c) => [c.method, c.body.x])).toEqual([['POST', 1], ['PATCH', 2], ['PUT', 3]])
  })

  it('returns null for 204 No Content', async () => {
    mockApi({ 'POST /notifications/read-all': null })
    await expect(api.post('/notifications/read-all')).resolves.toBeNull()
  })

  it('logs in with form encoding and without an auth header', async () => {
    tokenStore.set('stale')
    const fake = mockApi({ 'POST /auth/login': { access_token: 't' } })
    await api.login('a@b.com', 'pw')
    expect(fake.calls[0].body).toEqual({ username: 'a@b.com', password: 'pw' })
    expect(fake.calls[0].headers.Authorization).toBeUndefined()
  })

  it('turns a string detail into the error message', async () => {
    mockApi({ 'GET /x': reply(409, { detail: 'Already exists' }) })
    await expect(api.get('/x')).rejects.toMatchObject({ status: 409, message: 'Already exists' })
  })

  it('joins validation errors and strips pydantic prefixes', async () => {
    mockApi({ 'POST /x': reply(422, { detail: [{ msg: 'Value error, Password too short' }, { msg: 'Field required' }] }) })
    await expect(api.post('/x', {})).rejects.toMatchObject({ message: 'Password too short; Field required' })
  })

  it('falls back to a generic message when the body is not JSON', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('<html>oops</html>', { status: 502 })))
    await expect(api.get('/x')).rejects.toMatchObject({ status: 502, message: 'Request failed (HTTP 502)' })
  })

  it('reports status 0 when the server cannot be reached', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('network down') }))
    const err = await api.get('/x').catch((e) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err.status).toBe(0)
    expect(err.message).toMatch(/Cannot reach the server/)
  })

  it('signs the user out on 401 only when a token was sent', async () => {
    const handler = vi.fn()
    setUnauthorizedHandler(handler)
    mockApi({ 'GET /x': reply(401, { detail: 'Invalid or expired token' }) })
    await api.get('/x').catch(() => {})
    expect(handler).not.toHaveBeenCalled() // no token: just an anonymous 401

    tokenStore.set('abc')
    await api.get('/x').catch(() => {})
    expect(handler).toHaveBeenCalledTimes(1)
  })

  it('does not treat a wrong password at the login form as an expired session', async () => {
    const handler = vi.fn()
    setUnauthorizedHandler(handler)
    tokenStore.set('abc')
    mockApi({ 'POST /auth/login': reply(401, { detail: 'Incorrect email or password' }) })
    await expect(api.login('a@b.com', 'bad')).rejects.toMatchObject({ message: 'Incorrect email or password' })
    expect(handler).not.toHaveBeenCalled()
  })
})
