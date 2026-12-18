import { describe, expect, test } from 'bun:test'
import {
  decisionRevert,
  branchFor,
  checkStart,
  decide,
  normalizePath,
  parseTouches,
  slugify,
  touchesOverlap,
  type Editor,
  type Ticket,
} from '../src/rules.ts'

export function ticket(overrides: Partial<Ticket> = {}): Ticket {
  return {
    id: 'page-1',
    number: 1,
    name: 'T01 Hero section',
    origin: 'Agent',
    status: 'Approved',
    plan: 'v2.0.0-landing',
    touches: ['frontend/src/landing'],
    dependsOn: [],
    prLink: null,
    ...overrides,
  }
}

const plans = { 'v2.0.0-landing': 'release/v2.0.0' }

describe('paths and names', () => {
  test('normalizePath', () => {
    expect(normalizePath('  ./Frontend\\src//App/  ')).toBe('frontend/src/app')
  })

  test('touchesOverlap: equal paths and folder prefixes overlap, siblings do not', () => {
    expect(touchesOverlap(['frontend/src'], ['frontend/src/App.tsx'])).toBe('frontend/src')
    expect(touchesOverlap(['./api/routes/'], ['api/routes'])).toBe('api/routes')
    expect(touchesOverlap(['frontend/src'], ['frontend/srcx'])).toBeNull()
    expect(touchesOverlap(['api'], ['frontend'])).toBeNull()
    expect(touchesOverlap([''], ['api'])).toBeNull()
  })

  test('parseTouches reads one path per line and drops list markers and backticks', () => {
    expect(parseTouches('- `api/routes`\n\n* frontend/src\n• db/migrations\r\n')).toEqual(['api/routes', 'frontend/src', 'db/migrations'])
  })

  test('slugify drops the T<nn> prefix and never returns an empty slug', () => {
    expect(slugify('T03 Hero section!')).toBe('hero-section')
    expect(slugify('T04 ✨')).toBe('ticket')
    expect(slugify('a'.repeat(60)).length).toBe(40)
    expect(slugify('T05 ' + 'ab-'.repeat(20))).not.toMatch(/-$/)
  })

  test('branchFor', () => {
    expect(branchFor(ticket({ number: 12, name: 'T02 Sign-up form' }))).toBe('agent/pmj-12-sign-up-form')
  })
})

describe('checkStart', () => {
  test('starts on the first free slot with the plan release branch', () => {
    const t = ticket()
    expect(checkStart(t, new Map([[t.id, t]]), [], ['amelia-1', 'amelia-2'], plans)).toEqual({
      ok: true,
      agent: 'amelia-1',
      base: 'release/v2.0.0',
    })
  })

  test('needs a Ticket ID, a Plan with a release branch and Touches', () => {
    const check = (t: Ticket) => checkStart(t, new Map(), [], ['amelia-1'], plans)
    expect(check(ticket({ number: null }))).toEqual({ ok: false, blocker: 'the ticket has no Ticket ID' })
    expect(check(ticket({ plan: null }))).toEqual({ ok: false, blocker: 'the ticket has no Plan' })
    expect(check(ticket({ plan: 'v9' })).ok).toBe(false)
    expect(check(ticket({ touches: [] }))).toEqual({ ok: false, blocker: 'the ticket has no Touches' })
    expect(check(ticket({ dependsOnMore: true })).ok).toBe(false)
  })

  test('waits for every dependency to be Done', () => {
    const dep = ticket({ id: 'page-0', number: 7, status: 'In Review (PR)', touches: ['api'] })
    const t = ticket({ dependsOn: ['page-0'] })
    const tickets = new Map([
      [dep.id, dep],
      [t.id, t],
    ])
    expect(checkStart(t, tickets, [], ['amelia-1'], plans)).toEqual({
      ok: false,
      blocker: 'it depends on PMJ-7, which is In Review (PR), not Done',
    })
    dep.status = 'Done'
    expect(checkStart(t, tickets, [], ['amelia-1'], plans).ok).toBe(true)
    expect(checkStart(ticket({ dependsOn: ['missing'] }), tickets, [], ['amelia-1'], plans).ok).toBe(false)
  })

  test('waits while a running ticket touches the same paths', () => {
    const other = ticket({ id: 'page-2', number: 2, status: 'In Progress', touches: ['frontend/src'] })
    const t = ticket({ touches: ['frontend/src/landing/Hero.tsx'] })
    expect(checkStart(t, new Map(), [other], ['amelia-1'], plans)).toEqual({
      ok: false,
      blocker: 'its Touches overlap PMJ-2 (frontend/src), which is running',
    })
    expect(checkStart(t, new Map(), [t], ['amelia-1'], plans).ok).toBe(true)
  })

  test('waits for a free slot, with the given reason', () => {
    expect(checkStart(ticket(), new Map(), [], [], plans)).toEqual({ ok: false, blocker: 'every developer slot is busy' })
    expect(checkStart(ticket(), new Map(), [], [], plans, 'no free developer slot is running')).toEqual({
      ok: false,
      blocker: 'no free developer slot is running',
    })
  })
})

describe('decide', () => {
  const change = (from: string | null, to: string | null, editor: Editor, overrides: Partial<Ticket> = {}) => ({
    ticket: ticket({ status: to, ...overrides }),
    from,
    to,
    editor,
  })

  test('Human tickets never get actions', () => {
    expect(decide(change('Ready For Review', 'Approved', 'human', { origin: 'Human' }), false)).toEqual([])
    expect(decide(change('In Progress', 'Approved', 'integration', { origin: null }), false)).toEqual([])
  })

  test('the human approving queues the ticket', () => {
    expect(decide(change('Ready For Review', 'Approved', 'human'), false)).toEqual([{ kind: 'queue' }])
  })

  test('an approval by the integration or another user is reverted and alerted', () => {
    for (const editor of ['integration', 'other'] as const) {
      const actions = decide(change('Ready For Review', 'Approved', editor), false)
      expect(actions[0]).toEqual({ kind: 'revert', to: 'Ready For Review' })
      expect(actions[1]?.kind).toBe('alert')
    }
    expect(decide(change('In Review (PR)', 'Not Approved After PR', 'integration'), true)[0]).toEqual({
      kind: 'revert',
      to: 'In Review (PR)',
    })
    expect(decide(change('Ready For Review', 'Changes Requested', 'integration'), false)[0]?.kind).toBe('revert')
  })

  test('a new page created with a human-only status by an agent is alerted, not reverted or started', () => {
    const actions = decide(change(null, 'Approved', 'integration'), false)
    expect(actions).toHaveLength(1)
    expect(actions[0]?.kind).toBe('alert')
  })

  test('leaving Approved unqueues', () => {
    expect(decide(change('Approved', 'Ready For Review', 'human'), false)).toEqual([{ kind: 'unqueue' }])
    expect(decide(change('Approved', 'In Progress', 'integration'), true)).toEqual([{ kind: 'unqueue' }])
  })

  test('Changes Requested goes to the product owner', () => {
    expect(decide(change('Ready For Review', 'Changes Requested', 'human'), false)).toEqual([
      { kind: 'send', to: 'po', type: 'changes_requested' },
    ])
  })

  test('Not Approved After PR goes to the owner, or alerts without one', () => {
    expect(decide(change('In Review (PR)', 'Not Approved After PR', 'human'), true)).toEqual([
      { kind: 'send', to: 'owner', type: 'pr_not_approved' },
    ])
    expect(decide(change('In Review (PR)', 'Not Approved After PR', 'human'), false)[0]?.kind).toBe('alert')
  })

  test('Done releases the slot; Dropped tells the owner, then releases', () => {
    expect(decide(change('In Review (PR)', 'Done', 'integration'), true)).toEqual([{ kind: 'release' }])
    expect(decide(change('In Progress', 'Dropped', 'integration'), true)).toEqual([
      { kind: 'send', to: 'owner', type: 'ticket_dropped' },
      { kind: 'release' },
    ])
    expect(decide(change('In Review (PR)', 'Done', 'integration'), false)).toEqual([])
  })

  test('no change, no action', () => {
    expect(decide(change('Approved', 'Approved', 'human'), false)).toEqual([])
  })
})

describe('decisionRevert', () => {
  test('only the human sets Decided, Rejected or Superseded', () => {
    expect(decisionRevert({ from: 'Proposed', to: 'Decided', editor: 'human' })).toBeNull()
    expect(decisionRevert({ from: 'Proposed', to: 'Decided', editor: 'integration' })).toBe('Proposed')
    expect(decisionRevert({ from: 'Decided', to: 'Superseded', editor: 'other' })).toBe('Decided')
    expect(decisionRevert({ from: 'Open', to: 'Rejected', editor: 'integration' })).toBe('Open')
    expect(decisionRevert({ from: null, to: 'Decided', editor: 'integration' })).toBe('Proposed')
  })

  test('anyone adds or moves Open and Proposed rows', () => {
    expect(decisionRevert({ from: null, to: 'Proposed', editor: 'integration' })).toBeNull()
    expect(decisionRevert({ from: 'Open', to: 'Proposed', editor: 'other' })).toBeNull()
    expect(decisionRevert({ from: 'Decided', to: 'Decided', editor: 'integration' })).toBeNull()
    expect(decisionRevert({ from: 'Decided', to: null, editor: 'integration' })).toBeNull()
  })
})
