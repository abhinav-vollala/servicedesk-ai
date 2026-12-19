import { Link } from 'react-router-dom'

export default function NotFoundPage() {
  return (
    <div className="card p-10 text-center">
      <p className="text-lg font-medium">Page not found</p>
      <p className="mt-1 text-sm text-neutral-600">The page you are looking for does not exist.</p>
      <Link to="/" className="btn btn-primary mt-4">Back to dashboard</Link>
    </div>
  )
}
