import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import SlaBadge from './SlaBadge'

const base = { due_at: '2026-12-20T10:00:00Z', remaining_seconds: 5400, paused: false, escalation_level: 0 }

describe('SlaBadge', () => {
  it('renders nothing for employees (no SLA object)', () => {
    const { container } = render(<SlaBadge sla={null} />)
    expect(container).toBeEmptyDOMElement()
  })

  it.each([
    ['on_track', 'On track'],
    ['at_risk', 'At risk'],
    ['breached', 'Breached'],
    ['paused', 'Paused: waiting'],
    ['met', 'SLA met'],
    ['missed', 'SLA missed'],
    ['untracked', 'Not tracked'],
  ])('shows a text label for %s, never colour alone', (state, label) => {
    render(<SlaBadge sla={{ ...base, state }} />)
    expect(screen.getByText(label)).toBeInTheDocument()
  })

  it('says how much time is left', () => {
    render(<SlaBadge sla={{ ...base, state: 'on_track' }} />)
    expect(screen.getByText(/1 h 30 min left/)).toBeInTheDocument()
  })

  it('says how overdue a breached ticket is', () => {
    render(<SlaBadge sla={{ ...base, state: 'breached', remaining_seconds: -7200 }} />)
    expect(screen.getByText(/Overdue by 2 h 0 min/)).toBeInTheDocument()
  })

  it('explains that the clock is stopped while waiting', () => {
    render(<SlaBadge sla={{ ...base, state: 'paused', paused: true }} />)
    expect(screen.getByText(/Clock stopped while waiting/)).toBeInTheDocument()
  })

  it('shows the escalation level once the ticket has been escalated', () => {
    render(<SlaBadge sla={{ ...base, state: 'on_track', escalation_level: 2 }} />)
    expect(screen.getByText(/escalation level 2/)).toBeInTheDocument()
  })

  it('explains an untracked legacy ticket instead of showing a clock', () => {
    render(<SlaBadge sla={{ ...base, state: 'untracked', due_at: null, remaining_seconds: null }} />)
    expect(screen.getByText(/no SLA clock/)).toBeInTheDocument()
  })
})
