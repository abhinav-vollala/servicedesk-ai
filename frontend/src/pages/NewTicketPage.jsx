import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { Alert, PageHeader, Spinner } from '../components/States'
import { CATEGORIES } from '../lib/constants'

export default function NewTicketPage() {
  const navigate = useNavigate()
  // The AI assistant can send people here with their question already filled in.
  const prefill = useLocation().state?.prefill
  const [form, setForm] = useState({
    title: prefill?.title ?? '',
    description: prefill?.description ?? '',
    category: CATEGORIES.includes(prefill?.category) ? prefill.category : 'Other',
  })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.value }))

  const valid = form.title.trim().length >= 3 && form.description.trim().length >= 5

  async function submit(e) {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      const ticket = await api.post('/tickets', form)
      navigate(`/tickets/${ticket.id}`, { replace: true })
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader title="Report an issue" subtitle="Describe the problem and a support agent will pick it up." />
      <form onSubmit={submit} className="card max-w-2xl space-y-4 p-6" noValidate>
        {error && <Alert tone="error">{error}</Alert>}
        <div>
          <label className="label" htmlFor="title">Summary</label>
          <input id="title" className="field" maxLength={200} value={form.title} onChange={set('title')} placeholder="e.g. VPN disconnects every few minutes" required />
        </div>
        <div>
          <label className="label" htmlFor="category">Category</label>
          <select id="category" className="field" value={form.category} onChange={set('category')}>
            {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="description">What is happening?</label>
          <textarea id="description" className="field" rows={6} maxLength={5000} value={form.description} onChange={set('description')} placeholder="What you were doing, what you expected, and what happened instead." required />
        </div>
        <div className="flex gap-3">
          <button type="submit" className="btn btn-primary" disabled={!valid || busy}>
            {busy && <Spinner className="h-4 w-4" />}Submit ticket
          </button>
          <Link to="/tickets" className="btn btn-outline">Cancel</Link>
        </div>
      </form>
    </>
  )
}
