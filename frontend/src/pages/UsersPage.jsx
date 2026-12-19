import { useState } from 'react'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { Tag } from '../components/Badges'
import { Alert, EmptyState, ErrorState, Loading, PageHeader, Spinner } from '../components/States'
import { useFetch } from '../hooks/useFetch'
import { ROLE_LABEL } from '../lib/constants'

function AddUserForm({ onCreated }) {
  const empty = { email: '', full_name: '', department: '', password: '', role: 'agent' }
  const [form, setForm] = useState(empty)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const set = (f) => (e) => setForm((v) => ({ ...v, [f]: e.target.value }))

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api.post('/users', form)
      setForm(empty)
      onCreated(`Created ${form.email}.`)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="card mb-6 grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-5" noValidate>
      <h2 className="text-sm font-semibold sm:col-span-2 lg:col-span-5">Add a user</h2>
      {error && <div className="sm:col-span-2 lg:col-span-5"><Alert tone="error">{error}</Alert></div>}
      <div><label className="label" htmlFor="u-name">Full name</label><input id="u-name" className="field" value={form.full_name} onChange={set('full_name')} required /></div>
      <div><label className="label" htmlFor="u-email">Email</label><input id="u-email" type="email" className="field" value={form.email} onChange={set('email')} required /></div>
      <div><label className="label" htmlFor="u-pass">Temporary password</label><input id="u-pass" type="password" className="field" value={form.password} onChange={set('password')} autoComplete="new-password" required /></div>
      <div>
        <label className="label" htmlFor="u-role">Role</label>
        <select id="u-role" className="field" value={form.role} onChange={set('role')}>
          {Object.entries(ROLE_LABEL).map(([v, label]) => <option key={v} value={v}>{label}</option>)}
        </select>
      </div>
      <div className="flex items-end">
        <button type="submit" className="btn btn-primary w-full" disabled={busy || !form.email || !form.full_name || form.password.length < 8}>
          {busy && <Spinner className="h-4 w-4" />}Add user
        </button>
      </div>
    </form>
  )
}

export default function UsersPage() {
  const { user: me } = useAuth()
  const { data, error, reload } = useFetch(() => api.get('/users'), [])
  const [flash, setFlash] = useState({ tone: 'success', text: '' })
  const [busyId, setBusyId] = useState(null)

  async function update(user, changes, text) {
    setBusyId(user.id)
    try {
      await api.patch(`/users/${user.id}`, changes)
      setFlash({ tone: 'success', text })
      await reload()
    } catch (err) {
      setFlash({ tone: 'error', text: err.message })
    } finally {
      setBusyId(null)
    }
  }

  return (
    <>
      <PageHeader title="Users" subtitle="Manage who can sign in and what they can do." />
      {flash.text && <div className="mb-4"><Alert tone={flash.tone}>{flash.text}</Alert></div>}
      <AddUserForm onCreated={(text) => { setFlash({ tone: 'success', text }); reload() }} />

      <div className="card">
        {error && <ErrorState error={error} onRetry={reload} />}
        {!error && !data && <Loading label="Loading users…" />}
        {data && data.length === 0 && <EmptyState title="No users" />}
        {data && data.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[36rem]">
              <thead className="border-b border-neutral-200 bg-neutral-50">
                <tr>
                  <th className="th" scope="col">Name</th>
                  <th className="th hidden md:table-cell" scope="col">Department</th>
                  <th className="th" scope="col">Role</th>
                  <th className="th" scope="col">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {data.map((u) => {
                  const self = u.id === me.id
                  return (
                    <tr key={u.id}>
                      <td className="td">
                        <p className="font-medium">{u.full_name}{self && <span className="ml-2 text-xs text-neutral-500">(you)</span>}</p>
                        <p className="text-xs text-neutral-600">{u.email}</p>
                      </td>
                      <td className="td hidden md:table-cell">{u.department || '—'}</td>
                      <td className="td">
                        <label className="sr-only" htmlFor={`role-${u.id}`}>Role for {u.full_name}</label>
                        <select
                          id={`role-${u.id}`}
                          className="field h-8 w-40"
                          value={u.role}
                          disabled={self || busyId === u.id}
                          onChange={(e) => update(u, { role: e.target.value }, `${u.full_name} is now ${ROLE_LABEL[e.target.value]}.`)}
                        >
                          {Object.entries(ROLE_LABEL).map(([v, label]) => <option key={v} value={v}>{label}</option>)}
                        </select>
                      </td>
                      <td className="td">
                        <div className="flex items-center gap-3">
                          {u.is_active ? <Tag tone="blue">Active</Tag> : <Tag>Deactivated</Tag>}
                          {!self && (
                            <button
                              type="button"
                              className="btn btn-outline btn-sm"
                              disabled={busyId === u.id}
                              onClick={() => update(u, { is_active: !u.is_active }, `${u.full_name} ${u.is_active ? 'deactivated' : 'reactivated'}.`)}
                            >
                              {u.is_active ? 'Deactivate' : 'Reactivate'}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  )
}
