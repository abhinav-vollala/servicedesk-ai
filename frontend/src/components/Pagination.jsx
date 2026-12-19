export default function Pagination({ total, limit, offset, onChange }) {
  if (total <= limit) return null
  const from = offset + 1
  const to = Math.min(offset + limit, total)
  return (
    <nav className="flex items-center justify-between border-t border-neutral-200 px-4 py-3 text-sm" aria-label="Pagination">
      <span className="text-neutral-600">
        {from}–{to} of {total}
      </span>
      <div className="flex gap-2">
        <button type="button" className="btn btn-outline btn-sm" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>
          Previous
        </button>
        <button type="button" className="btn btn-outline btn-sm" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>
          Next
        </button>
      </div>
    </nav>
  )
}
