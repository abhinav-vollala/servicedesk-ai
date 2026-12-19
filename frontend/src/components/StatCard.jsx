// A headline number. Not a chart, just a labelled value.
export default function StatCard({ label, value, hint }) {
  return (
    <div className="card p-4">
      <p className="text-xs text-neutral-600">{label}</p>
      <p className="mt-2 text-3xl font-light">{value}</p>
      {hint && <p className="mt-1 text-xs text-neutral-600">{hint}</p>}
    </div>
  )
}
