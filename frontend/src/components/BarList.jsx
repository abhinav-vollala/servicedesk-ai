import { Link } from 'react-router-dom'

// Horizontal bars for one measure (ticket counts). One hue because it is one series;
// values are printed as text so nothing relies on reading the bar length alone.
// Each row is a link to the matching filtered ticket list when `to` is given.
export default function BarList({ title, items }) {
  const max = Math.max(1, ...items.map((i) => i.value))
  return (
    <section className="card p-4" aria-label={title}>
      <h2 className="mb-3 text-sm font-semibold">{title}</h2>
      <ul className="space-y-2">
        {items.map(({ label, value, to }) => {
          const row = (
            <>
              <span className="w-36 shrink-0 truncate text-sm text-neutral-700">{label}</span>
              <span className="h-2 flex-1 bg-neutral-100" aria-hidden="true">
                <span
                  className="block h-2 rounded-r bg-carbon-blue"
                  style={{ width: `${(value / max) * 100}%` }}
                />
              </span>
              <span className="w-8 shrink-0 text-right text-sm tabular-nums">{value}</span>
            </>
          )
          return (
            <li key={label}>
              {to ? (
                <Link to={to} className="flex items-center gap-3 hover:bg-neutral-50" title={`View ${label} tickets`}>
                  {row}
                </Link>
              ) : (
                <div className="flex items-center gap-3">{row}</div>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}
