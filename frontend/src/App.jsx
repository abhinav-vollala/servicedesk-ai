import { useEffect, useState } from 'react'

// Phase 2 placeholder: proves frontend -> Vite proxy -> FastAPI works.
export default function App() {
  const [health, setHealth] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    fetch('/api/health')
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        return res.json()
      })
      .then(setHealth)
      .catch((err) => setError(err.message))
  }, [])

  return (
    <div className="min-h-screen">
      <header className="bg-carbon-gray-100 px-6 py-3 text-sm font-semibold text-white">
        ServiceDesk AI
      </header>
      <main className="mx-auto max-w-xl p-6">
        <h1 className="mb-4 text-2xl font-light">System status</h1>
        {!health && !error && <p>Connecting to backend…</p>}
        {error && (
          <p role="alert" className="border-l-4 border-red-600 bg-white p-4">
            Backend unreachable: {error}. Is uvicorn running on port 8000?
          </p>
        )}
        {health && (
          <dl className="space-y-2 border-l-4 border-carbon-blue bg-white p-4">
            <div><dt className="text-xs text-gray-600">API</dt><dd>{health.status}</dd></div>
            <div><dt className="text-xs text-gray-600">Environment</dt><dd>{health.environment}</dd></div>
            <div>
              <dt className="text-xs text-gray-600">AI mode</dt>
              <dd>{health.ai_mode === 'ibm' ? 'IBM watsonx' : 'Local fallback (no IBM)'}</dd>
            </div>
          </dl>
        )}
      </main>
    </div>
  )
}
