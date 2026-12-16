import { beforeEach, describe, expect, test } from 'bun:test'
import { Dispatcher, feedbackText, httpTransport, type Delivery } from '../src/dispatcher.ts'
import type { Feedback, PullRequest } from '../src/github.ts'
import type { TicketPage } from '../src/notion.ts'
import type { Editor, Ticket } from '../src/rules.ts'
import { emptyState, type AgentEvent, type State } from '../src/state.ts'

function ticket(id: string, number: number, overrides: Partial<Ticket> = {}): Ticket {
  return {
    id,
    number,
    name: `T0${number} Ticket ${number}`,
    origin: 'Agent',
    status: 'Ready For Review',
    plan: 'v2.0.0-landing',
    touches: [`area/${number}`],
    dependsOn: [],
    prLink: null,
    ...overrides,
  }
}

/** A fake board, GitHub, git and agent channels, with everything the dispatcher did recorded. */
class World {
  pages = new Map<string, { ticket: Ticket; editor: string }>()
  editors: Record<string, Editor> = { human: 'human', bot: 'integration', stranger: 'other' }
  comments: { page: string; text: string }[] = []
  statusWrites: { page: string; status: string }[] = []
  pulls = new Map<string, PullRequest>()
  feedback = new Map<number, Feedback[]>()
  worktrees = new Map<string, string>() // path -> branch
  dirty = new Set<string>()
  delivered: { agent: string; event: AgentEvent }[] = []
  down = new Set<string>()
  logs: string[] = []
  notionDown = false
  state: State = emptyState()
  saves = 0

  set(t: Ticket, editor = 'human'): void {
    this.pages.set(t.id, { ticket: { ...t }, editor })
  }
  status(id: string, status: string, editor = 'human'): void {
    const page = this.pages.get(id)!
    this.set({ ...page.ticket, status }, editor)
  }
  events(agent?: string): AgentEvent[] {
    return this.delivered.filter((d) => !agent || d.agent === agent).map((d) => d.event)
  }

  dispatcher(): Dispatcher {
    return new Dispatcher({
      dataSource: 'ds',
      developers: ['amelia-1', 'amelia-2'],
      productOwner: 'sofia',
      lead: 'lead',
      plans: { 'v2.0.0-landing': 'release/v2.0.0' },
      slotsDir: '/slots',
      humanGithubLogins: [],
      notion: {
        tickets: async (): Promise<TicketPage[]> => {
          if (this.notionDown) throw new Error('Notion is down')
          return [...this.pages.values()].map((p) => ({ ticket: { ...p.ticket }, lastEditedBy: p.editor }))
        },
        editorOf: async (id) => {
          if (id === null || !(id in this.editors)) throw new Error('unknown user')
          return this.editors[id]!
        },
        setStatus: async (page, status) => {
          this.statusWrites.push({ page, status })
          this.status(page, status, 'bot')
        },
        comment: async (page, text) => {
          this.comments.push({ page, text })
        },
      },
      github: {
        login: async () => 'pmj-bot',
        pullForBranch: async (branch) => this.pulls.get(branch) ?? null,
        feedback: async (pr) => this.feedback.get(pr) ?? [],
      },
      git: {
        prepareWorktree: async (branch, _base, path) => {
          this.worktrees.set(path, branch)
        },
        removeWorktree: async (path) => {
          if (this.dirty.has(path)) throw new Error('contains modified or untracked files')
          this.worktrees.delete(path)
        },
      },
      transport: {
        deliver: async (agent, event): Promise<Delivery> => {
          if (this.down.has(agent)) return 'failed'
          this.delivered.push({ agent, event })
          return 'delivered'
        },
        isUp: async (agent) => !this.down.has(agent),
      },
      state: this.state,
      save: () => {
        this.saves++
      },
      log: (line) => this.logs.push(line),
      now: () => new Date('2026-12-16T12:00:00Z'),
    })
  }
}

let world: World
let dispatcher: Dispatcher

async function seeded(...tickets: Ticket[]): Promise<void> {
  for (const t of tickets) world.set(t)
  await dispatcher.tick()
}

beforeEach(() => {
  world = new World()
  dispatcher = world.dispatcher()
})

describe('seeding', () => {
  test('the first poll records the board and takes no action', async () => {
    await seeded(ticket('p1', 1, { status: 'Approved' }))
    expect(world.state.seeded).toBe(true)
    expect(world.state.statuses).toEqual({ p1: 'Approved' })
    expect(world.delivered).toEqual([])
    expect(world.worktrees.size).toBe(0)
    expect(world.logs.join('\n')).toContain('already Approved')
    expect(world.saves).toBe(1)
  })
})

describe('approvals', () => {
  test("the human's approval starts the ticket on a free slot with its worktree and branch", async () => {
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved')
    await dispatcher.tick()

    expect(world.worktrees.get('/slots/amelia-1/pmj-1')).toBe('agent/pmj-1-ticket-1')
    expect(world.events('amelia-1')).toEqual([
      {
        type: 'ticket_approved',
        ticket: 'PMJ-1',
        text: expect.stringContaining('PMJ-1 "T01 Ticket 1" is Approved and yours'),
        meta: { page: 'p1', branch: 'agent/pmj-1-ticket-1', base: 'release/v2.0.0', worktree: '/slots/amelia-1/pmj-1' },
      },
    ])
    expect(world.state.assignments.p1).toMatchObject({ agent: 'amelia-1', ticket: 'PMJ-1', pr: null })
    expect(world.state.queue).toEqual([])

    await dispatcher.tick()
    expect(world.events()).toHaveLength(1)
  })

  test('an approval by an agent is set back and the lead is alerted', async () => {
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved', 'bot')
    await dispatcher.tick()
    expect(world.statusWrites).toEqual([{ page: 'p1', status: 'Ready For Review' }])
    expect(world.events('lead')[0]).toMatchObject({ type: 'alert', text: expect.stringContaining('set to Approved by an agent') })
    expect(world.worktrees.size).toBe(0)

    // The dispatcher's own revert is not treated as a new change.
    await dispatcher.tick()
    expect(world.events('lead')).toHaveLength(1)
  })

  test('an approval by another Notion user is set back too', async () => {
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved', 'stranger')
    await dispatcher.tick()
    expect(world.statusWrites).toHaveLength(1)
    expect(world.worktrees.size).toBe(0)
  })

  test('Human tickets are ignored', async () => {
    await seeded(ticket('p1', 1, { origin: 'Human', status: 'To Do' }))
    world.status('p1', 'Approved', 'bot')
    await dispatcher.tick()
    expect(world.statusWrites).toEqual([])
    expect(world.delivered).toEqual([])
  })

  test('when the editor cannot be resolved, the change is retried next poll', async () => {
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved', 'ghost')
    await dispatcher.tick()
    expect(world.delivered).toEqual([])
    expect(world.state.statuses.p1).toBe('Ready For Review')
    world.editors.ghost = 'human'
    await dispatcher.tick()
    expect(world.events('amelia-1')[0]?.type).toBe('ticket_approved')
  })

  test('a ticket waits for its dependency, with one comment, and starts once it is Done', async () => {
    await seeded(ticket('p0', 1, { status: 'In Review (PR)', touches: ['api'] }), ticket('p1', 2, { dependsOn: ['p0'] }))
    world.status('p1', 'Approved')
    await dispatcher.tick()
    await dispatcher.tick()
    expect(world.comments).toEqual([
      { page: 'p1', text: 'Waiting to start: it depends on PMJ-1, which is In Review (PR), not Done. The dispatcher starts this ticket as soon as that changes.' },
    ])
    expect(world.state.queue).toHaveLength(1)

    world.status('p0', 'Done', 'bot')
    await dispatcher.tick()
    expect(world.events('amelia-1')[0]).toMatchObject({ type: 'ticket_approved', ticket: 'PMJ-2' })
  })

  test('overlapping Touches: the second waits, gets a comment, and starts after the first is Done', async () => {
    await seeded(ticket('p1', 1, { touches: ['frontend/src'] }), ticket('p2', 2, { touches: ['frontend/src/App.tsx'] }))
    world.status('p1', 'Approved')
    await dispatcher.tick()
    world.status('p1', 'In Progress', 'bot')
    world.status('p2', 'Approved')
    await dispatcher.tick()

    expect(world.events('amelia-1').map((e) => e.ticket)).toEqual(['PMJ-1'])
    expect(world.events('amelia-2')).toEqual([])
    expect(world.comments[0]?.text).toContain('its Touches overlap PMJ-1 (frontend/src), which is running')

    world.status('p1', 'Done', 'bot')
    await dispatcher.tick()
    expect(world.worktrees.has('/slots/amelia-1/pmj-1')).toBe(false)
    expect(world.state.assignments.p1).toBeUndefined()
    expect(world.events('amelia-1').map((e) => e.ticket)).toEqual(['PMJ-1', 'PMJ-2'])
  })

  test('a human ticket In Progress also blocks overlapping Touches', async () => {
    await seeded(ticket('h1', 9, { origin: 'Human', status: 'In Progress', touches: ['api'] }), ticket('p1', 1, { touches: ['api/routes'] }))
    world.status('p1', 'Approved')
    await dispatcher.tick()
    expect(world.comments[0]?.text).toContain('overlap PMJ-9')
  })

  test('the third ticket waits while both slots are busy, then takes the freed slot', async () => {
    await seeded(ticket('p1', 1), ticket('p2', 2), ticket('p3', 3))
    for (const id of ['p1', 'p2', 'p3']) world.status(id, 'Approved')
    await dispatcher.tick()
    expect(world.state.assignments.p1?.agent).toBe('amelia-1')
    expect(world.state.assignments.p2?.agent).toBe('amelia-2')
    expect(world.comments).toEqual([{ page: 'p3', text: expect.stringContaining('every developer slot is busy') }])

    world.status('p2', 'Done', 'bot')
    await dispatcher.tick()
    expect(world.state.assignments.p3?.agent).toBe('amelia-2')
  })

  test('a slot whose session is down is not chosen', async () => {
    world.down.add('amelia-1')
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved')
    await dispatcher.tick()
    expect(world.state.assignments.p1?.agent).toBe('amelia-2')

    world.down.add('amelia-2')
    world.set(ticket('p2', 2))
    await dispatcher.tick()
    world.status('p2', 'Approved')
    await dispatcher.tick()
    expect(world.comments.at(-1)?.text).toContain('no free developer slot is running')
  })

  test('leaving Approved before starting takes the ticket off the queue', async () => {
    world.down.add('amelia-1')
    world.down.add('amelia-2')
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved')
    await dispatcher.tick()
    expect(world.state.queue).toHaveLength(1)
    world.status('p1', 'Ready For Review')
    await dispatcher.tick()
    expect(world.state.queue).toEqual([])
  })
})

describe('other status changes', () => {
  async function started(): Promise<void> {
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved')
    await dispatcher.tick()
    world.status('p1', 'In Progress', 'bot')
    await dispatcher.tick()
  }

  test('Changes Requested goes to the product owner', async () => {
    await seeded(ticket('p1', 1))
    world.status('p1', 'Changes Requested')
    await dispatcher.tick()
    expect(world.events('sofia')).toEqual([
      { type: 'changes_requested', ticket: 'PMJ-1', text: expect.stringContaining('Changes Requested'), meta: { page: 'p1' } },
    ])
  })

  test('Not Approved After PR goes to the owner with the PR and worktree', async () => {
    await started()
    world.pulls.set('agent/pmj-1-ticket-1', { number: 12, state: 'open', merged: false, url: 'u', base: 'release/v2.0.0' })
    world.status('p1', 'In Review (PR)', 'bot')
    await dispatcher.tick()
    world.status('p1', 'Not Approved After PR')
    await dispatcher.tick()
    expect(world.events('amelia-1').at(-1)).toEqual({
      type: 'pr_not_approved',
      ticket: 'PMJ-1',
      pr: '12',
      text: expect.stringContaining('Not Approved After PR on PR #12'),
      meta: { page: 'p1', branch: 'agent/pmj-1-ticket-1', base: 'release/v2.0.0', worktree: '/slots/amelia-1/pmj-1' },
    })
  })

  test('Dropped tells the owner and frees the slot; a dirty worktree is kept and alerted', async () => {
    await started()
    world.dirty.add('/slots/amelia-1/pmj-1')
    world.status('p1', 'Dropped', 'bot')
    await dispatcher.tick()
    expect(world.events('amelia-1').at(-1)).toMatchObject({ type: 'ticket_dropped', ticket: 'PMJ-1' })
    expect(world.state.assignments).toEqual({})
    expect(world.worktrees.has('/slots/amelia-1/pmj-1')).toBe(true)
    expect(world.events('lead')[0]?.text).toContain('could not be removed')
  })

  test('a ticket removed from Notion while assigned is alerted', async () => {
    await started()
    world.pages.delete('p1')
    await dispatcher.tick()
    expect(world.state.assignments).toEqual({})
    expect(world.events('lead')[0]?.text).toContain('no longer in the Tickets database')
  })
})

describe('GitHub', () => {
  const pr = (overrides: Partial<PullRequest> = {}): PullRequest => ({
    number: 12,
    state: 'open',
    merged: false,
    url: 'https://github.com/o/r/pull/12',
    base: 'release/v2.0.0',
    ...overrides,
  })
  const item = (key: string, author = 'human', body = 'please rename'): Feedback => ({
    key,
    author,
    authorType: 'User',
    association: author === 'pmj-bot' ? 'COLLABORATOR' : 'OWNER',
    body,
    url: `u-${key}`,
    state: null,
  })

  async function started(): Promise<void> {
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved')
    await dispatcher.tick()
  }

  test("the human's new comments go to the owner once; the machine account's do not", async () => {
    await started()
    world.pulls.set('agent/pmj-1-ticket-1', pr())
    world.feedback.set(12, [item('c1'), item('c2', 'pmj-bot')])
    await dispatcher.tick()
    expect(world.events('amelia-1').at(-1)).toEqual({
      type: 'pr_comment',
      ticket: 'PMJ-1',
      pr: '12',
      text: expect.stringContaining('please rename'),
      meta: { author: 'human' },
    })
    expect(world.state.assignments.p1?.pr).toBe(12)

    await dispatcher.tick()
    expect(world.events('amelia-1').filter((e) => e.type === 'pr_comment')).toHaveLength(1)

    world.feedback.set(12, [item('c1'), item('c2', 'pmj-bot'), item('rc3', 'human', 'and here')])
    await dispatcher.tick()
    const last = world.events('amelia-1').at(-1)!
    expect(last.text).toContain('and here')
    expect(last.text).not.toContain('please rename')
  })

  test('a merge is sent once; Done afterwards frees the slot', async () => {
    await started()
    world.pulls.set('agent/pmj-1-ticket-1', pr({ state: 'closed', merged: true }))
    await dispatcher.tick()
    await dispatcher.tick()
    const merged = world.events('amelia-1').filter((e) => e.type === 'pr_merged')
    expect(merged).toEqual([{ type: 'pr_merged', ticket: 'PMJ-1', pr: '12', text: expect.stringContaining('merged into release/v2.0.0'), meta: { page: 'p1' } }])

    world.status('p1', 'Done', 'bot')
    await dispatcher.tick()
    expect(world.state.assignments).toEqual({})
    expect(world.state.seenFeedback).toEqual({})
  })

  test('a PR closed without merging, or into the wrong base, is alerted once', async () => {
    await started()
    world.pulls.set('agent/pmj-1-ticket-1', pr({ base: 'master' }))
    await dispatcher.tick()
    world.pulls.set('agent/pmj-1-ticket-1', pr({ base: 'master', state: 'closed' }))
    await dispatcher.tick()
    await dispatcher.tick()
    const alerts = world.events('lead').map((e) => e.text)
    expect(alerts).toHaveLength(2)
    expect(alerts[0]).toContain('targets master, not release/v2.0.0')
    expect(alerts[1]).toContain('closed without merging')
  })
})

describe('delivery', () => {
  test("an unreachable agent's events wait, in order, and go out when it is back", async () => {
    world.down.add('sofia')
    await seeded(ticket('p1', 1), ticket('p2', 2))
    world.status('p1', 'Changes Requested')
    await dispatcher.tick()
    world.status('p2', 'Changes Requested')
    await dispatcher.tick()
    expect(world.state.outbox.map((e) => e.event.ticket)).toEqual(['PMJ-1', 'PMJ-2'])
    expect(world.state.outbox[0]?.attempts).toBe(2)

    world.down.delete('sofia')
    await dispatcher.tick()
    expect(world.events('sofia').map((e) => e.ticket)).toEqual(['PMJ-1', 'PMJ-2'])
    expect(world.state.outbox).toEqual([])
  })

  test('agent messages are delivered at once, or queued behind earlier events', async () => {
    await seeded(ticket('p1', 1))
    expect(await dispatcher.agentMessage('sofia', 'amelia-1', 'hello')).toBe('delivered')
    expect(world.events('amelia-1')).toEqual([{ type: 'agent_message', text: 'hello', meta: { from: 'sofia' } }])

    world.down.add('amelia-2')
    expect(await dispatcher.agentMessage('sofia', 'amelia-2', 'later')).toBe('queued')
    world.down.delete('amelia-2')
    await dispatcher.tick()
    expect(world.events('amelia-2')).toHaveLength(1)
  })

  test('a Notion outage skips the board, but GitHub and delivery still run', async () => {
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved')
    world.notionDown = true
    world.down.add('sofia')
    await dispatcher.agentMessage('lead', 'sofia', 'queued')
    world.down.delete('sofia')
    await dispatcher.tick()
    expect(world.logs.some((l) => l.includes('Notion poll failed'))).toBe(true)
    expect(world.events('sofia')).toHaveLength(1)
    expect(world.state.assignments).toEqual({})

    world.notionDown = false
    await dispatcher.tick()
    expect(world.state.assignments.p1?.agent).toBe('amelia-1')
  })
})

describe('feedbackText', () => {
  test('cuts long comments and stops before the event size limit', () => {
    const items = Array.from({ length: 20 }, (_, i): Feedback => ({
      key: `c${i}`,
      author: 'human',
      authorType: 'User',
      association: 'OWNER',
      body: 'x'.repeat(5000),
      url: 'u',
      state: null,
    }))
    const text = feedbackText('PMJ-1', 3, items)
    expect(text.length).toBeLessThanOrEqual(15_100)
    expect(text).toContain('[cut]')
    expect(text).toContain('[more feedback on the PR]')
  })
})

describe('httpTransport', () => {
  test('posts events with the secret to the agent port and maps refusals', async () => {
    const seen: { url: string; headers: Headers; body: string }[] = []
    let status = 200
    const fetchImpl = (async (url: string, init?: RequestInit) => {
      seen.push({ url, headers: new Headers(init?.headers), body: String(init?.body ?? '') })
      return new Response('', { status })
    }) as typeof fetch
    const transport = httpTransport(new Map([['sofia', 8806]]), 's'.repeat(40), fetchImpl)
    const event = { type: 'changes_requested', ticket: 'PMJ-1', text: 't' }
    expect(await transport.deliver('sofia', event)).toBe('delivered')
    expect(seen[0]!.url).toBe('http://127.0.0.1:8806/event')
    expect(seen[0]!.headers.get('x-pmj-secret')).toBe('s'.repeat(40))
    expect(JSON.parse(seen[0]!.body)).toEqual(event)
    status = 400
    expect(await transport.deliver('sofia', event)).toBe('rejected')
    status = 403
    expect(await transport.deliver('sofia', event)).toBe('failed')
    expect(await transport.deliver('nobody', event)).toBe('rejected')
    expect(await transport.isUp('sofia')).toBe(false)
    status = 200
    expect(await transport.isUp('sofia')).toBe(true)
  })
})
