import { STATUS_LABEL } from '../lib/constants'

// Every badge carries a text label, so meaning never depends on colour alone.
const TAG = 'inline-flex items-center whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium'

const STATUS_STYLE = {
  open: 'bg-blue-100 text-blue-900',
  in_progress: 'bg-purple-100 text-purple-900',
  waiting: 'bg-yellow-100 text-yellow-900',
  resolved: 'bg-green-100 text-green-900',
  closed: 'bg-neutral-200 text-neutral-800',
}
const PRIORITY_STYLE = {
  Critical: 'bg-red-100 text-red-900',
  High: 'bg-orange-100 text-orange-900',
  Medium: 'bg-yellow-100 text-yellow-900',
  Low: 'bg-neutral-200 text-neutral-800',
}

export function StatusBadge({ status }) {
  return <span className={`${TAG} ${STATUS_STYLE[status] ?? ''}`}>{STATUS_LABEL[status] ?? status}</span>
}

export function PriorityBadge({ priority }) {
  return <span className={`${TAG} ${PRIORITY_STYLE[priority] ?? ''}`}>{priority}</span>
}

export function Tag({ children, tone = 'neutral' }) {
  const tones = {
    neutral: 'bg-neutral-200 text-neutral-800',
    red: 'bg-red-100 text-red-900',
    blue: 'bg-blue-100 text-blue-900',
    yellow: 'bg-yellow-100 text-yellow-900',
    green: 'bg-green-100 text-green-900',
  }
  return <span className={`${TAG} ${tones[tone]}`}>{children}</span>
}
