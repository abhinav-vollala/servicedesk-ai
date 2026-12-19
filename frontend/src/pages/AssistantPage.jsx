import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { Tag } from '../components/Badges'
import { Alert, PageHeader, Spinner } from '../components/States'
import { useFetch } from '../hooks/useFetch'

const SAMPLES = [
  'My VPN keeps disconnecting every few minutes. What can I try?',
  'How do I reset a forgotten password?',
  'Outlook is not syncing my inbox',
  'How long is an account locked after failed sign-ins?',
]

const TYPE_TAG = {
  answer: { label: 'Answer from the knowledge base', tone: 'blue' },
  no_answer: { label: 'Not enough information', tone: 'yellow' },
  clarification: { label: 'Needs more detail', tone: 'neutral' },
}

// "Page 2" for PDFs; text files have no pages, so say so instead of inventing one.
const pageLabel = (page) => (page == null ? 'text file' : `page ${page}`)

function Marker({ n, onClick }) {
  return (
    <button
      type="button"
      onClick={() => onClick(n)}
      className="mx-0.5 inline-flex h-5 min-w-5 cursor-pointer items-center justify-center rounded-sm bg-blue-100 px-1 text-xs font-medium text-blue-900 hover:bg-blue-200 focus-visible:outline-2 focus-visible:outline-carbon-blue"
      aria-label={`Show source ${n}`}
    >
      {n}
    </button>
  )
}

function SourceCard({ citation, highlighted }) {
  return (
    <li
      id={`source-${citation.message}-${citation.n}`}
      className={`border bg-white p-3 text-sm ${highlighted ? 'border-carbon-blue ring-2 ring-blue-200' : 'border-neutral-300'}`}
    >
      <p className="font-medium">
        <span className="mr-2 inline-flex h-5 min-w-5 items-center justify-center rounded-sm bg-blue-100 px-1 text-xs text-blue-900">
          {citation.n}
        </span>
        {citation.document_name}
        <span className="ml-2 font-normal text-neutral-600">· {pageLabel(citation.page_number)}</span>
      </p>
      <blockquote className="mt-2 max-h-40 overflow-y-auto whitespace-pre-line border-l-2 border-neutral-300 pl-3 text-neutral-700">
        {citation.snippet}
      </blockquote>
    </li>
  )
}

function AssistantMessage({ message, canReport, onReport }) {
  const [highlight, setHighlight] = useState(null)
  const tag = TYPE_TAG[message.type] ?? TYPE_TAG.no_answer
  const citations = message.citations.map((c) => ({ ...c, message: message.id }))

  function showSource(n) {
    setHighlight(n)
    document.getElementById(`source-${message.id}-${n}`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }

  return (
    <div className="max-w-3xl">
      <div className="mb-1 flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-neutral-600">AI assistant</span>
        <Tag tone={tag.tone}>{tag.label}</Tag>
      </div>
      <div className="card p-4">
        {message.type === 'answer' ? (
          <>
            <p className="text-sm text-neutral-600">Here is what the knowledge base says:</p>
            {message.points.map((point, i) => (
              <div key={i} className="mt-3">
                {/* textContent only: documents are untrusted, so nothing is ever rendered as HTML. */}
                <p className="whitespace-pre-line text-sm leading-relaxed">
                  {point.text}
                  <span className="ml-1">
                    {point.citations.map((n) => <Marker key={n} n={n} onClick={showSource} />)}
                  </span>
                </p>
              </div>
            ))}
          </>
        ) : (
          <p className="text-sm leading-relaxed">{message.content}</p>
        )}
        {message.type === 'no_answer' && (
          <p className="mt-2 text-sm text-neutral-600">
            Nothing was guessed. {canReport ? 'You can send this to the support team instead.' : 'Try rephrasing the question.'}
          </p>
        )}
      </div>

      {citations.length > 0 && (
        <div className="mt-3">
          <p className="mb-2 text-xs font-medium uppercase tracking-wide text-neutral-600">
            Sources ({citations.length})
          </p>
          <ul className="space-y-2">
            {citations.map((c) => <SourceCard key={c.n} citation={c} highlighted={highlight === c.n} />)}
          </ul>
        </div>
      )}

      {message.contextUsed && (
        <p className="mt-2 text-xs text-neutral-600">Understood as a follow-up to your earlier question.</p>
      )}
      {message.type === 'no_answer' && canReport && (
        <button type="button" className="btn btn-outline btn-sm mt-3" onClick={onReport}>
          Create a ticket from this conversation
        </button>
      )}
    </div>
  )
}

export default function AssistantPage() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const status = useFetch(() => api.get('/chat/status'), [])
  const [messages, setMessages] = useState([])
  const [conversationId, setConversationId] = useState(null)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const bottom = useRef(null)
  const input = useRef(null)
  const canReport = user.role === 'employee'

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages, busy])

  async function send(text) {
    const message = text.trim()
    if (!message || busy) return
    setError('')
    setBusy(true)
    setDraft('')
    setMessages((m) => [...m, { id: `u${m.length}`, sender: 'user', content: message }])
    try {
      const r = await api.post('/chat/ask', { message, conversation_id: conversationId })
      setConversationId(r.conversation_id)
      setMessages((m) => [
        ...m,
        { id: r.message_id, sender: 'assistant', content: r.answer, type: r.type, points: r.points, citations: r.citations, contextUsed: r.context_used },
      ])
    } catch (err) {
      setError(err.message)
      setDraft(message) // give the text back so nothing the user typed is lost
      setMessages((m) => m.slice(0, -1))
    } finally {
      setBusy(false)
      input.current?.focus()
    }
  }

  // Step 1 asks for confirmation (a ticket is a real request to the support team); step 2 creates it.
  const [confirmTicket, setConfirmTicket] = useState(false)
  const [creating, setCreating] = useState(false)

  async function createTicket() {
    setCreating(true)
    setError('')
    try {
      const ticket = await api.post(`/chat/conversations/${conversationId}/ticket`, {})
      navigate(`/tickets/${ticket.id}`)
    } catch (err) {
      setError(err.message)
      setConfirmTicket(false)
    } finally {
      setCreating(false)
    }
  }

  function newChat() {
    setMessages([])
    setConversationId(null)
    setConfirmTicket(false)
    setError('')
  }

  const info = status.data
  return (
    <>
      <PageHeader
        title="AI assistant"
        subtitle="Ask an IT question. Answers come only from the knowledge base, with the source shown."
        actions={messages.length > 0 && <button type="button" className="btn btn-outline btn-sm" onClick={newChat}>New chat</button>}
      />

      <div className="flex min-h-[28rem] flex-col">
        <div className="flex-1 space-y-5" aria-live="polite">
          {messages.length === 0 && (
            <div className="card p-6">
              <p className="font-medium">What can I help with?</p>
              <p className="mt-1 text-sm text-neutral-600">
                I search the company knowledge base and quote what it says. If it has no answer I will say so
                rather than guess.
              </p>
              <div className="mt-4 flex flex-wrap gap-2">
                {SAMPLES.map((q) => (
                  <button key={q} type="button" className="btn btn-outline btn-sm h-auto py-2 text-left" onClick={() => send(q)} disabled={busy}>
                    {q}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((m) =>
            m.sender === 'user' ? (
              <div key={m.id} className="flex justify-end">
                <p className="max-w-xl whitespace-pre-line bg-carbon-blue px-4 py-2 text-sm text-white">{m.content}</p>
              </div>
            ) : (
              <AssistantMessage key={m.id} message={m} canReport={canReport} onReport={() => setConfirmTicket(true)} />
            ),
          )}

          {busy && (
            <div className="flex items-center gap-2 text-sm text-neutral-600" role="status">
              <Spinner className="h-4 w-4" /> Searching the knowledge base…
            </div>
          )}
          <div ref={bottom} />
        </div>

        {canReport && conversationId && messages.length > 0 && !confirmTicket && (
          <p className="mt-4 text-sm">
            Still stuck?{' '}
            <button type="button" className="text-carbon-blue underline" onClick={() => setConfirmTicket(true)}>
              Create a ticket from this conversation
            </button>
          </p>
        )}
        {confirmTicket && (
          <div className="mt-4 border-l-4 border-carbon-blue bg-blue-50 p-3 text-sm" role="alertdialog" aria-label="Confirm ticket">
            <p>This sends the conversation so far to the support team as a new ticket. You can add more detail afterwards.</p>
            <div className="mt-2 flex gap-2">
              <button type="button" className="btn btn-primary btn-sm" onClick={createTicket} disabled={creating}>
                {creating && <Spinner className="h-4 w-4" />}Create ticket
              </button>
              <button type="button" className="btn btn-outline btn-sm" onClick={() => setConfirmTicket(false)} disabled={creating}>Cancel</button>
            </div>
          </div>
        )}

        {error && (
          <div className="mt-4">
            <Alert tone="error">{error} Your message is back in the box, so you can try again.</Alert>
          </div>
        )}

        <form
          className="mt-4 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            send(draft)
          }}
        >
          <label htmlFor="question" className="sr-only">Your question</label>
          <textarea
            id="question"
            ref={input}
            className="field flex-1"
            rows={2}
            maxLength={1000}
            value={draft}
            placeholder="Ask a question, for example: How do I reset my password?"
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                send(draft)
              }
            }}
          />
          <button type="submit" className="btn btn-primary self-end" disabled={busy || !draft.trim()}>
            Ask
          </button>
        </form>

        {/* Always say which AI is answering, so local fallback is never mistaken for IBM. */}
        <p className="mt-3 text-xs text-neutral-600" data-testid="ai-mode">
          {info
            ? <>Mode: <strong>{info.mode_label}</strong> · search: {info.embedder_kind} · answers: {info.generator_kind}. </>
            : status.error ? 'AI status unavailable. ' : ''}
          {info?.embedder_kind === 'lexical' && 'The word-matching fallback is active, so results are weaker. '}
          {user.role !== 'employee' && <Link to="/knowledge-base" className="underline">Manage the knowledge base</Link>}
        </p>
      </div>
    </>
  )
}
