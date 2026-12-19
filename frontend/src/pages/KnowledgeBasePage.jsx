import { useRef, useState } from 'react'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { Tag } from '../components/Badges'
import { Alert, EmptyState, ErrorState, Loading, PageHeader, Spinner } from '../components/States'
import { useFetch } from '../hooks/useFetch'
import { formatDateTime } from '../lib/format'

const AUDIENCE_LABEL = { all: 'Everyone', staff: 'Staff only' }

function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function UploadCard({ status, onUploaded }) {
  const [file, setFile] = useState(null)
  const [audience, setAudience] = useState('all')
  const [progress, setProgress] = useState(null) // null = idle, 0-100 = uploading
  const [processing, setProcessing] = useState(false) // bytes are sent; server is indexing
  const [message, setMessage] = useState(null)
  const picker = useRef(null)
  const maxMb = status?.max_upload_mb ?? 10

  async function submit(e) {
    e.preventDefault()
    if (!file) return
    setMessage(null)
    setProgress(0)
    try {
      const doc = await api.upload('/kb/documents', file, { audience }, (p) => {
        setProgress(p)
        if (p >= 100) setProcessing(true)
      })
      setMessage({ tone: 'success', text: `Indexed "${doc.filename}": ${doc.chunk_count} passages from ${doc.page_count ?? 1} ${doc.file_type === 'pdf' ? 'page(s)' : 'text file'}.` })
      setFile(null)
      if (picker.current) picker.current.value = ''
      onUploaded()
    } catch (err) {
      setMessage({ tone: 'error', text: err.message })
    } finally {
      setProgress(null)
      setProcessing(false)
    }
  }

  const uploading = progress !== null
  const tooBig = file && file.size > maxMb * 1024 * 1024
  return (
    <form onSubmit={submit} className="card mb-6 p-5">
      <h2 className="text-base font-medium">Add a document</h2>
      <p className="mt-1 text-sm text-neutral-600">PDF or TXT, up to {maxMb} MB. Scanned (image-only) PDFs are not supported.</p>
      <div className="mt-4 grid gap-4 sm:grid-cols-[1fr_12rem_auto] sm:items-end">
        <div>
          <label className="label" htmlFor="kb-file">File</label>
          <input
            id="kb-file"
            ref={picker}
            type="file"
            accept=".pdf,.txt,application/pdf,text/plain"
            className="field h-auto py-2"
            disabled={uploading}
            onChange={(e) => { setFile(e.target.files[0] ?? null); setMessage(null) }}
          />
        </div>
        <div>
          <label className="label" htmlFor="kb-audience">Who can get answers from it</label>
          <select id="kb-audience" className="field" value={audience} onChange={(e) => setAudience(e.target.value)} disabled={uploading}>
            <option value="all">Everyone</option>
            <option value="staff">Staff only (agents, admins)</option>
          </select>
        </div>
        <button type="submit" className="btn btn-primary" disabled={!file || uploading || tooBig}>
          {uploading && <Spinner className="h-4 w-4" />}Upload
        </button>
      </div>
      {tooBig && <p className="mt-2 text-sm text-red-700" role="alert">This file is {formatSize(file.size)}, over the {maxMb} MB limit.</p>}
      {uploading && (
        <div className="mt-4" role="status" aria-live="polite">
          <div className="h-2 w-full bg-neutral-200">
            <div className="h-2 bg-carbon-blue transition-all" style={{ width: `${progress}%` }} />
          </div>
          <p className="mt-1 text-xs text-neutral-600">
            {processing ? 'Extracting text and building the search index…' : `Uploading… ${progress}%`}
          </p>
        </div>
      )}
      {message && <div className="mt-4"><Alert tone={message.tone}>{message.text}</Alert></div>}
    </form>
  )
}

function ChunkViewer({ docId }) {
  const { data, loading, error, reload } = useFetch(() => api.get(`/kb/documents/${docId}/chunks`), [docId])
  if (loading) return <Loading label="Loading passages…" />
  if (error) return <ErrorState error={error} onRetry={reload} />
  return (
    <ol className="space-y-2 p-4">
      {data.map((c) => (
        <li key={c.id} className="border border-neutral-200 bg-white p-3 text-sm">
          <p className="mb-1 text-xs text-neutral-600">
            Passage {c.chunk_index + 1} · {c.page_number == null ? 'text file' : `page ${c.page_number}`}
            {c.heading ? ` · ${c.heading}` : ''}
          </p>
          <p className="whitespace-pre-line">{c.text}</p>
        </li>
      ))}
    </ol>
  )
}

function DocumentRow({ doc, canEdit, onChanged }) {
  const [open, setOpen] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  async function act(name, fn) {
    setError('')
    setBusy(name)
    try {
      await fn()
      setConfirming(false)
      onChanged()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy('')
    }
  }

  return (
    <>
      <tr className="border-t border-neutral-200 align-top">
        <td className="td">
          <p className="font-medium">{doc.filename}</p>
          <p className="text-xs text-neutral-600">
            {doc.file_type.toUpperCase()} · {formatSize(doc.size_bytes)} · {doc.page_count ?? 1} {doc.file_type === 'pdf' ? 'page(s)' : 'section'} · {doc.chunk_count} passages
          </p>
          <p className="text-xs text-neutral-600">Added {formatDateTime(doc.created_at)} by {doc.uploader.full_name}</p>
        </td>
        <td className="td">
          {canEdit ? (
            <select
              aria-label={`Audience for ${doc.filename}`}
              className="field h-8 w-36"
              value={doc.audience}
              disabled={busy !== ''}
              onChange={(e) => act('audience', () => api.patch(`/kb/documents/${doc.id}`, { audience: e.target.value }))}
            >
              <option value="all">Everyone</option>
              <option value="staff">Staff only</option>
            </select>
          ) : (
            <Tag tone={doc.audience === 'staff' ? 'yellow' : 'neutral'}>{AUDIENCE_LABEL[doc.audience]}</Tag>
          )}
        </td>
        <td className="td">
          {doc.status === 'ready' && !doc.stale && <Tag tone="blue">Ready</Tag>}
          {doc.status === 'ready' && doc.stale && <Tag tone="yellow">Needs re-index</Tag>}
          {doc.status !== 'ready' && <Tag tone="red">{doc.status}</Tag>}
          {doc.stale && <p className="mt-1 max-w-48 text-xs text-neutral-600">Indexed with a different search model, so it is not searched until re-indexed.</p>}
        </td>
        <td className="td">
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn btn-outline btn-sm" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
              {open ? 'Hide passages' : 'View passages'}
            </button>
            {canEdit && !confirming && (
              <>
                <button type="button" className="btn btn-outline btn-sm" disabled={busy !== ''} onClick={() => act('reindex', () => api.post(`/kb/documents/${doc.id}/reindex`))}>
                  {busy === 'reindex' && <Spinner className="h-3 w-3" />}Re-index
                </button>
                <button type="button" className="btn btn-outline btn-sm text-red-700" onClick={() => setConfirming(true)}>Delete</button>
              </>
            )}
            {canEdit && confirming && (
              <span className="flex items-center gap-2 text-sm">
                Delete "{doc.filename}"? This cannot be undone.
                <button type="button" className="btn btn-danger btn-sm" disabled={busy !== ''} onClick={() => act('delete', () => api.delete(`/kb/documents/${doc.id}`))}>
                  {busy === 'delete' && <Spinner className="h-3 w-3" />}Yes, delete
                </button>
                <button type="button" className="btn btn-outline btn-sm" onClick={() => setConfirming(false)}>Cancel</button>
              </span>
            )}
          </div>
          {error && <p className="mt-2 text-sm text-red-700" role="alert">{error}</p>}
        </td>
      </tr>
      {open && (
        <tr className="bg-neutral-50">
          <td colSpan={4} className="p-0"><ChunkViewer docId={doc.id} /></td>
        </tr>
      )}
    </>
  )
}

function SearchTester() {
  const [query, setQuery] = useState('')
  const [state, setState] = useState({ loading: false, hits: null, error: '' })

  async function run(e) {
    e.preventDefault()
    if (!query.trim()) return
    setState({ loading: true, hits: null, error: '' })
    try {
      setState({ loading: false, hits: await api.post('/kb/search', { query, top_k: 5 }), error: '' })
    } catch (err) {
      setState({ loading: false, hits: null, error: err.message })
    }
  }

  return (
    <section className="card mt-6 p-5" aria-labelledby="search-test">
      <h2 id="search-test" className="text-base font-medium">Test retrieval</h2>
      <p className="mt-1 text-sm text-neutral-600">See which passages a question retrieves and how they score. Nothing is generated or logged as a chat.</p>
      <form onSubmit={run} className="mt-3 flex gap-2">
        <label htmlFor="kb-query" className="sr-only">Test question</label>
        <input id="kb-query" className="field flex-1" value={query} maxLength={500} onChange={(e) => setQuery(e.target.value)} placeholder="e.g. VPN keeps dropping" />
        <button type="submit" className="btn btn-secondary" disabled={state.loading || !query.trim()}>
          {state.loading && <Spinner className="h-4 w-4" />}Search
        </button>
      </form>
      {state.error && <div className="mt-3"><Alert tone="error">{state.error}</Alert></div>}
      {state.hits && state.hits.length === 0 && <p className="mt-3 text-sm text-neutral-600">No passages found. Is anything indexed?</p>}
      {state.hits && state.hits.length > 0 && (
        <ol className="mt-3 space-y-2">
          {state.hits.map((h, i) => (
            <li key={h.chunk_id} className="border border-neutral-200 p-3 text-sm">
              <p className="mb-1 flex flex-wrap items-center gap-2 text-xs text-neutral-600">
                <span className="font-medium text-neutral-900">#{i + 1} {h.document_name}</span>
                <span>{h.page_number == null ? 'text file' : `page ${h.page_number}`}</span>
                <span>score {h.score.toFixed(3)}</span>
                <Tag tone={h.above_threshold ? 'blue' : 'neutral'}>{h.above_threshold ? 'above threshold' : 'below threshold'}</Tag>
              </p>
              <p className="line-clamp-3 whitespace-pre-line">{h.text}</p>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

export default function KnowledgeBasePage() {
  const { user } = useAuth()
  const canEdit = user.role === 'admin'
  const status = useFetch(() => api.get('/kb/status'), [])
  const docs = useFetch(() => api.get('/kb/documents'), [])
  const refresh = () => { status.reload(); docs.reload() }
  const s = status.data

  return (
    <>
      <PageHeader
        title="Knowledge base"
        subtitle={canEdit ? 'Documents the AI assistant is allowed to answer from.' : 'Documents the AI assistant answers from. Only administrators can change them.'}
      />

      {s && (
        <div className="mb-6 border-l-4 border-carbon-blue bg-white px-4 py-3 text-sm" data-testid="kb-status">
          <p>
            <strong>{s.ai.mode_label}</strong> · {s.documents} documents · {s.chunks} passages
          </p>
          <p className="text-neutral-600">
            Search: {s.ai.embedder.kind} (<code>{s.ai.embedder.name}</code>) · answers: {s.ai.generator.kind} · similarity ≥ {s.ai.thresholds.min_score}, term coverage ≥ {s.ai.thresholds.min_term_coverage}
          </p>
          {s.ai.notes.map((n) => <p key={n} className="text-yellow-800">{n}</p>)}
          {s.stale_documents > 0 && (
            <p className="mt-1 text-yellow-800">{s.stale_documents} document(s) were indexed with a different search model and are not being searched. Re-index them.</p>
          )}
        </div>
      )}
      {status.error && <div className="mb-6"><ErrorState error={status.error} onRetry={status.reload} /></div>}

      {canEdit && <UploadCard status={s} onUploaded={refresh} />}

      <section className="card overflow-x-auto" aria-label="Documents">
        {docs.loading && !docs.data && <Loading label="Loading documents…" />}
        {docs.error && <ErrorState error={docs.error} onRetry={docs.reload} />}
        {docs.data && docs.data.length === 0 && (
          <EmptyState title="The knowledge base is empty">
            {canEdit ? 'Upload a PDF or TXT file above. Until then the assistant will say it has no information.' : 'An administrator needs to upload documents before the assistant can answer.'}
          </EmptyState>
        )}
        {docs.data && docs.data.length > 0 && (
          <table className="w-full">
            <thead className="bg-neutral-100">
              <tr><th className="th">Document</th><th className="th">Audience</th><th className="th">Index</th><th className="th">Actions</th></tr>
            </thead>
            <tbody>
              {docs.data.map((d) => <DocumentRow key={d.id} doc={d} canEdit={canEdit} onChanged={refresh} />)}
            </tbody>
          </table>
        )}
      </section>

      <SearchTester />
    </>
  )
}
