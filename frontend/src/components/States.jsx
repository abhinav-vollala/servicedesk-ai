import { Link } from 'react-router-dom'

export function Spinner({ className = 'h-5 w-5' }) {
  return (
    <span
      className={`inline-block animate-spin rounded-full border-2 border-neutral-300 border-t-carbon-blue ${className}`}
      aria-hidden="true"
    />
  )
}

export function Loading({ label = 'Loading…' }) {
  return (
    <div className="flex items-center gap-3 p-8 text-sm text-neutral-600" role="status" aria-live="polite">
      <Spinner />
      {label}
    </div>
  )
}

export function EmptyState({ title, children, action }) {
  return (
    <div className="p-10 text-center">
      <p className="text-base font-medium">{title}</p>
      {children && <p className="mx-auto mt-1 max-w-md text-sm text-neutral-600">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}

// Explains the failure in plain language, with a retry where it makes sense.
export function ErrorState({ error, onRetry, backTo }) {
  let title = 'Something went wrong'
  let message = error?.message ?? 'An unexpected error occurred.'
  if (error?.status === 0) title = 'Cannot reach the server'
  if (error?.status === 403) title = 'Access denied'
  if (error?.status === 404) title = 'Not found'
  return (
    <div role="alert" className="border-l-4 border-red-600 bg-white p-6">
      <p className="font-medium">{title}</p>
      <p className="mt-1 text-sm text-neutral-700">{message}</p>
      <div className="mt-4 flex gap-3">
        {onRetry && error?.status !== 403 && error?.status !== 404 && (
          <button type="button" className="btn btn-primary btn-sm" onClick={onRetry}>
            Try again
          </button>
        )}
        {backTo && (
          <Link to={backTo.to} className="btn btn-outline btn-sm">
            {backTo.label}
          </Link>
        )}
      </div>
    </div>
  )
}

const ALERT_STYLES = {
  info: 'border-carbon-blue bg-blue-50',
  success: 'border-green-600 bg-green-50',
  error: 'border-red-600 bg-red-50',
  warning: 'border-yellow-500 bg-yellow-50',
}

export function Alert({ tone = 'info', children }) {
  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      className={`border-l-4 px-4 py-3 text-sm ${ALERT_STYLES[tone]}`}
    >
      {children}
    </div>
  )
}

export function PageHeader({ title, subtitle, actions }) {
  return (
    <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 className="text-2xl font-light">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-neutral-600">{subtitle}</p>}
      </div>
      {actions && <div className="flex gap-2">{actions}</div>}
    </div>
  )
}
