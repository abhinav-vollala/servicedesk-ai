import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { api } from '../api/client'
import { timeAgo } from '../lib/format'

const POLL_MS = 30000

// In-app notifications for the signed-in user only (the API cannot return anyone else's).
export default function NotificationBell() {
  const [open, setOpen] = useState(false)
  const [data, setData] = useState({ items: [], unread: 0 })
  const [loaded, setLoaded] = useState(false)
  const { pathname } = useLocation()
  const box = useRef(null)

  const load = useCallback(async () => {
    try {
      setData(await api.get('/notifications', { limit: 15 }))
      setLoaded(true)
    } catch {
      /* a failed poll is not worth interrupting the user; the next poll retries */
    }
  }, [])

  // Refresh on every page change (so a notification caused by what you just did shows up at once)
  // and on a slow timer for things that happen while you sit on one page.
  useEffect(() => {
    const first = setTimeout(load, 0)
    return () => clearTimeout(first)
  }, [load, pathname])

  useEffect(() => {
    const timer = setInterval(load, POLL_MS)
    return () => clearInterval(timer)
  }, [load])

  useEffect(() => {
    if (!open) return undefined
    const onKey = (e) => e.key === 'Escape' && setOpen(false)
    const onClick = (e) => box.current && !box.current.contains(e.target) && setOpen(false)
    document.addEventListener('keydown', onKey)
    document.addEventListener('mousedown', onClick)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('mousedown', onClick)
    }
  }, [open])

  async function markRead(item) {
    if (!item.read) {
      await api.post(`/notifications/${item.id}/read`).catch(() => {})
      load()
    }
    setOpen(false)
  }

  async function readAll() {
    await api.post('/notifications/read-all').catch(() => {})
    load()
  }

  return (
    <div className="relative" ref={box}>
      <button
        type="button"
        className="relative cursor-pointer px-1"
        aria-label={`Notifications, ${data.unread} unread`}
        aria-expanded={open}
        aria-haspopup="true"
        onClick={() => {
          setOpen((o) => !o)
          load()
        }}
      >
        <span aria-hidden="true">🔔</span>
        {data.unread > 0 && (
          <span className="absolute -right-1 -top-2 min-w-4 rounded-full bg-red-600 px-1 text-center text-[10px] font-semibold leading-4" data-testid="unread-count">
            {data.unread > 9 ? '9+' : data.unread}
          </span>
        )}
      </button>
      {open && (
        <div className="absolute right-0 z-40 mt-2 w-80 max-w-[90vw] border border-neutral-300 bg-white text-neutral-900 shadow-lg" role="region" aria-label="Notifications">
          <div className="flex items-center justify-between border-b border-neutral-200 px-3 py-2">
            <h2 className="text-sm font-semibold">Notifications</h2>
            <button type="button" className="text-xs text-carbon-blue hover:underline disabled:text-neutral-400" disabled={data.unread === 0} onClick={readAll}>
              Mark all read
            </button>
          </div>
          {!loaded ? (
            <p className="p-4 text-sm text-neutral-600">Loading…</p>
          ) : data.items.length === 0 ? (
            <p className="p-4 text-sm text-neutral-600">Nothing yet.</p>
          ) : (
            <ul className="max-h-96 overflow-y-auto">
              {data.items.map((n) => (
                <li key={n.id} className="border-b border-neutral-100 last:border-0">
                  <Link
                    to={n.ticket_id ? `/tickets/${n.ticket_id}` : '/'}
                    onClick={() => markRead(n)}
                    className={`block px-3 py-2 text-sm hover:bg-neutral-50 ${n.read ? 'text-neutral-600' : 'font-medium'}`}
                  >
                    {n.message}
                    <span className="mt-0.5 block text-xs font-normal text-neutral-500">
                      {timeAgo(n.created_at)}{!n.read && ' · unread'}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}
