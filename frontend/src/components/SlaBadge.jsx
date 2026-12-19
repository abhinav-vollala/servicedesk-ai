import { Tag } from './Badges'
import { formatDateTime, formatDuration } from '../lib/format'

// Every state has a text label and a sentence, so meaning never depends on colour.
const STATE = {
  untracked: ['Not tracked', 'neutral'],
  on_track: ['On track', 'blue'],
  at_risk: ['At risk', 'yellow'],
  breached: ['Breached', 'red'],
  paused: ['Paused: waiting', 'yellow'],
  met: ['SLA met', 'green'],
  missed: ['SLA missed', 'red'],
}

function describe(sla) {
  const left = sla.remaining_seconds
  switch (sla.state) {
    case 'untracked':
      return 'This ticket has no SLA clock (it was created before automation, or automation was off).'
    case 'paused':
      return `Clock stopped while waiting. ${formatDuration(left)} will be left when it resumes.`
    case 'breached':
      return `Overdue by ${formatDuration(left)} (was due ${formatDateTime(sla.due_at)}).`
    case 'met':
    case 'missed':
      return `Due ${formatDateTime(sla.due_at)}.`
    default:
      return `${formatDuration(left)} left, due ${formatDateTime(sla.due_at)}.`
  }
}

export default function SlaBadge({ sla }) {
  if (!sla) return null
  const [label, tone] = STATE[sla.state] ?? [sla.state, 'neutral']
  return (
    <span className="block">
      <Tag tone={tone}>{label}</Tag>
      {sla.escalation_level > 0 && <span className="ml-2 text-xs text-neutral-600">escalation level {sla.escalation_level}</span>}
      <span className="mt-1 block text-xs text-neutral-600">{describe(sla)}</span>
    </span>
  )
}
