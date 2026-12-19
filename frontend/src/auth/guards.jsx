import { Link, Navigate, useLocation } from 'react-router-dom'
import { ErrorState, Loading } from '../components/States'
import { useAuth } from './AuthContext'

export function Unauthorized() {
  return (
    <div className="card p-10 text-center">
      <p className="text-lg font-medium">You do not have access to this page</p>
      <p className="mt-1 text-sm text-neutral-600">Your role does not include this area.</p>
      <Link to="/" className="btn btn-primary mt-4">Back to dashboard</Link>
    </div>
  )
}

// Wrap the app layout: only signed-in users get through.
export function RequireAuth({ children }) {
  const { user, status, retry } = useAuth()
  const location = useLocation()
  if (status === 'loading') return <Loading label="Restoring your session…" />
  if (status === 'unreachable') {
    return (
      <div className="mx-auto max-w-lg p-8">
        <ErrorState error={{ status: 0, message: 'The backend is not responding. Start it and try again.' }} onRetry={retry} />
      </div>
    )
  }
  if (!user) return <Navigate to="/login" replace state={{ from: location }} />
  return children
}

// Wrap individual pages: only the listed roles see them, others get the unauthorized state.
export function RequireRole({ roles, children }) {
  const { user } = useAuth()
  return roles.includes(user.role) ? children : <Unauthorized />
}
