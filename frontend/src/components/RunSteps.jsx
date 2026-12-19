import { api } from '../api/client'
import { useFetch } from '../hooks/useFetch'
import { STEP_STATUS } from '../lib/constants'
import { formatDateTime } from '../lib/format'
import { Tag } from './Badges'
import { ErrorState, Loading } from './States'

// The steps of one workflow run: loaded only when the row is opened.
export default function RunSteps({ runId }) {
  const { data, error, loading, reload } = useFetch(() => api.get(`/workflow/runs/${runId}`), [runId])
  if (error) return <ErrorState error={error} onRetry={reload} />
  if (loading || !data) return <Loading label="Loading steps…" />
  return (
    <div className="space-y-2">
      {data.error && <p className="text-xs text-red-800">Last error: {data.error}</p>}
      {data.next_retry_at && data.status === 'failed' && (
        <p className="text-xs text-neutral-600">Automatic retry after {formatDateTime(data.next_retry_at)} (attempt {data.attempt} of {data.max_attempts}).</p>
      )}
      <ol className="space-y-2">
        {data.steps.map((s, i) => {
          const [label, tone] = STEP_STATUS[s.status] ?? [s.status, 'neutral']
          return (
            <li key={i} className="border-l-2 border-neutral-300 pl-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{s.step.replaceAll('_', ' ')}</span>
                <Tag tone={tone}>{label}</Tag>
                <span className="text-xs text-neutral-600">
                  {formatDateTime(s.created_at)}{s.duration_ms != null && ` · ${s.duration_ms} ms`} · local
                </span>
              </div>
              {s.outcome && <p className="mt-0.5">{s.outcome}</p>}
              {s.detail && <p className="mt-0.5 text-xs text-neutral-600">{s.detail}</p>}
            </li>
          )
        })}
        {data.steps.length === 0 && <li className="text-sm text-neutral-600">No steps were recorded.</li>}
      </ol>
    </div>
  )
}
