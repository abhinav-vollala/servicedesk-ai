import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { renderApp, reply } from '../test/utils'

const HOURS = { Critical: 4, High: 8, Medium: 24, Low: 72 }
const rule = (over = {}) => ({
  id: 1, kind: 'routing', name: 'Everything else goes to the least-loaded agent', enabled: true, position: 100,
  conditions: {}, action: { assign: 'least_loaded' }, ...over,
})
const base = (over = {}) => ({
  'GET /automation/rules': [], 'GET /automation/sla': { hours: HOURS, customised: false }, 'GET /users/agents': [{ id: 2, full_name: 'Ravi Agent' }], ...over,
})
const open = (over) => renderApp({ role: 'admin', route: '/automation', handlers: base(over) })

describe('SLA hours', () => {
  it('shows the built-in defaults and says they are demo values', async () => {
    open()
    expect(await screen.findByRole('spinbutton', { name: 'Critical' })).toHaveValue(4)
    expect(screen.getByRole('spinbutton', { name: 'Low' })).toHaveValue(72)
    expect(screen.getByText(/not an industry standard/)).toBeInTheDocument()
  })

  it('Save is disabled until something changes, then sends all four numbers', async () => {
    const app = open({ 'PUT /automation/sla': { hours: { ...HOURS, Low: 96 }, customised: true } })
    const save = await screen.findByRole('button', { name: 'Save hours' })
    expect(save).toBeDisabled()
    const low = screen.getByRole('spinbutton', { name: 'Low' })
    await userEvent.clear(low)
    await userEvent.type(low, '96')
    await userEvent.click(save)
    await waitFor(() => expect(app.called('PUT', '/automation/sla')).toHaveLength(1))
    expect(app.called('PUT', '/automation/sla')[0].body).toEqual({ hours: { ...HOURS, Low: 96 } })
    expect(await screen.findByText(/SLA hours saved/)).toBeInTheDocument()
  })

  it('shows the server explanation when the hours make no sense', async () => {
    open({ 'PUT /automation/sla': reply(422, { detail: [{ msg: 'Value error, A higher priority cannot have a longer SLA than a lower one' }] }) })
    const critical = await screen.findByRole('spinbutton', { name: 'Critical' })
    await userEvent.clear(critical)
    await userEvent.type(critical, '30')
    await userEvent.click(screen.getByRole('button', { name: 'Save hours' }))
    expect(await screen.findByText(/cannot have a longer SLA/)).toBeInTheDocument()
  })
})

describe('rules', () => {
  it('explains what an empty rule list means and offers the starter rules', async () => {
    const app = open({ 'POST /automation/rules/starter': reply(201, []) })
    expect(await screen.findByText('No rules yet')).toBeInTheDocument()
    expect(screen.getByText(/new tickets stay unassigned/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Add starter rules' }))
    await waitFor(() => expect(app.called('POST', '/automation/rules/starter')).toHaveLength(1))
  })

  it('describes each rule in plain words', async () => {
    open({
      'GET /automation/rules': [
        rule({ id: 1, kind: 'priority', name: 'Security is Critical', position: 10, conditions: { keywords: ['ransomware'], categories: ['Security'] }, action: { set_priority: 'Critical' } }),
        rule({ id: 2, name: 'Agent', action: { assign: 'agent', agent_id: 2 }, conditions: { priorities: ['High'] } }),
        rule({ id: 3 }),
      ],
    })
    expect(await screen.findByText(/If category is Security and text has "ransomware", then set the priority to Critical/)).toBeInTheDocument()
    expect(screen.getByText(/If priority is High, then assign to Ravi Agent/)).toBeInTheDocument()
    expect(screen.getByText(/If any ticket, then assign to the least-loaded agent/)).toBeInTheDocument()
  })

  it('toggles and deletes through the API', async () => {
    const app = open({ 'GET /automation/rules': [rule()], 'PATCH /automation/rules/:id': rule({ enabled: false }), 'DELETE /automation/rules/:id': null })
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Enabled' }))
    await waitFor(() => expect(app.called('PATCH', '/automation/rules/1')).toHaveLength(1))
    expect(app.called('PATCH', '/automation/rules/1')[0].body).toEqual({ enabled: false })
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(app.called('DELETE', '/automation/rules/1')).toHaveLength(1))
  })

  it('the Add rule button needs a name, and a specific-agent rule needs an agent', async () => {
    open()
    const add = await screen.findByRole('button', { name: 'Add rule' })
    expect(add).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Name'), 'My rule')
    expect(add).toBeEnabled()
    await userEvent.selectOptions(screen.getByLabelText('Then assign to'), 'agent')
    expect(add).toBeDisabled()
    await userEvent.selectOptions(screen.getByLabelText('Agent'), '2')
    expect(add).toBeEnabled()
  })

  it('builds the exact payload the API expects', async () => {
    const app = open({ 'POST /automation/rules': reply(201, rule()) })
    await userEvent.selectOptions(await screen.findByLabelText('Type'), 'priority')
    await userEvent.type(screen.getByLabelText('Name'), 'Toner is Low')
    await userEvent.click(screen.getByLabelText('Hardware'))
    await userEvent.click(screen.getByLabelText('Low', { selector: 'input[type=checkbox]' }))
    await userEvent.type(screen.getByLabelText(/contains any of these words/), 'toner, paper ,')
    await userEvent.selectOptions(screen.getByLabelText('Then set the priority to'), 'Low')
    await userEvent.click(screen.getByRole('button', { name: 'Add rule' }))
    await waitFor(() => expect(app.called('POST', '/automation/rules')).toHaveLength(1))
    expect(app.called('POST', '/automation/rules')[0].body).toEqual({
      kind: 'priority', name: 'Toner is Low', position: 100,
      conditions: { categories: ['Hardware'], priorities: ['Low'], keywords: ['toner', 'paper'] },
      action: { set_priority: 'Low' },
    })
    expect(await screen.findByText('Rule added.')).toBeInTheDocument()
  })

  it('shows the server error when a rule is rejected', async () => {
    open({ 'POST /automation/rules': reply(422, { detail: 'Agent is not an active agent' }) })
    await userEvent.type(await screen.findByLabelText('Name'), 'Bad rule')
    await userEvent.click(screen.getByRole('button', { name: 'Add rule' }))
    expect(await screen.findByText('Agent is not an active agent')).toBeInTheDocument()
  })
})
