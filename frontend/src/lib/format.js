const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })

export function formatDateTime(iso) {
  return iso ? dateTime.format(new Date(iso)) : '—'
}

export function timeAgo(iso) {
  const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (seconds < 60) return 'just now'
  const units = [
    [60, 'min'],
    [3600, 'hr'],
    [86400, 'day'],
  ]
  let label = 'min'
  let divisor = 60
  for (const [size, name] of units) {
    if (seconds >= size) {
      divisor = size
      label = name
    }
  }
  const n = Math.floor(seconds / divisor)
  return `${n} ${label}${n === 1 ? '' : 's'} ago`
}

// 3 h 20 min / 45 min / under a minute
export function formatDuration(totalSeconds) {
  const seconds = Math.abs(Math.round(totalSeconds))
  if (seconds < 60) return 'under a minute'
  const days = Math.floor(seconds / 86400)
  const hours = Math.floor((seconds % 86400) / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  if (days) return `${days} d ${hours} h`
  if (hours) return `${hours} h ${minutes} min`
  return `${minutes} min`
}

export function formatHours(hours) {
  if (hours == null) return '—'
  return hours >= 48 ? `${(hours / 24).toFixed(1)} days` : `${hours} hrs`
}
