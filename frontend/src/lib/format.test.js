import { afterEach, describe, expect, it, vi } from 'vitest'
import { formatDuration, formatHours, timeAgo } from './format'

describe('formatDuration', () => {
  it.each([
    [0, 'under a minute'],
    [59, 'under a minute'],
    [60, '1 min'],
    [45 * 60, '45 min'],
    [3 * 3600 + 20 * 60, '3 h 20 min'],
    [2 * 86400 + 5 * 3600, '2 d 5 h'],
  ])('%s seconds is "%s"', (seconds, expected) => {
    expect(formatDuration(seconds)).toBe(expected)
  })

  it('treats overdue (negative) time the same as time left, so callers choose the wording', () => {
    expect(formatDuration(-3600)).toBe('1 h 0 min')
  })
})

describe('formatHours', () => {
  it('shows a dash when there is no data yet', () => {
    expect(formatHours(null)).toBe('—')
    expect(formatHours(undefined)).toBe('—')
  })
})

describe('timeAgo', () => {
  afterEach(() => vi.useRealTimers())
  const at = (offsetSeconds) => new Date(Date.parse('2026-12-19T12:00:00Z') - offsetSeconds * 1000).toISOString()

  it.each([
    [5, 'just now'],
    [90, '1 min ago'],
    [3 * 3600, '3 hrs ago'],
    [86400, '1 day ago'],
    [3 * 86400, '3 days ago'],
  ])('%s seconds ago reads "%s"', (seconds, expected) => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-12-19T12:00:00Z'))
    expect(timeAgo(at(seconds))).toBe(expected)
  })

  it('never shows a negative time when the server clock is slightly ahead', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-12-19T12:00:00Z'))
    expect(timeAgo(at(-30))).toBe('just now')
  })
})
