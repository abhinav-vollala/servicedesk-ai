// Values mirror backend/app/enums.py. Keep the two in sync.

export const STATUSES = [
  ['open', 'Open'],
  ['in_progress', 'In progress'],
  ['waiting', 'Waiting'],
  ['resolved', 'Resolved'],
  ['closed', 'Closed'],
]
export const STATUS_LABEL = Object.fromEntries(STATUSES)

export const PRIORITIES = ['Critical', 'High', 'Medium', 'Low']
export const CATEGORIES = ['Network', 'Hardware', 'Software', 'Account and Access', 'Email', 'Other']

export const ROLE_LABEL = { employee: 'Employee', agent: 'Support agent', admin: 'Administrator' }

// Sidebar links per role. `match` decides when the link is highlighted.
export const NAV = {
  employee: [
    { to: '/', label: 'Dashboard', exact: true },
    { to: '/tickets', label: 'My tickets', excludes: '/tickets/new' },
    { to: '/tickets/new', label: 'Report an issue' },
    { to: '/assistant', label: 'AI assistant' },
  ],
  agent: [
    { to: '/', label: 'Dashboard', exact: true },
    { to: '/tickets', label: 'Ticket queue' },
    { to: '/assistant', label: 'AI assistant' },
    { to: '/knowledge-base', label: 'Knowledge base' },
    { to: '/workflow', label: 'Workflow history' },
  ],
  admin: [
    { to: '/', label: 'Dashboard', exact: true },
    { to: '/tickets', label: 'All tickets' },
    { to: '/assistant', label: 'AI assistant' },
    { to: '/knowledge-base', label: 'Knowledge base' },
    { to: '/workflow', label: 'Workflow and approvals' },
    { to: '/automation', label: 'Automation rules' },
    { to: '/users', label: 'Users' },
  ],
}

export const WORKFLOW_LABEL = {
  intake: 'Ticket intake',
  sla_warning: 'SLA warning',
  sla_breach: 'SLA breach',
  manual_escalation: 'Manual escalation',
}
export const RUN_STATUS = {
  running: ['Running', 'blue'],
  succeeded: ['Succeeded', 'green'],
  failed: ['Failed', 'red'],
  awaiting_approval: ['Waiting for approval', 'yellow'],
  cancelled: ['Stopped', 'neutral'],
}
export const STEP_STATUS = { success: ['Done', 'green'], skipped: ['Skipped', 'neutral'], failed: ['Failed', 'red'], awaiting_approval: ['Needs approval', 'yellow'] }

export const TICKETS_TITLE = { employee: 'My tickets', agent: 'Ticket queue', admin: 'All tickets' }
