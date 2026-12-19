import { useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { useFetch } from '../hooks/useFetch'
import { NAV, ROLE_LABEL } from '../lib/constants'
import NotificationBell from './NotificationBell'

function isActive(item, pathname) {
  if (item.exact) return pathname === item.to
  if (item.excludes && pathname.startsWith(item.excludes)) return false
  return pathname === item.to || pathname.startsWith(`${item.to}/`)
}

// Honest labelling: shows which AI mode the backend is really running in.
function AiModeNote() {
  const { data } = useFetch(() => api.get('/health'), [])
  if (!data) return null
  const ibm = data.ai_mode === 'ibm'
  return (
    <p className="border-t border-neutral-200 p-4 text-xs text-neutral-600">
      AI mode: <strong>{ibm ? 'IBM watsonx' : 'Local fallback (no IBM)'}</strong>
    </p>
  )
}

export default function AppShell() {
  const { user, logout } = useAuth()
  const { pathname } = useLocation()
  const [menuOpen, setMenuOpen] = useState(false)

  return (
    <div className="flex min-h-screen flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-white focus:p-3">
        Skip to main content
      </a>

      <header className="sticky top-0 z-30 flex h-12 items-center gap-3 bg-carbon-gray-100 px-4 text-white">
        <button
          type="button"
          className="cursor-pointer text-xl leading-none md:hidden"
          aria-label="Toggle navigation menu"
          aria-expanded={menuOpen}
          onClick={() => setMenuOpen((o) => !o)}
        >
          ☰
        </button>
        <Link to="/" className="text-sm font-semibold">
          ServiceDesk <span className="font-light">AI</span>
        </Link>
        <div className="ml-auto flex items-center gap-4 text-sm">
          <NotificationBell />
          <span className="hidden sm:inline">
            {user.full_name} <span className="text-neutral-400">· {ROLE_LABEL[user.role]}</span>
          </span>
          <button type="button" className="cursor-pointer underline-offset-2 hover:underline" onClick={() => logout()}>
            Sign out
          </button>
        </div>
      </header>

      <div className="flex flex-1">
        {menuOpen && (
          <div className="fixed inset-0 z-10 bg-black/40 md:hidden" onClick={() => setMenuOpen(false)} aria-hidden="true" />
        )}
        <aside
          className={`fixed inset-y-12 left-0 z-20 flex w-64 flex-col justify-between border-r border-neutral-200 bg-white transition-transform md:static md:translate-x-0 ${
            menuOpen ? 'translate-x-0' : '-translate-x-full'
          }`}
        >
          <nav aria-label="Main navigation" className="py-2">
            {NAV[user.role].map((item) => {
              const active = isActive(item, pathname)
              return (
                <Link
                  key={item.to}
                  to={item.to}
                  onClick={() => setMenuOpen(false)}
                  aria-current={active ? 'page' : undefined}
                  className={`block border-l-4 px-4 py-3 text-sm ${
                    active ? 'border-carbon-blue bg-neutral-100 font-medium' : 'border-transparent hover:bg-neutral-50'
                  }`}
                >
                  {item.label}
                </Link>
              )
            })}
          </nav>
          <AiModeNote />
        </aside>

        <main id="main" tabIndex={-1} className="min-w-0 flex-1 p-4 md:p-8">
          <div className="mx-auto max-w-6xl">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  )
}
