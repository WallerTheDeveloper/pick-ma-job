import { beforeEach, describe, expect, test } from 'bun:test'
import type { Activity } from '../src/control.ts'
import { Dispatcher, feedbackText, httpTransport, type Delivery } from '../src/dispatcher.ts'
import type { Feedback, PullRequest } from '../src/github.ts'
import type { DecisionPage, TicketPage } from '../src/notion.ts'
import type { Editor, Ticket } from '../src/rules.ts'
import { emptyState, type AgentEvent, type State } from '../src/state.ts'
import type { Pending, TellOptions } from '../src/telegram.ts'

const T0 = Date.parse('2026-12-16T12:00:00Z')
const MINUTE = 60_000
const AGENTS = {
  lead: 'Lead',
  mary: 'Mary',
  john: 'John',
  winston: 'Winston',
  sofia: 'Sofia',
  'amelia-1': 'Amelia',
  'amelia-2': 'Amelia',
}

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
  /** GitHub calls, in order. */
  githubCalls: string[] = []
  githubDown = false
  boardReads = 0
  feedback = new Map<number, Feedback[]>()
  worktrees = new Map<string, string>() // path -> branch
  dirty = new Set<string>()
  /** Worktrees with an untracked _bmad-output folder. */
  outputs = new Set<string>()
  outputFails = new Set<string>()
  /** Deliveries and _bmad-output deletions, in order. */
  trail: string[] = []
  delivered: { agent: string; event: AgentEvent }[] = []
  down = new Set<string>()
  logs: string[] = []
  notionDown = false
  state: State = emptyState()
  saves = 0
  drafts: { title: string; body: string; estimatedMinutes: number | null }[] = []
  decisionRows = new Map<string, DecisionPage>()
  decisionWrites: { page: string; status: string }[] = []
  proposed: { title: string; status: string; source: string; body: string }[] = []
  // Sessions, for a dispatcher that runs them (managed).
  time = T0
  running = new Set<string>()
  activity = new Map<string, Activity>()
  control: string[] = []
  startFails = new Set<string>()
  clearTakes = true
  telegram = new Map<string, Pending>()
  polled: string[] = []
  confirmed: string[] = []
  told: { agent: string; text: string }[] = []
  /** The options of each message in `told`. */
  toldWith: (TellOptions | undefined)[] = []
  tellFails = false

  decide(id: string, status: string | null, editor = 'human', number = 1): void {
    const row = this.decisionRows.get(id)
    this.decisionRows.set(id, { id, number: row?.number ?? number, name: row?.name ?? 'A decision', status, lastEditedBy: editor })
  }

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
  /** The agent's session ran a turn that ended now. */
  turn(agent: string): void {
    this.activity.set(agent, { state: 'idle', at: this.time })
  }
  later(ms: number): void {
    this.time += ms
  }

  dispatcher(managed = false, idleStopMs?: number): Dispatcher {
    const reachable = (agent: string): boolean => !this.down.has(agent) && (!managed || this.running.has(agent))
    const sessions = managed
      ? {
          control: {
            running: async () => new Set(this.running),
            start: async (agent: string) => {
              this.control.push(`start ${agent}`)
              if (this.startFails.has(agent)) return `${agent}: skipped, no bot token (run: launch.sh set-token ${agent})`
              this.running.add(agent)
              this.activity.set(agent, { state: 'started', at: this.time })
              return `${agent}: started`
            },
            stop: async (agent: string) => {
              this.control.push(`stop ${agent}`)
              this.running.delete(agent)
            },
            clear: async (agent: string) => {
              this.control.push(`clear ${agent}`)
              if (this.clearTakes) this.activity.set(agent, { state: 'cleared', at: this.time })
            },
            activity: (agent: string) => this.activity.get(agent) ?? null,
          },
          telegram: {
            pending: async (agent: string) => {
              this.polled.push(agent)
              return this.telegram.get(agent) ?? null
            },
            confirm: async (agent: string, lastId: number) => {
              this.confirmed.push(`${agent} ${lastId}`)
              this.telegram.delete(agent)
            },
            tell: async (agent: string, text: string, options?: TellOptions) => {
              if (this.tellFails) throw new Error('Telegram is down')
              this.told.push({ agent, text })
              this.toldWith.push(options)
            },
          },
          agents: AGENTS,
          ...(idleStopMs === undefined ? {} : { idleStopMs }),
        }
      : {}
    return new Dispatcher({
      dataSource: 'ds',
      decisionsSource: 'dec',
      developers: ['amelia-1', 'amelia-2'],
      productOwner: 'sofia',
      lead: 'lead',
      plans: { 'v2.0.0-landing': 'release/v2.0.0' },
      slotsDir: '/slots',
      agentsDir: '/agents',
      humanGithubLogins: [],
      notion: {
        tickets: async (): Promise<TicketPage[]> => {
          this.boardReads++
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
        createDraft: async (_dataSource, title, body, estimatedMinutes) => {
          this.drafts.push({ title, body, estimatedMinutes })
          return `https://www.notion.so/draft-${this.drafts.length}`
        },
        decisions: async (source) => {
          if (source !== 'dec') throw new Error(`wrong Decisions source ${source}`)
          return [...this.decisionRows.values()].map((row) => ({ ...row }))
        },
        setDecisionStatus: async (page, status) => {
          this.decisionWrites.push({ page, status })
          this.decide(page, status, 'bot')
        },
        createDecision: async (_source, title, status, source, body) => {
          this.proposed.push({ title, status, source, body })
          return `D-${146 + this.proposed.length} https://www.notion.so/d`
        },
      },
      github: {
        login: () => 'pmj-agents[bot]',
        pullForBranch: async (branch) => {
          this.githubCalls.push(`pull ${branch}`)
          if (this.githubDown) throw new Error('GitHub is down')
          return this.pulls.get(branch) ?? null
        },
        feedback: async (pr) => {
          this.githubCalls.push(`feedback ${pr}`)
          return this.feedback.get(pr) ?? []
        },
      },
      git: {
        prepareWorktree: async (branch, _base, path) => {
          this.worktrees.set(path, branch)
        },
        removeWorktree: async (path) => {
          if (this.dirty.has(path) || this.outputs.has(path)) throw new Error('contains modified or untracked files')
          this.worktrees.delete(path)
        },
        cleanOutput: async (worktree) => {
          if (this.outputFails.has(worktree)) throw new Error('Permission denied')
          if (!this.outputs.delete(worktree)) return false
          this.trail.push(`clean ${worktree}`)
          return true
        },
      },
      transport: {
        deliver: async (agent, event): Promise<Delivery> => {
          if (!reachable(agent)) return 'failed'
          this.delivered.push({ agent, event })
          this.trail.push(`${agent} ${event.type}${event.ticket ? ` ${event.ticket}` : ''}`)
          return 'delivered'
        },
        isUp: async (agent) => reachable(agent),
      },
      state: this.state,
      save: () => {
        this.saves++
      },
      log: (line) => this.logs.push(line),
      now: () => new Date(this.time),
      ...sessions,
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

  test("Done: _bmad-output goes from the ticket worktree, which is then removed, and from the owner's own worktree", async () => {
    await started()
    world.outputs.add('/slots/amelia-1/pmj-1')
    world.outputs.add('/agents/amelia-1')
    world.outputs.add('/agents/amelia-2')
    world.status('p1', 'Done', 'bot')
    await dispatcher.tick()
    expect(world.worktrees.has('/slots/amelia-1/pmj-1')).toBe(false)
    expect([...world.outputs]).toEqual(['/agents/amelia-2'])
    expect(world.events('lead')).toEqual([])
    expect(world.logs.join('\n')).toContain('amelia-1: deleted _bmad-output in /agents/amelia-1')
  })

  test("Dropped: _bmad-output is deleted too; a failure is alerted and frees the slot anyway", async () => {
    await started()
    world.outputs.add('/agents/amelia-1')
    world.outputFails.add('/agents/amelia-1')
    world.status('p1', 'Dropped')
    await dispatcher.tick()
    expect(world.worktrees.has('/slots/amelia-1/pmj-1')).toBe(false)
    expect(world.state.assignments).toEqual({})
    expect(world.events('lead').map((e) => e.text)).toEqual([
      'amelia-1: _bmad-output in /agents/amelia-1 could not be deleted: Permission denied',
    ])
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
    authorType: author === 'human' ? 'User' : 'Bot',
    association: author === 'human' ? 'OWNER' : 'NONE',
    body,
    url: `u-${key}`,
    state: null,
  })

  async function started(): Promise<void> {
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved')
    await dispatcher.tick()
  }

  test("the human's new comments go to the owner once; the agents' own do not", async () => {
    await started()
    world.pulls.set('agent/pmj-1-ticket-1', pr())
    world.feedback.set(12, [item('c1'), item('c2', 'pmj-agents[bot]')])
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

    world.feedback.set(12, [item('c1'), item('c2', 'pmj-agents[bot]'), item('rc3', 'human', 'and here')])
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

describe('sessions', () => {
  function managed(running: string[], idleStopMs?: number): void {
    for (const agent of running) world.running.add(agent)
    dispatcher = world.dispatcher(true, idleStopMs)
  }
  const types = (agent: string) => world.events(agent).map((e) => `${e.type}${e.ticket ? ` ${e.ticket}` : ''}`)

  test('an event for a stopped agent starts it, and the event goes out once it runs', async () => {
    managed(['lead'])
    await seeded()
    expect(await dispatcher.agentMessage('lead', 'mary', 'research X')).toBe('queued')
    await dispatcher.settled()
    expect(world.control).toEqual(['start mary'])
    await dispatcher.maintain()
    expect(types('mary')).toEqual(['agent_message'])
    expect(world.state.lastDelivered.mary).toBe(new Date(T0).toISOString())
  })

  test('a failed start alerts the lead once and is retried after two minutes', async () => {
    managed(['lead'])
    world.startFails.add('mary')
    await seeded()
    await dispatcher.agentMessage('lead', 'mary', 'x')
    await dispatcher.settled()
    await dispatcher.maintain()
    await dispatcher.settled()
    expect(world.control).toEqual(['start mary'])
    expect(world.events('lead').map((e) => e.text)).toEqual([
      'mary could not be started: mary: skipped, no bot token (run: launch.sh set-token mary). Run launch.sh status on the PC.',
    ])
    world.later(2 * MINUTE + 1)
    await dispatcher.maintain()
    await dispatcher.settled()
    expect(world.control).toEqual(['start mary', 'start mary'])
    expect(world.events('lead')).toHaveLength(1)
  })

  test('a running developer slot is handed a ticket first; a stopped one is started for the next', async () => {
    managed(['amelia-2'])
    await seeded(ticket('p1', 1), ticket('p2', 2))
    world.status('p1', 'Approved')
    await dispatcher.tick()
    expect(world.state.assignments.p1!.agent).toBe('amelia-2')
    world.status('p2', 'Approved')
    await dispatcher.tick()
    expect(world.state.assignments.p2!.agent).toBe('amelia-1')
    await dispatcher.settled()
    expect(world.control).toEqual(['start amelia-1'])
    await dispatcher.maintain()
    expect(types('amelia-1')).toEqual(['ticket_approved PMJ-2'])
  })

  /** A slot that never gets a ticket: its session is down and doesn't start. */
  async function without(agent: string): Promise<void> {
    world.startFails.add(agent)
    world.running.delete(agent)
    await dispatcher.agentMessage('lead', agent, 'hello?')
    await dispatcher.settled()
  }
  /** amelia-1 finishes PMJ-1 and ends the turn that saves unfinished work. */
  async function finished(status = 'Done'): Promise<void> {
    world.status('p1', 'Approved')
    await dispatcher.tick()
    world.later(MINUTE)
    world.turn('amelia-1')
    world.status('p1', status, status === 'Done' ? 'bot' : 'human')
    await dispatcher.tick()
    world.later(MINUTE)
    world.turn('amelia-1')
    world.later(1_500)
  }
  const ASK = 'PMJ-1 is Done. Clear the context, or continue this conversation? If you press neither, it is cleared before Amelia\'s next ticket, or after 60 minutes idle.'

  test('Done: the agents the owner messaged save backlog and get cleared; the owner saves its own and keeps its context', async () => {
    managed(['lead', 'winston', 'sofia', 'amelia-1', 'amelia-2'])
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved')
    await dispatcher.tick()
    await dispatcher.agentMessage('amelia-1', 'winston', 'which cache?')
    await dispatcher.agentMessage('sofia', 'amelia-1', 'PMJ-1 Touches changed')
    expect(world.state.involved).toEqual({ p1: ['winston', 'sofia'] })

    world.status('p1', 'Done', 'bot')
    await dispatcher.tick()
    expect(types('amelia-1')).toEqual(['ticket_approved PMJ-1', 'agent_message', 'ticket_closed PMJ-1'])
    expect(types('winston')).toEqual(['agent_message', 'prepare_clear PMJ-1'])
    expect(types('sofia')).toEqual(['prepare_clear PMJ-1'])
    expect(world.events('winston')[1]!.text).toContain('You worked with Amelia on it')
    expect(world.state.involved).toEqual({})

    // The prepare_clear turns haven't ended: nothing is typed yet.
    await dispatcher.maintain()
    expect(world.control).toEqual([])

    world.later(MINUTE)
    world.turn('amelia-1')
    world.turn('winston')
    world.activity.set('sofia', { state: 'busy', at: world.time })
    await dispatcher.addBacklog('winston', 'Compare cache stores', 'Redis or SQLite: undecided.', 10)
    expect(world.drafts).toEqual([
      { title: 'Compare cache stores', body: 'Redis or SQLite: undecided.\n\nAdded as backlog by Winston (winston).', estimatedMinutes: 10 },
    ])
    await dispatcher.maintain()
    expect(world.control).toEqual([]) // idle for less than a second
    world.later(1_500)
    await dispatcher.maintain()
    await dispatcher.maintain()
    expect(world.control).toEqual(['clear winston'])
    expect(Object.keys(world.state.clears)).toEqual(['sofia'])
    expect(world.told).toEqual([{ agent: 'amelia-1', text: ASK }])
  })

  test('the buttons come once, after the turn that saved unfinished work, and are retried when Telegram is down', async () => {
    managed(['lead', 'amelia-1'])
    await seeded(ticket('p1', 1))
    await finished()
    world.activity.set('amelia-1', { state: 'busy', at: world.time })
    await dispatcher.maintain()
    expect(world.told).toEqual([])

    world.turn('amelia-1')
    world.later(1_500)
    world.tellFails = true
    await dispatcher.maintain()
    expect(world.state.openContexts['amelia-1']).toMatchObject({ asked: false, kept: false })
    world.tellFails = false
    await dispatcher.maintain()
    await dispatcher.maintain()
    expect(world.told).toEqual([{ agent: 'amelia-1', text: ASK }])
    expect(world.toldWith).toEqual([{ buttons: ['Clear context', 'Continue conversation'] }])
    expect(world.control).toEqual([])
  })

  test('after a merge, only the turns take time: no step waits for the next poll', async () => {
    const branch = 'agent/pmj-1-ticket-1'
    const pull = { number: 12, state: 'open', merged: false, url: 'u', base: 'release/v2.0.0' }
    managed(['lead', 'amelia-1'])
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved')
    await dispatcher.tick()
    // Without a PR there is nothing to look for.
    world.githubCalls = []
    await dispatcher.maintain()
    expect(world.githubCalls).toEqual([])
    world.pulls.set(branch, pull)
    world.status('p1', 'In Review (PR)', 'bot')
    await dispatcher.tick()

    world.githubCalls = []
    world.later(10_000)
    await dispatcher.maintain()
    expect(world.githubCalls).toEqual([`pull ${branch}`])
    expect(types('amelia-1')).toEqual(['ticket_approved PMJ-1'])

    world.pulls.set(branch, { ...pull, state: 'closed', merged: true })
    world.later(10_000)
    await dispatcher.maintain()
    await dispatcher.maintain()
    expect(world.githubCalls).toEqual([`pull ${branch}`, `pull ${branch}`])
    expect(types('amelia-1')).toEqual(['ticket_approved PMJ-1', 'pr_merged PMJ-1'])

    // The board is read once per turn, right after it.
    world.activity.set('amelia-1', { state: 'busy', at: world.time })
    world.status('p1', 'Done', 'bot')
    world.boardReads = 0
    world.later(20_000)
    expect(dispatcher.hasTurnWork()).toBe(false)
    world.turn('amelia-1')
    expect(dispatcher.hasTurnWork()).toBe(true)
    world.later(1_000)
    await dispatcher.turnTick()
    expect(world.boardReads).toBe(1)
    expect(types('amelia-1').at(-1)).toBe('ticket_closed PMJ-1')
    expect(dispatcher.hasTurnWork()).toBe(false)

    world.later(20_000)
    world.turn('amelia-1')
    world.later(1_000)
    expect(dispatcher.hasTurnWork()).toBe(true)
    await dispatcher.turnTick()
    expect(world.told).toEqual([{ agent: 'amelia-1', text: ASK }])
    expect(dispatcher.hasTurnWork()).toBe(false)
    expect(world.boardReads).toBe(1)
  })

  test('a turn of an owner that changed nothing costs one read of the board, also while Notion is down', async () => {
    managed(['lead', 'mary', 'amelia-1'])
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved')
    await dispatcher.tick()
    world.later(1_000)
    world.turn('mary') // owns no ticket
    expect(dispatcher.hasTurnWork()).toBe(false)
    world.turn('amelia-1')
    world.later(1_000)
    world.boardReads = 0
    world.notionDown = true
    await dispatcher.turnTick()
    await dispatcher.turnTick()
    expect(world.boardReads).toBe(1)
    expect(dispatcher.hasTurnWork()).toBe(false)
    expect(types('amelia-1')).toEqual(['ticket_approved PMJ-1'])
  })

  test('buttons that Telegram refused are not tried again every second', async () => {
    managed(['lead', 'amelia-1'])
    await seeded(ticket('p1', 1))
    await finished()
    world.tellFails = true
    expect(dispatcher.hasTurnWork()).toBe(true)
    await dispatcher.turnTick()
    expect(dispatcher.hasTurnWork()).toBe(false)
    world.tellFails = false
    await dispatcher.maintain()
    expect(world.told).toEqual([{ agent: 'amelia-1', text: ASK }])
  })

  test('a GitHub outage between polls holds up neither events nor buttons', async () => {
    managed(['lead', 'amelia-1', 'amelia-2'])
    await seeded(ticket('p1', 1), ticket('p2', 2))
    await finished()
    world.status('p2', 'Approved')
    world.pulls.set('agent/pmj-2-ticket-2', { number: 13, state: 'open', merged: false, url: 'u', base: 'release/v2.0.0' })
    await dispatcher.tick()
    await dispatcher.tick()
    world.githubDown = true
    await dispatcher.maintain()
    await dispatcher.maintain()
    expect(world.told).toEqual([{ agent: 'amelia-1', text: ASK }])
    expect(world.logs.filter((line) => line.includes('looking for merged PRs failed'))).toHaveLength(1)
  })

  test('"Clear context" clears, takes the buttons away and deletes _bmad-output', async () => {
    managed(['lead', 'amelia-1'])
    await seeded(ticket('p1', 1))
    await finished()
    await dispatcher.maintain()
    world.outputs.add('/agents/amelia-1')
    expect(await dispatcher.clearRequest('amelia-1')).toBe('accepted')
    expect(world.state.openContexts).toEqual({})
    world.later(1_000)
    world.turn('amelia-1')
    world.later(1_500)
    await dispatcher.turnTick()
    await dispatcher.turnTick()
    expect(world.control).toEqual(['clear amelia-1'])
    expect(world.outputs.size).toBe(0)
    expect(world.told.at(-1)).toEqual({ agent: 'amelia-1', text: 'Context cleared. Amelia starts fresh from your next message.' })
    expect(world.toldWith.at(-1)).toEqual({ buttons: [] })
  })

  test('neither pressed: the next ticket goes to another developer, and with none free it clears this one first', async () => {
    managed(['lead', 'amelia-1'])
    await seeded(ticket('p1', 1), ticket('p2', 2), ticket('p3', 3))
    await finished()
    await dispatcher.maintain()
    world.status('p2', 'Approved')
    await dispatcher.tick()
    expect(world.state.assignments.p2!.agent).toBe('amelia-2')
    expect(world.state.openContexts['amelia-1']).toBeDefined()

    world.outputs.add('/agents/amelia-1')
    world.status('p3', 'Approved')
    await dispatcher.tick()
    expect(world.state.assignments.p3!.agent).toBe('amelia-1')
    // Nothing was said since the save, so there is no prepare_clear turn to wait for.
    expect(types('amelia-1').at(-1)).toBe('ticket_closed PMJ-1')
    await dispatcher.turnTick()
    expect(world.control).toContain('clear amelia-1')
    await dispatcher.turnTick()
    expect(world.trail.slice(-2)).toEqual(['clean /agents/amelia-1', 'amelia-1 ticket_approved PMJ-3'])
    expect(world.told.at(-1)).toEqual({ agent: 'amelia-1', text: 'Context cleared: PMJ-3 starts now.' })
    expect(world.toldWith.at(-1)).toEqual({ buttons: [], silent: true })
    expect(world.state.openContexts).toEqual({})
  })

  test('neither pressed, but the conversation went on: unfinished work is saved again before the next ticket', async () => {
    managed(['lead', 'amelia-1'])
    await seeded(ticket('p1', 1), ticket('p2', 2))
    await without('amelia-2')
    await finished()
    await dispatcher.maintain()
    world.later(5 * MINUTE)
    world.turn('amelia-1') // its human asked something
    world.status('p2', 'Approved')
    await dispatcher.tick()
    expect(types('amelia-1').at(-1)).toBe('prepare_clear PMJ-1')
    expect(world.events('amelia-1').at(-1)!.text).toStartWith('PMJ-2 is next, so your context is cleared. Before that, add')
    await dispatcher.turnTick()
    expect(world.control).not.toContain('clear amelia-1')
    world.later(MINUTE)
    world.turn('amelia-1')
    world.later(1_500)
    await dispatcher.turnTick()
    await dispatcher.turnTick()
    expect(world.control).toContain('clear amelia-1')
    expect(types('amelia-1').at(-1)).toBe('ticket_approved PMJ-2')
  })

  test('a ticket that waits for the only developer starts at once: one prepare_clear, no ticket_closed and no buttons', async () => {
    managed(['lead', 'amelia-1'])
    await seeded(ticket('p1', 1), ticket('p2', 2))
    await without('amelia-2')
    world.status('p1', 'Approved')
    world.status('p2', 'Approved')
    await dispatcher.tick()
    world.status('p1', 'Done', 'bot')
    await dispatcher.tick()
    expect(types('amelia-1')).toEqual(['ticket_approved PMJ-1', 'prepare_clear PMJ-1'])
    world.later(MINUTE)
    world.turn('amelia-1')
    world.later(1_500)
    await dispatcher.maintain()
    await dispatcher.maintain()
    expect(types('amelia-1').at(-1)).toBe('ticket_approved PMJ-2')
    expect(world.told).toEqual([])
  })

  test('"Continue conversation" keeps the context and only the clear button; a ticket waits until it is cleared', async () => {
    managed(['lead', 'amelia-1'])
    await seeded(ticket('p1', 1), ticket('p2', 2))
    await without('amelia-2')
    await finished()
    await dispatcher.maintain()
    expect(await dispatcher.keepRequest('amelia-1')).toBe('kept')
    expect(world.told.at(-1)).toEqual({
      agent: 'amelia-1',
      text: 'Context kept. Press "Clear context" when you\'re done with it. After 60 minutes idle, Amelia saves unfinished work and stops.',
    })
    expect(world.toldWith.at(-1)).toEqual({ buttons: ['Clear context'] })

    world.status('p2', 'Approved')
    await dispatcher.tick()
    await dispatcher.tick()
    expect(world.state.assignments).toEqual({})
    expect(world.comments).toEqual([
      {
        page: 'p2',
        text: 'Waiting to start: no developer is free, and you chose to continue the conversation with amelia-1 (press "Clear context" in that chat to end it). The dispatcher starts this ticket as soon as that changes.',
      },
    ])
    expect(world.control).not.toContain('clear amelia-1')

    await dispatcher.clearRequest('amelia-1')
    expect(await dispatcher.keepRequest('amelia-1')).toBe('clearing')
    world.later(1_000)
    world.turn('amelia-1')
    world.later(1_500)
    await dispatcher.turnTick()
    await dispatcher.turnTick()
    await dispatcher.tick()
    expect(world.state.assignments.p2!.agent).toBe('amelia-1')
    expect(types('amelia-1').at(-1)).toBe('ticket_approved PMJ-2')
  })

  test('an open context, kept or not, ends after an hour idle: unfinished work is saved, then the agent stops', async () => {
    managed(['lead', 'amelia-1'])
    await seeded(ticket('p1', 1))
    await finished()
    await dispatcher.maintain()
    await dispatcher.keepRequest('amelia-1')
    world.later(5 * MINUTE)
    world.turn('amelia-1') // the conversation goes on
    world.outputs.add('/agents/amelia-1')
    world.activity.set('lead', { state: 'busy', at: world.time })
    world.later(59 * MINUTE)
    await dispatcher.maintain()
    expect(world.state.openContexts['amelia-1']).toBeDefined()
    world.later(MINUTE)
    await dispatcher.maintain()
    await dispatcher.maintain()
    expect(world.events('amelia-1').at(-1)!.text).toStartWith('you were idle for 60 minutes, so your context is cleared.')
    expect(world.control).toEqual([])
    world.later(MINUTE)
    world.turn('amelia-1')
    world.later(1_500)
    await dispatcher.turnTick()
    expect(world.control).toEqual(['stop amelia-1'])
    expect(world.outputs.size).toBe(0)
    expect(world.told.at(-1)!.text).toBe('Amelia was idle for 60 minutes and stopped. Its next conversation starts with a fresh context.')
    expect(world.toldWith.at(-1)).toEqual({ buttons: [], silent: true })
    expect(world.state.openContexts).toEqual({})
    expect(world.state.clears).toEqual({})
  })

  test('an idle hour with nothing said since the save stops the agent without another turn', async () => {
    managed(['lead', 'amelia-1'])
    await seeded(ticket('p1', 1))
    await finished()
    await dispatcher.maintain()
    world.later(60 * MINUTE)
    world.activity.set('lead', { state: 'busy', at: world.time })
    await dispatcher.maintain()
    await dispatcher.turnTick()
    expect(types('amelia-1')).toEqual(['ticket_approved PMJ-1', 'ticket_closed PMJ-1'])
    expect(world.control).toEqual(['stop amelia-1'])
  })

  test('an agent stopped by hand loses its open context: the buttons and _bmad-output go', async () => {
    managed(['lead', 'amelia-1'])
    await seeded(ticket('p1', 1))
    await finished()
    await dispatcher.maintain()
    world.outputs.add('/agents/amelia-1')
    world.running.delete('amelia-1')
    await dispatcher.maintain()
    expect(world.state.openContexts).toEqual({})
    expect(world.outputs.size).toBe(0)
    expect(world.told.at(-1)!.text).toBe('Amelia was stopped. Its next conversation starts with a fresh context.')
  })

  test('a context the human already cleared gets no buttons', async () => {
    managed(['lead', 'amelia-1'])
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved')
    await dispatcher.tick()
    world.later(MINUTE)
    world.activity.set('amelia-1', { state: 'cleared', at: world.time })
    world.outputs.add('/agents/amelia-1')
    world.status('p1', 'Done', 'bot')
    await dispatcher.tick()
    await dispatcher.maintain()
    expect(world.state.openContexts).toEqual({})
    expect(world.outputs.size).toBe(0)
    expect(world.told).toEqual([])
    expect(types('amelia-1')).toEqual(['ticket_approved PMJ-1'])
  })

  test('an agent that still works on another ticket, or whose own finished ticket is open, keeps its context', async () => {
    managed(['lead', 'amelia-1', 'amelia-2', 'winston'])
    await seeded(ticket('p1', 1), ticket('p2', 2))
    world.status('p1', 'Approved')
    world.status('p2', 'Approved')
    await dispatcher.tick()
    await dispatcher.agentMessage('amelia-1', 'amelia-2', 'I changed the shared helper')
    await dispatcher.agentMessage('winston', 'amelia-1', 'use the cache')
    await dispatcher.agentMessage('winston', 'amelia-2', 'and you too')
    world.status('p1', 'Done', 'bot')
    await dispatcher.tick()
    expect(world.state.clears).toEqual({})
    expect(Object.keys(world.state.openContexts)).toEqual(['amelia-1'])
    expect(types('amelia-2')).not.toContain('prepare_clear PMJ-1')
    expect(types('winston')).not.toContain('prepare_clear PMJ-1')
    expect(world.logs.join('\n')).toContain('PMJ-1: winston still works on another ticket')

    world.status('p2', 'Done', 'bot')
    await dispatcher.tick()
    expect(Object.keys(world.state.openContexts)).toEqual(['amelia-1', 'amelia-2'])
    expect(Object.keys(world.state.clears)).toEqual(['winston'])
  })

  test('Dropped: ticket_dropped goes first, then ticket_closed, then the buttons', async () => {
    managed(['lead', 'amelia-1'])
    await seeded(ticket('p1', 1))
    await finished('Dropped')
    expect(types('amelia-1')).toEqual(['ticket_approved PMJ-1', 'ticket_dropped PMJ-1', 'ticket_closed PMJ-1'])
    await dispatcher.maintain()
    expect(world.told.map((t) => t.text)).toEqual([ASK.replace('Done', 'Dropped')])
    expect(world.control).toEqual([])
  })

  test("a stopped owner gets no clear, so its _bmad-output goes at once", async () => {
    managed(['lead', 'amelia-1'])
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved')
    await dispatcher.tick()
    world.running.delete('amelia-1')
    await dispatcher.maintain()
    world.outputs.add('/agents/amelia-1')
    world.status('p1', 'Done', 'bot')
    await dispatcher.tick()
    expect(world.outputs.size).toBe(0)
    expect(world.state.clears).toEqual({})
  })

  test("a /clear the session doesn't confirm in a minute alerts the lead", async () => {
    managed(['lead', 'mary'])
    world.clearTakes = false
    await seeded()
    expect(await dispatcher.clearRequest('mary')).toBe('accepted')
    world.later(MINUTE)
    world.turn('mary')
    world.later(6_000)
    await dispatcher.maintain()
    expect(world.control).toEqual(['clear mary'])
    world.later(61_000)
    await dispatcher.maintain()
    expect(world.events('lead').at(-1)!.text).toContain("/clear was typed into mary's session")
    expect(world.state.clears).toEqual({})
  })

  test('/clear from Telegram lands a second after the turn ends, and the human hears when it is done', async () => {
    managed(['lead', 'mary'])
    await seeded()
    expect(dispatcher.hasTurnWork()).toBe(false)
    world.activity.set('mary', { state: 'busy', at: world.time })
    await dispatcher.clearRequest('mary')
    expect(dispatcher.hasTurnWork()).toBe(true)
    world.later(1_000)
    await dispatcher.turnTick()
    expect(world.control).toEqual([])
    world.turn('mary')
    world.later(500)
    await dispatcher.turnTick()
    expect(world.control).toEqual([])
    world.later(600)
    await dispatcher.turnTick()
    expect(world.control).toEqual(['clear mary'])
    expect(world.told).toEqual([])
    world.later(1_000)
    await dispatcher.turnTick()
    expect(world.state.clears).toEqual({})
    expect(dispatcher.hasTurnWork()).toBe(false)
    expect(world.told).toEqual([{ agent: 'mary', text: 'Context cleared. Mary starts fresh from your next message.' }])
    // The clear doesn't wait for maintain(), which doesn't run in this test.
    expect(world.polled).toEqual([])
  })

  test("/clear for a stopped agent is answered at once; one that doesn't take is reported to the human", async () => {
    managed(['lead', 'mary'])
    await seeded()
    await dispatcher.clearRequest('john')
    await dispatcher.turnTick()
    expect(world.state.clears.john).toBeUndefined()
    expect(world.told).toEqual([{ agent: 'john', text: 'Context cleared. John starts fresh from your next message.' }])

    world.clearTakes = false
    await dispatcher.clearRequest('mary')
    world.later(1_000)
    world.turn('mary')
    world.later(1_500)
    await dispatcher.turnTick()
    world.later(61_000)
    await dispatcher.turnTick()
    expect(world.told.at(-1)).toEqual({
      agent: 'mary',
      text: "The clear didn't take effect. Check Mary's window on the PC: launch.sh attach.",
    })
  })

  test('without session control, a request to clear or keep the context is refused', async () => {
    await seeded()
    expect(await dispatcher.clearRequest('mary')).toBe('unavailable')
    expect(await dispatcher.keepRequest('mary')).toBe('unavailable')
  })

  test('agents idle for an hour are stopped; owners, busy agents and agents with waiting events are not', async () => {
    managed(['lead', 'mary', 'john', 'winston', 'amelia-1'])
    await seeded(ticket('p1', 1))
    world.status('p1', 'Approved')
    await dispatcher.tick()
    world.activity.set('lead', { state: 'idle', at: world.time - 30 * MINUTE })
    world.activity.set('mary', { state: 'idle', at: world.time - 61 * MINUTE })
    world.activity.set('john', { state: 'busy', at: world.time - 120 * MINUTE })
    world.activity.set('winston', { state: 'started', at: world.time - 90 * MINUTE })
    world.activity.set('amelia-1', { state: 'idle', at: world.time - 120 * MINUTE })
    world.state.lastDelivered['amelia-1'] = new Date(world.time - 120 * MINUTE).toISOString()
    await dispatcher.maintain()
    expect(world.control).toEqual(['stop mary', 'stop winston'])
  })

  test('PMJ_IDLE_STOP_MINUTES=0 never stops an agent', async () => {
    managed(['mary'], 0)
    world.activity.set('mary', { state: 'idle', at: world.time - 600 * MINUTE })
    await dispatcher.maintain()
    expect(world.control).toEqual([])
  })

  test("a message from the human to a stopped agent's bot starts it; running agents' bots are never polled", async () => {
    managed(['lead'])
    world.telegram.set('mary', { lastId: 5, fromHuman: 1, onlyContext: false })
    await dispatcher.maintain()
    expect(world.polled).not.toContain('lead')
    expect(world.told).toEqual([{ agent: 'mary', text: 'Starting Mary. It answers in a minute or so.' }])
    expect(world.confirmed).toEqual([])
    await dispatcher.settled()
    expect(world.control).toEqual(['start mary'])
    world.polled = []
    await dispatcher.maintain()
    expect(world.polled).not.toContain('mary')
    expect(world.told).toHaveLength(1)
  })

  test("a lone /clear to a stopped agent is answered without starting it; strangers' updates are dropped", async () => {
    managed([])
    world.telegram.set('john', { lastId: 7, fromHuman: 1, onlyContext: true })
    world.telegram.set('sofia', { lastId: 9, fromHuman: 0, onlyContext: false })
    await dispatcher.maintain()
    await dispatcher.settled()
    expect(world.confirmed).toEqual(['john 7', 'sofia 9'])
    expect(world.told).toEqual([
      { agent: 'john', text: "John isn't running, so its next conversation starts with a fresh context anyway." },
    ])
    expect(world.control).toEqual([])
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

describe('Decisions guard', () => {
  const alerts = () => world.delivered.filter((d) => d.agent === 'lead' && d.event.type === 'alert').map((d) => d.event.text)

  test('the first poll records the rows and takes no action', async () => {
    world.decide('d1', 'Decided', 'bot', 1)
    await dispatcher.tick()
    expect(world.decisionWrites).toEqual([])
    expect(world.state.decisionsSeeded).toBe(true)
    expect(world.state.decisionStatuses).toEqual({ d1: 'Decided' })
  })

  test('an agent setting Decided, Rejected or Superseded is set back and the human is told', async () => {
    world.decide('d1', 'Proposed', 'human', 139)
    world.decide('d2', 'Decided', 'human', 140)
    await dispatcher.tick()
    world.decide('d1', 'Decided', 'bot')
    world.decide('d2', 'Superseded', 'stranger')
    await dispatcher.tick()
    expect(world.decisionWrites).toEqual([
      { page: 'd1', status: 'Proposed' },
      { page: 'd2', status: 'Decided' },
    ])
    expect(alerts()).toEqual([
      'D-139 was set to Decided by an agent. Only you set Decided, Rejected or Superseded, so the dispatcher set it back to Proposed.',
      'D-140 was set to Superseded by someone other than the human. Only you set Decided, Rejected or Superseded, so the dispatcher set it back to Decided.',
    ])
    // The revert itself is not acted on again.
    await dispatcher.tick()
    expect(world.decisionWrites).toHaveLength(2)
  })

  test('the human sets any status; agents add and move Open and Proposed rows', async () => {
    world.decide('d1', 'Proposed', 'human')
    await dispatcher.tick()
    world.decide('d1', 'Decided', 'human')
    world.decide('d2', 'Proposed', 'bot', 2)
    world.decide('d3', 'Open', 'bot', 3)
    await dispatcher.tick()
    expect(world.decisionWrites).toEqual([])
    expect(alerts()).toEqual([])
    expect(world.state.decisionStatuses).toEqual({ d1: 'Decided', d2: 'Proposed', d3: 'Open' })
  })

  test('a new row created as Decided by an agent becomes Proposed', async () => {
    await dispatcher.tick()
    world.decide('d9', 'Decided', 'bot', 150)
    await dispatcher.tick()
    expect(world.decisionWrites).toEqual([{ page: 'd9', status: 'Proposed' }])
  })

  test('proposeDecision adds a Proposed decision or an Open question with the agent as source', async () => {
    expect(await dispatcher.proposeDecision('sofia', 'decision', 'Ship without sign-up.', 'Why.')).toBe('D-147 https://www.notion.so/d')
    await dispatcher.proposeDecision('sofia', 'question', 'Which countries first?', '')
    expect(world.proposed).toEqual([
      { title: 'Ship without sign-up.', status: 'Proposed', source: 'sofia, 2026-12-16', body: 'Why.' },
      { title: 'Which countries first?', status: 'Open', source: 'sofia, 2026-12-16', body: '' },
    ])
  })
})
