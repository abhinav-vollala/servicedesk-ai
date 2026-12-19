import { useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { Alert, Spinner } from '../components/States'

const DEMO_EMAILS = ['employee1@example.com', 'agent1@example.com', 'admin@example.com']

export default function LoginPage() {
  const { user, status, notice, login, register } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [mode, setMode] = useState('login') // 'login' | 'register'
  const [form, setForm] = useState({ email: '', password: '', full_name: '', department: '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  if (status === 'authenticated' && user) return <Navigate to={location.state?.from?.pathname ?? '/'} replace />

  const set = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.value }))

  async function submit(e) {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      if (mode === 'login') await login(form.email, form.password)
      else await register(form)
      navigate(location.state?.from?.pathname ?? '/', { replace: true })
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-screen flex-col md:flex-row">
      <div className="flex flex-col justify-end bg-carbon-gray-100 p-8 text-white md:w-1/2 md:p-16">
        <h1 className="text-3xl font-light">
          ServiceDesk <span className="font-semibold">AI</span>
        </h1>
        <p className="mt-3 max-w-md text-sm text-neutral-300">
          IT support that understands your problem, finds the answer in your knowledge base, and
          hands a human agent everything needed to resolve it.
        </p>
      </div>

      <div className="flex flex-1 items-center justify-center p-6">
        <form onSubmit={submit} className="w-full max-w-sm" noValidate>
          <h2 className="mb-6 text-2xl font-light">{mode === 'login' ? 'Sign in' : 'Create an account'}</h2>

          <div className="space-y-4">
            {notice && <Alert tone="warning">{notice}</Alert>}
            {error && <Alert tone="error">{error}</Alert>}

            {mode === 'register' && (
              <>
                <div>
                  <label className="label" htmlFor="full_name">Full name</label>
                  <input id="full_name" className="field" value={form.full_name} onChange={set('full_name')} required autoComplete="name" />
                </div>
                <div>
                  <label className="label" htmlFor="department">Department (optional)</label>
                  <input id="department" className="field" value={form.department} onChange={set('department')} />
                </div>
              </>
            )}
            <div>
              <label className="label" htmlFor="email">Email</label>
              <input id="email" type="email" className="field" value={form.email} onChange={set('email')} required autoComplete="username" />
            </div>
            <div>
              <label className="label" htmlFor="password">Password</label>
              <input
                id="password"
                type="password"
                className="field"
                value={form.password}
                onChange={set('password')}
                required
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              />
              {mode === 'register' && <p className="mt-1 text-xs text-neutral-600">At least 8 characters.</p>}
            </div>

            <button type="submit" className="btn btn-primary w-full" disabled={busy || !form.email || !form.password}>
              {busy && <Spinner className="h-4 w-4" />}
              {mode === 'login' ? 'Sign in' : 'Create account'}
            </button>
          </div>

          <p className="mt-6 text-sm">
            {mode === 'login' ? 'New employee? ' : 'Already registered? '}
            <button
              type="button"
              className="cursor-pointer text-carbon-blue hover:underline"
              onClick={() => {
                setMode(mode === 'login' ? 'register' : 'login')
                setError('')
              }}
            >
              {mode === 'login' ? 'Create an account' : 'Sign in'}
            </button>
          </p>

          {import.meta.env.DEV && mode === 'login' && (
            <div className="mt-8 border-t border-neutral-200 pt-4 text-xs text-neutral-600">
              <p className="mb-2">Development only: fill in a seeded account (password is your SEED_PASSWORD).</p>
              <div className="flex flex-wrap gap-2">
                {DEMO_EMAILS.map((email) => (
                  <button key={email} type="button" className="btn btn-outline btn-sm" onClick={() => setForm((f) => ({ ...f, email }))}>
                    {email.split('@')[0]}
                  </button>
                ))}
              </div>
            </div>
          )}
        </form>
      </div>
    </div>
  )
}
