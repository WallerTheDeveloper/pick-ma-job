// One poll ("tick"): read the board, act on the human's status changes, start queued tickets,
// read the agents' PRs, then deliver events. All state changes happen inside `serialize`.
//
// With a ControlPort, the dispatcher also runs the agents' sessions ("maintain", every few
// seconds): it starts an agent when an event or a Telegram message waits for it, types /clear
// into a session when its ticket is Done or Dropped or when asked to, and stops agents that have
// been idle for a while.

import { join } from 'node:path'
import type { ControlPort } from './control.ts'
import type { Feedback, PullRequest } from './github.ts'
import { humanFeedback } from './github.ts'
import {
  ACTIVE,
  branchFor,
  checkStart,
  decide,
  decisionRevert,
  ticketRef,
  type Action,
  type Assignment,
  type Editor,
  type Ticket,
} from './rules.ts'
import type { AgentEvent, ClearRequest, OpenContext, State } from './state.ts'
import { decisionRef, type DecisionPage, type TicketPage } from './notion.ts'
import { CLEAR_BUTTON, KEEP_BUTTON, type TelegramPort } from './telegram.ts'

const MAX_EVENT_TEXT = 15_000
const MAX_ITEM_TEXT = 2_000
/** A session must have been idle this long before /clear is typed into it. */
const CLEAR_QUIET_MS = 1_000
/** An event that started no turn in this long doesn't hold up a clear any more. */
const CLEAR_NO_TURN_MS = 10 * 60_000
/** How long the session has to confirm a typed /clear. */
const CLEAR_CONFIRM_MS = 60_000
/** Between two attempts to start the same agent. */
const START_RETRY_MS = 2 * 60_000
/** Between two log lines about the same trouble. */
const QUIET_LOG_MS = 10 * 60_000

export type NotionPort = {
  tickets(dataSource: string): Promise<TicketPage[]>
  editorOf(userId: string | null): Promise<Editor>
  setStatus(pageId: string, status: string): Promise<void>
  comment(pageId: string, text: string): Promise<void>
  /** Creates an Agent ticket in Draft; resolves with its URL. */
  createDraft(dataSource: string, title: string, body: string, estimatedMinutes: number | null): Promise<string>
  decisions(dataSource: string): Promise<DecisionPage[]>
  setDecisionStatus(pageId: string, status: string): Promise<void>
  /** Adds a Decisions row; resolves with "D-<n> <url>". */
  createDecision(dataSource: string, title: string, status: string, source: string, body: string): Promise<string>
}
export type GitHubPort = {
  login(): string
  pullForBranch(branch: string): Promise<PullRequest | null>
  feedback(pr: number): Promise<Feedback[]>
}
export type GitPort = {
  prepareWorktree(branch: string, base: string, path: string): Promise<void>
  removeWorktree(path: string): Promise<void>
  /** Deletes the untracked files in <worktree>/_bmad-output; false when there is no such folder. */
  cleanOutput(worktree: string): Promise<boolean>
}
export type Delivery = 'delivered' | 'failed' | 'rejected'
export type Transport = {
  deliver(agent: string, event: AgentEvent): Promise<Delivery>
  isUp(agent: string): Promise<boolean>
}

export type DispatcherOptions = {
  dataSource: string
  /** Data source of the Decisions database. Without it, Decisions are neither guarded nor writable. */
  decisionsSource?: string
  developers: string[]
  productOwner: string
  lead: string
  plans: Record<string, string>
  slotsDir: string
  /** The agents' own worktrees, ~/pmj/agents/<name>. */
  agentsDir: string
  humanGithubLogins: string[]
  notion: NotionPort
  github: GitHubPort
  git: GitPort
  transport: Transport
  state: State
  save: (state: State) => void
  log: (line: string) => void
  now?: () => Date
  /** Starts, clears and stops sessions. Without it, the dispatcher only delivers events. */
  control?: ControlPort
  /** Looks at stopped agents' bots for the human's messages. Needs control. */
  telegram?: TelegramPort
  /** The agents whose sessions the dispatcher runs: roster name -> display name. */
  agents?: Record<string, string>
  /** Stops an agent idle this long. 0: never. Default 60 minutes. */
  idleStopMs?: number
}

function message(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

export class Dispatcher {
  readonly state: State
  private tickets = new Map<string, Ticket>()
  /** When the last read of the board began, in milliseconds. */
  private boardReadAt = 0
  private lock: Promise<unknown> = Promise.resolve()
  lastTick: string | null = null
  /** tmux windows that ran at the last look. */
  private running = new Set<string>()
  /** Agents being started now. */
  private starting = new Set<string>()
  private lastStartTry = new Map<string, number>()
  /** Agents whose last start failed: they don't count as free developer slots. */
  private startFailed = new Set<string>()
  /** Agent -> the Telegram update the human was last told "Starting" about. */
  private wakeTold = new Map<string, number>()
  /** Agents whose bot couldn't send the buttons: only maintain tries again, not every second. */
  private buttonsFailed = new Set<string>()
  private quietLogs = new Map<string, number>()
  /** Starts run one at a time, outside the lock: one can take minutes. */
  private startChain: Promise<unknown> = Promise.resolve()
  private inflight = new Set<Promise<unknown>>()

  constructor(private readonly o: DispatcherOptions) {
    this.state = o.state
  }

  private clock(): number {
    return (this.o.now ?? (() => new Date()))().getTime()
  }

  private now(): string {
    return new Date(this.clock()).toISOString()
  }

  /** Whether the dispatcher runs this agent's session. */
  private managed(agent: string): boolean {
    return this.o.control !== undefined && this.o.agents !== undefined && Object.hasOwn(this.o.agents, agent)
  }

  private display(agent: string): string {
    return this.o.agents?.[agent] ?? agent
  }

  /** Logs a line at most once every QUIET_LOG_MS per key. */
  private quiet(key: string, line: string): void {
    const last = this.quietLogs.get(key)
    if (last !== undefined && this.clock() - last < QUIET_LOG_MS) return
    this.quietLogs.set(key, this.clock())
    this.o.log(line)
  }

  /** Resolves once every background start has finished. */
  async settled(): Promise<void> {
    while (this.inflight.size > 0) await Promise.all([...this.inflight])
  }

  /** Runs `fn` after every earlier call has finished, so ticks and messages never interleave. */
  serialize<T>(fn: () => Promise<T>): Promise<T> {
    const run = this.lock.then(fn, fn)
    this.lock = run.catch(() => undefined)
    return run
  }

  tick(): Promise<void> {
    return this.serialize(async () => {
      await this.refreshRunning()
      await this.readBoard()
      try {
        await this.pollDecisions()
      } catch (err) {
        this.o.log(`Decisions poll failed: ${message(err)}`)
      }
      try {
        await this.pollGitHub()
      } catch (err) {
        this.o.log(`GitHub poll failed: ${message(err)}`)
      }
      await this.flush()
      this.lastTick = this.now()
      this.o.save(this.state)
    })
  }

  /** Queues an agent's message to another agent and tries to deliver it at once. */
  agentMessage(from: string, to: string, text: string): Promise<'delivered' | 'queued'> {
    return this.serialize(async () => {
      this.involve(from, to)
      const id = this.send(to, { type: 'agent_message', text, meta: { from } })
      await this.flush(to)
      this.o.save(this.state)
      return this.state.outbox.some((entry) => entry.id === id) ? 'queued' : 'delivered'
    })
  }

  // ---- Notion ----

  /** Acts on the board's changes, then starts the tickets that wait for a slot. */
  private async readBoard(): Promise<void> {
    this.boardReadAt = this.clock()
    try {
      await this.pollNotion()
    } catch (err) {
      this.o.log(`Notion poll failed: ${message(err)}`)
      return
    }
    try {
      await this.startQueued()
    } catch (err) {
      this.o.log(`starting queued tickets failed: ${message(err)}`)
    }
  }

  private async pollNotion(): Promise<void> {
    const pages = await this.o.notion.tickets(this.o.dataSource)
    this.tickets = new Map(pages.map((page) => [page.ticket.id, page.ticket]))
    const { state } = this

    if (!state.seeded) {
      for (const { ticket } of pages) state.statuses[ticket.id] = ticket.status
      state.seeded = true
      const approved = pages.filter((p) => p.ticket.origin === 'Agent' && p.ticket.status === 'Approved').length
      this.o.log(`first poll: recorded ${pages.length} tickets and took no action`)
      if (approved > 0) {
        this.o.log(`${approved} Agent tickets were already Approved; set them to Approved again to start them`)
      }
      return
    }

    for (const { ticket, lastEditedBy } of pages) {
      const known = Object.hasOwn(state.statuses, ticket.id)
      const from = known ? state.statuses[ticket.id]! : null
      if (known && from === ticket.status) continue
      if (ticket.origin !== 'Agent') {
        state.statuses[ticket.id] = ticket.status
        continue
      }
      let editor: Editor
      try {
        editor = await this.o.notion.editorOf(lastEditedBy)
      } catch (err) {
        // Leave the old status recorded, so the change is looked at again next poll.
        this.o.log(`${ticketRef(ticket)}: cannot tell who changed it (${message(err)}); will retry`)
        continue
      }
      state.statuses[ticket.id] = ticket.status
      this.o.log(`${ticketRef(ticket)}: ${from ?? 'new'} -> ${ticket.status ?? 'no status'} by ${editor}`)
      const actions = decide({ ticket, from, to: ticket.status, editor }, Object.hasOwn(state.assignments, ticket.id))
      for (const action of actions) await this.apply(action, ticket)
    }

    for (const id of Object.keys(state.statuses)) {
      if (this.tickets.has(id)) continue
      delete state.statuses[id]
      state.queue = state.queue.filter((entry) => entry.page !== id)
      const assignment = state.assignments[id]
      if (assignment) {
        this.alert(`${assignment.ticket} is no longer in the Tickets database, but ${assignment.agent} still owns it. Its worktree ${assignment.worktree} was left in place.`)
        delete state.assignments[id]
        delete state.seenFeedback[id]
      }
      delete state.involved[id]
    }
  }

  /**
   * Only the human sets a decision to Decided, Rejected or Superseded (D-140). Anyone else's such
   * change is set back, and the human is told through the lead.
   */
  private async pollDecisions(): Promise<void> {
    const source = this.o.decisionsSource
    if (!source) return
    const pages = await this.o.notion.decisions(source)
    const { state } = this
    if (!state.decisionsSeeded) {
      for (const page of pages) state.decisionStatuses[page.id] = page.status
      state.decisionsSeeded = true
      this.o.log(`first Decisions poll: recorded ${pages.length} rows and took no action`)
      return
    }
    const seen = new Set<string>()
    for (const page of pages) {
      seen.add(page.id)
      const known = Object.hasOwn(state.decisionStatuses, page.id)
      const from = known ? state.decisionStatuses[page.id]! : null
      if (known && from === page.status) continue
      const ref = decisionRef(page)
      let editor: Editor
      try {
        editor = await this.o.notion.editorOf(page.lastEditedBy)
      } catch (err) {
        this.o.log(`${ref}: cannot tell who changed it (${message(err)}); will retry`)
        continue
      }
      const back = decisionRevert({ from, to: page.status, editor })
      if (back === null) {
        state.decisionStatuses[page.id] = page.status
        continue
      }
      const who = editor === 'integration' ? 'an agent' : 'someone other than the human'
      try {
        await this.o.notion.setDecisionStatus(page.id, back)
        state.decisionStatuses[page.id] = back
        this.alert(`${ref} was set to ${page.status} by ${who}. Only you set Decided, Rejected or Superseded, so the dispatcher set it back to ${back}.`)
      } catch (err) {
        this.alert(`${ref} was set to ${page.status} by ${who}, and setting it back to ${back} failed (${message(err)}). Set it yourself.`)
        state.decisionStatuses[page.id] = page.status
      }
    }
    for (const id of Object.keys(state.decisionStatuses)) if (!seen.has(id)) delete state.decisionStatuses[id]
  }

  private async apply(action: Action, ticket: Ticket): Promise<void> {
    const { state } = this
    const ref = ticketRef(ticket)
    const assignment = state.assignments[ticket.id]
    switch (action.kind) {
      case 'queue':
        if (!assignment && !state.queue.some((entry) => entry.page === ticket.id)) {
          state.queue.push({ page: ticket.id, since: this.now(), blocker: null })
        }
        return
      case 'unqueue':
        state.queue = state.queue.filter((entry) => entry.page !== ticket.id)
        return
      case 'alert':
        this.alert(action.text)
        return
      case 'revert':
        try {
          await this.o.notion.setStatus(ticket.id, action.to)
          state.statuses[ticket.id] = action.to
        } catch (err) {
          this.alert(`${ref}: setting it back to ${action.to} failed (${message(err)}). Set it yourself.`)
        }
        return
      case 'release':
        if (!assignment) return
        try {
          // BMAD's output alone would keep git from removing the worktree (D-155).
          await this.o.git.cleanOutput(assignment.worktree)
          await this.o.git.removeWorktree(assignment.worktree)
        } catch (err) {
          this.alert(`${ref} is ${ticket.status}, but its worktree ${assignment.worktree} could not be removed: ${message(err)}`)
        }
        delete state.assignments[ticket.id]
        delete state.seenFeedback[ticket.id]
        this.o.log(`${ref}: ${assignment.agent} is free again`)
        await this.afterTicket(ticket, assignment)
        return
      case 'send': {
        if (action.to === 'po') {
          this.send(this.o.productOwner, {
            type: 'changes_requested',
            ticket: ref,
            text: `${ref} "${ticket.name}": your human set Changes Requested. Follow pmj-ticket-workflow for changes_requested.`,
            meta: { page: ticket.id },
          })
          return
        }
        if (!assignment) return
        if (action.type === 'pr_not_approved') {
          this.send(assignment.agent, {
            type: 'pr_not_approved',
            ticket: ref,
            ...(assignment.pr ? { pr: String(assignment.pr) } : {}),
            text: `${ref}: your human set Not Approved After PR${assignment.pr ? ` on PR #${assignment.pr}` : ''}. Follow pmj-ticket-workflow for pr_not_approved.`,
            meta: { page: ticket.id, branch: assignment.branch, base: assignment.base, worktree: assignment.worktree },
          })
        } else {
          this.send(assignment.agent, {
            type: 'ticket_dropped',
            ticket: ref,
            text: `${ref} was set to Dropped. Stop work on it, push nothing more, and tell your human what was left unfinished.`,
            meta: { page: ticket.id },
          })
        }
        return
      }
    }
  }

  // ---- Starting queued tickets ----

  private async startQueued(): Promise<void> {
    const { state } = this
    if (state.queue.length === 0) return
    const assignments = state.assignments
    const running = [...this.tickets.values()].filter(
      (t) => (t.status !== null && ACTIVE.has(t.status)) || Object.hasOwn(assignments, t.id),
    )
    const busy = new Set(Object.values(assignments).map((a) => a.agent))
    // A conversation the human chose to continue isn't ended by a ticket.
    const kept = this.o.developers.filter((name) => !busy.has(name) && state.openContexts[name]?.kept)
    const idle = this.o.developers.filter((name) => !busy.has(name) && !kept.includes(name))
    const free: string[] = []
    // Stopped slots come after running ones; the dispatcher starts one when its ticket_approved waits.
    const startable: string[] = []
    // Last come the ones whose context is still open after a ticket: it is cleared first.
    const open: string[] = []
    for (const name of idle) {
      if (await this.o.transport.isUp(name)) (state.openContexts[name] ? open : free).push(name)
      else if (this.managed(name) && !this.startFailed.has(name)) startable.push(name)
    }
    free.push(...startable, ...open)
    let noSlot = 'every developer slot is busy'
    if (kept.length > 0) {
      noSlot = `no developer is free, and you chose to continue the conversation with ${kept.join(' and ')} (press "${CLEAR_BUTTON}" in that chat to end it)`
    } else if (free.length < idle.length) {
      // A slot that is idle but not running makes "busy" the wrong reason to give.
      noSlot = this.o.control ? 'no free developer slot could be started' : 'no free developer slot is running'
    }

    for (const entry of [...state.queue]) {
      const ticket = this.tickets.get(entry.page)
      if (!ticket || ticket.status !== 'Approved' || ticket.origin !== 'Agent' || Object.hasOwn(assignments, entry.page)) {
        state.queue = state.queue.filter((e) => e !== entry)
        continue
      }
      const check = checkStart(ticket, this.tickets, running, free, this.o.plans, noSlot)
      if (!check.ok) {
        await this.block(entry, ticket, check.blocker)
        continue
      }
      const ref = ticketRef(ticket)
      const branch = branchFor(ticket)
      const worktree = join(this.o.slotsDir, check.agent, `pmj-${ticket.number}`)
      try {
        await this.o.git.prepareWorktree(branch, check.base, worktree)
      } catch (err) {
        if (await this.block(entry, ticket, `the dispatcher could not prepare its worktree (${message(err)})`)) {
          this.alert(`${ref}: the worktree for ${branch} could not be prepared: ${message(err)}`)
        }
        continue
      }
      assignments[ticket.id] = { ticket: ref, agent: check.agent, branch, base: check.base, worktree, pr: null, notified: [] }
      state.queue = state.queue.filter((e) => e !== entry)
      free.splice(free.indexOf(check.agent), 1)
      running.push(ticket)
      this.o.log(`${ref}: started on ${check.agent} in ${worktree}`)
      await this.closeContext(check.agent, `${ref} is next`, `Context cleared: ${ref} starts now.`)
      this.send(check.agent, {
        type: 'ticket_approved',
        ticket: ref,
        text: `${ref} "${ticket.name}" is Approved and yours. Worktree ${worktree}, branch ${branch}, from ${check.base}. Follow pmj-ticket-workflow for ticket_approved.`,
        meta: { page: ticket.id, branch, base: check.base, worktree },
      })
    }
  }

  /** Comments on the ticket once per new blocker. Returns true when the blocker is new. */
  private async block(entry: State['queue'][number], ticket: Ticket, blocker: string): Promise<boolean> {
    if (entry.blocker === blocker) return false
    try {
      await this.o.notion.comment(ticket.id, `Waiting to start: ${blocker}. The dispatcher starts this ticket as soon as that changes.`)
    } catch (err) {
      this.o.log(`${ticketRef(ticket)}: commenting the blocker failed (${message(err)}); will retry`)
      return false
    }
    entry.blocker = blocker
    this.o.log(`${ticketRef(ticket)}: waiting: ${blocker}`)
    return true
  }

  // ---- GitHub ----

  /** `mergesOnly` looks only at PRs seen before and not yet merged, with one call each, and skips their feedback. */
  private async pollGitHub(mergesOnly = false): Promise<void> {
    const { state } = this
    for (const [page, assignment] of Object.entries(state.assignments)) {
      if (mergesOnly && (!assignment.pr || assignment.notified.includes(`merged-${assignment.pr}`))) continue
      const pr = await this.o.github.pullForBranch(assignment.branch)
      if (!pr) continue
      assignment.pr = pr.number
      const once = (key: string): boolean => {
        if (assignment.notified.includes(key)) return false
        assignment.notified.push(key)
        return true
      }
      if (pr.base !== assignment.base && once(`base-${pr.number}`)) {
        this.alert(`${assignment.ticket}: PR #${pr.number} targets ${pr.base}, not ${assignment.base}. Agents' PRs must target the plan's release branch. ${pr.url}`)
      }
      if (pr.merged) {
        if (once(`merged-${pr.number}`)) {
          this.send(assignment.agent, {
            type: 'pr_merged',
            ticket: assignment.ticket,
            pr: String(pr.number),
            text: `${assignment.ticket}: PR #${pr.number} was merged into ${pr.base}. Follow pmj-ticket-workflow for pr_merged.`,
            meta: { page },
          })
        }
        continue
      }
      if (pr.state !== 'open') {
        if (once(`closed-${pr.number}`)) {
          this.alert(`${assignment.ticket}: PR #${pr.number} was closed without merging. ${assignment.agent} still owns the ticket. ${pr.url}`)
        }
        continue
      }
      if (mergesOnly) continue
      const seen = new Set(state.seenFeedback[page] ?? [])
      const fresh = humanFeedback(await this.o.github.feedback(pr.number), this.o.github.login(), this.o.humanGithubLogins).filter(
        (item) => !seen.has(item.key),
      )
      if (fresh.length === 0) continue
      for (const item of fresh) seen.add(item.key)
      state.seenFeedback[page] = [...seen]
      const authors = [...new Set(fresh.map((item) => item.author))].join(',')
      this.send(assignment.agent, {
        type: 'pr_comment',
        ticket: assignment.ticket,
        pr: String(pr.number),
        text: feedbackText(assignment.ticket, pr.number, fresh),
        meta: { author: authors },
      })
    }
  }

  // ---- Sessions: start, clear, stop ----

  /**
   * Runs between ticks, every few seconds: looks for merged PRs, delivers events, types /clear where
   * one waits, sends the buttons after a ticket, stops idle agents and starts stopped agents that
   * their human wrote to.
   */
  maintain(): Promise<void> {
    return this.serialize(async () => {
      if (!(await this.refreshRunning())) return
      try {
        await this.pollGitHub(true)
      } catch (err) {
        this.quiet('merges', `looking for merged PRs failed: ${message(err)}`)
      }
      await this.flush()
      if (await this.processClears()) await this.flush()
      await this.offerButtons()
      await this.stopIdle()
      await this.wake()
      this.o.save(this.state)
    })
  }

  /** An agent asks for its own context to be cleared: its human sent /clear or pressed "Clear context". */
  clearRequest(agent: string): Promise<'accepted' | 'unavailable'> {
    return this.serialize(async () => {
      if (!this.managed(agent)) return 'unavailable'
      this.requestClear(agent, 'its human asked for it', { tell: true })
      this.o.save(this.state)
      return 'accepted'
    })
  }

  /**
   * An agent's human pressed "Continue conversation": no ticket ends this conversation any more.
   * "Clear context" stays on as the only button.
   */
  keepRequest(agent: string): Promise<'kept' | 'clearing' | 'unavailable'> {
    return this.serialize(async () => {
      if (!this.managed(agent)) return 'unavailable'
      if (this.state.clears[agent]) return 'clearing'
      const open = this.state.openContexts[agent]
      if (open) {
        open.asked = true
        open.kept = true
        this.o.log(`${agent}: its human continues the conversation after ${open.ticket}`)
      }
      const idle = this.idleMinutes()
      try {
        await this.o.telegram?.tell(
          agent,
          `Context kept. Press "${CLEAR_BUTTON}" when you're done with it.` +
            (idle === null ? '' : ` After ${idle} minutes idle, ${this.display(agent)} saves unfinished work and stops.`),
          { buttons: [CLEAR_BUTTON] },
        )
      } catch (err) {
        this.o.log(`telling the human through ${agent}'s bot failed: ${message(err)}`)
      }
      this.o.save(this.state)
      return 'kept'
    })
  }

  /**
   * True when something should happen right after an agent's turn: main.ts asks every second and
   * then runs turnTick. It only reads the activity files.
   */
  hasTurnWork(): boolean {
    return this.o.control !== undefined && (this.hasPendingClears() || this.ownerTurnEnded() || this.buttonsDue())
  }

  private hasPendingClears(): boolean {
    return Object.keys(this.state.clears).length > 0
  }

  /** Whether a ticket's owner ended a turn since the last read of the board. It may have changed its ticket. */
  private ownerTurnEnded(): boolean {
    return Object.values(this.state.assignments).some(({ agent }) => {
      const activity = this.o.control!.activity(agent)
      return activity?.state === 'idle' && activity.at > this.boardReadAt
    })
  }

  /** Whether the turn that saved unfinished work has ended for a context whose human has no buttons yet. */
  private buttonsDue(): boolean {
    return Object.entries(this.state.openContexts).some(
      ([agent, open]) => !this.buttonsFailed.has(agent) && !open.asked && this.saved(agent, open),
    )
  }

  /**
   * The part of maintain that follows an agent's turn: reads the board when a ticket's owner may have
   * changed it, types and confirms clears, and sends the buttons after a ticket.
   */
  turnTick(): Promise<void> {
    return this.serialize(async () => {
      if (!this.hasTurnWork() || !(await this.refreshRunning())) return
      if (this.ownerTurnEnded()) {
        await this.readBoard()
        await this.flush()
      }
      if (await this.processClears()) await this.flush()
      await this.offerButtons()
      this.o.save(this.state)
    })
  }

  /** Adds unfinished work as an Agent ticket in Draft. Resolves with the page's URL. */
  async addBacklog(from: string, title: string, text: string, estimatedMinutes: number | null): Promise<string> {
    const body = `${text}\n\nAdded as backlog by ${this.display(from)} (${from}).`
    const url = await this.o.notion.createDraft(this.o.dataSource, title, body, estimatedMinutes)
    this.o.log(`${from} added backlog "${title}": ${url}`)
    return url
  }

  /**
   * Adds a decision as Proposed, or an open question as Open, to Decisions. Only the human moves
   * it on. Resolves with "D-<n> <url>".
   */
  async proposeDecision(from: string, kind: 'decision' | 'question', title: string, text: string): Promise<string> {
    const source = this.o.decisionsSource
    if (!source) throw new Error('the Decisions database is not configured ([dispatcher] decisions_data_source)')
    const status = kind === 'question' ? 'Open' : 'Proposed'
    const name = this.display(from)
    const origin = `${name === from ? from : `${name} (${from})`}, ${this.now().slice(0, 10)}`
    const created = await this.o.notion.createDecision(source, title, status, origin, text)
    this.o.log(`${from} added ${status} "${title}": ${created}`)
    return created
  }

  private async refreshRunning(): Promise<boolean> {
    if (!this.o.control) return false
    try {
      this.running = await this.o.control.running()
      return true
    } catch (err) {
      this.quiet('running', `reading which agents run failed: ${message(err)}`)
      return false
    }
  }

  /** Records that two agents talked while one of them owned a ticket. */
  private involve(a: string, b: string): void {
    for (const [page, assignment] of Object.entries(this.state.assignments)) {
      const other = assignment.agent === a ? b : assignment.agent === b ? a : null
      if (other === null) continue
      const list = (this.state.involved[page] ??= [])
      if (!list.includes(other)) list.push(other)
    }
  }

  /**
   * After Done or Dropped. The owner saves unfinished work as backlog and keeps its context: its
   * human gets the buttons to clear it or go on (offerButtons, D-181). The agents it messaged with
   * while it held the ticket save theirs too, then their contexts are cleared. An agent that still
   * works on another ticket, or whose own finished ticket's context is open, keeps its context.
   */
  private async afterTicket(ticket: Ticket, assignment: Assignment): Promise<void> {
    const { state } = this
    const ref = ticketRef(ticket)
    const status = ticket.status ?? 'closed'
    const owner = assignment.agent
    const involved = (state.involved[ticket.id] ?? []).filter((agent) => agent !== owner)
    delete state.involved[ticket.id]
    const owners = new Set(Object.values(state.assignments).map((a) => a.agent))
    const onOtherTickets = new Set(Object.values(state.involved).flat())
    for (const agent of involved) {
      if (!this.live(agent)) continue
      if (owners.has(agent) || onOtherTickets.has(agent) || state.openContexts[agent]) {
        this.o.log(`${ref}: ${agent} still works on another ticket, so its context stays`)
        continue
      }
      this.prepareClear(
        agent,
        ref,
        ticket.id,
        `${ref} is ${status}. You worked with ${this.display(owner)} on it, so your context is cleared too.`,
      )
      this.requestClear(agent, `${ref} is ${status}`)
    }

    const clear = state.clears[owner]
    if (clear) {
      // Its human sent /clear before the dispatcher saw that the ticket is closed.
      clear.cleanOutput = true
      return
    }
    if (!this.live(owner) || this.untouched(owner)) {
      // Nothing to keep, so what the ticket left behind goes at once (D-155).
      await this.cleanAgentOutput(owner)
      return
    }
    this.send(owner, {
      type: 'ticket_closed',
      ticket: ref,
      text:
        `${ref} is ${status}. Add each piece of unfinished work from this conversation that isn't on the board yet, ` +
        `about ${ref} or anything else, with add_backlog. Don't start new work and don't ask your human. ` +
        `Your context stays open: once this turn ends, your human gets the buttons "${CLEAR_BUTTON}" and "${KEEP_BUTTON}".`,
      meta: { page: ticket.id },
    })
    this.buttonsFailed.delete(owner)
    state.openContexts[owner] = {
      ticket: ref,
      page: ticket.id,
      status,
      since: this.now(),
      savedAt: null,
      asked: false,
      kept: false,
    }
  }

  /** Whether the agent has a session, or is getting one. */
  private live(agent: string): boolean {
    return this.managed(agent) && (this.running.has(agent) || this.starting.has(agent))
  }

  /** Whether the session has had no turn since it started or was cleared, and nothing waits for it. */
  private untouched(agent: string): boolean {
    if (this.state.outbox.some((entry) => entry.agent === agent)) return false
    const activity = this.o.control!.activity(agent)
    if (activity?.state !== 'started' && activity?.state !== 'cleared') return false
    return activity.at >= (Date.parse(this.state.lastDelivered[agent] ?? '') || 0)
  }

  private prepareClear(agent: string, ticket: string, page: string, why: string): void {
    this.send(agent, {
      type: 'prepare_clear',
      ticket,
      text:
        `${why} Before that, add each piece of unfinished work from this conversation that isn't on the board yet, ` +
        `about ${ticket} or anything else, with add_backlog. Don't start new work and don't ask your human. ` +
        'The dispatcher clears your context once this turn ends.',
      meta: { page },
    })
  }

  /** Whether the agent saved the unfinished work of its open context: the turn ticket_closed started has ended. */
  private saved(agent: string, open: OpenContext): boolean {
    if (this.state.outbox.some((entry) => entry.agent === agent)) return false
    return open.savedAt !== null || this.turnEnded(agent, this.saveAskedAt(agent, open))
  }

  /** When the agent was last sent an event since its ticket closed, in milliseconds. */
  private saveAskedAt(agent: string, open: OpenContext): number {
    return Math.max(Date.parse(open.since), Date.parse(this.state.lastDelivered[agent] ?? '') || 0)
  }

  /** Sends the buttons for each open context, once the turn that saved unfinished work has ended. */
  private async offerButtons(): Promise<void> {
    const { state } = this
    for (const [agent, open] of Object.entries(state.openContexts)) {
      if (this.starting.has(agent)) continue
      if (!this.running.has(agent)) {
        // Stopped by hand, or gone with the PC: the context is gone too.
        delete state.openContexts[agent]
        await this.cleanAgentOutput(agent)
        if (open.asked) await this.note(agent, `${this.display(agent)} was stopped. Its next conversation starts with a fresh context.`)
        continue
      }
      if (open.asked || !this.saved(agent, open)) continue
      if (open.savedAt === null) {
        const activity = this.o.control!.activity(agent)
        if (activity !== null && activity.at > this.saveAskedAt(agent, open)) open.savedAt = activity.at
      }
      const idle = this.idleMinutes()
      try {
        await this.o.telegram?.tell(
          agent,
          `${open.ticket} is ${open.status}. Clear the context, or continue this conversation? If you press neither, ` +
            `it is cleared before ${this.display(agent)}'s next ticket${idle === null ? '' : `, or after ${idle} minutes idle`}.`,
          { buttons: [CLEAR_BUTTON, KEEP_BUTTON] },
        )
        open.asked = true
        this.buttonsFailed.delete(agent)
      } catch (err) {
        this.buttonsFailed.add(agent)
        this.quiet(`buttons-${agent}`, `sending the buttons through ${agent}'s bot failed: ${message(err)}`)
      }
    }
  }

  /**
   * Ends an open context without the human's press: unfinished work since the last save goes to
   * the board first, then the context is cleared, or the session stopped.
   */
  private async closeContext(agent: string, why: string, note: string, stop = false): Promise<void> {
    const { state } = this
    const open = state.openContexts[agent]
    if (!open) return
    if (!this.running.has(agent)) {
      delete state.openContexts[agent]
      await this.cleanAgentOutput(agent)
      if (open.asked) await this.note(agent, note)
      return
    }
    // prepare_clear asks for the same as a ticket_closed that hasn't gone out yet.
    state.outbox = state.outbox.filter((entry) => entry.agent !== agent || entry.event.type !== 'ticket_closed')
    // Without a turn since the save, there is nothing new to save, and no turn to wait for.
    const saved =
      open.savedAt !== null &&
      this.o.control!.activity(agent)?.at === open.savedAt &&
      !state.outbox.some((entry) => entry.agent === agent)
    if (!saved) this.prepareClear(agent, open.ticket, open.page, `${why}, so your context is cleared.`)
    this.requestClear(agent, why, {
      ...(saved ? { after: open.since } : {}),
      ...(open.asked ? { note } : {}),
      ...(stop ? { stop } : {}),
    })
  }

  /**
   * Events queued from now on wait until the clear is done. `after` is when a turn must have ended
   * at the earliest; now, when it isn't given.
   */
  private requestClear(
    agent: string,
    reason: string,
    options: { tell?: boolean; note?: string; stop?: boolean; after?: string } = {},
  ): void {
    const { tell, note, stop, after } = options
    const cleanOutput = this.state.openContexts[agent] !== undefined
    delete this.state.openContexts[agent]
    const existing = this.state.clears[agent]
    if (existing && existing.typedAt === null) {
      existing.holdFrom = this.state.nextId
      if (tell) existing.tell = true
      if (cleanOutput) existing.cleanOutput = true
      return
    }
    // A clear already typed is replaced; the folder it was to delete is deleted after the new one.
    const clean = cleanOutput || existing?.cleanOutput === true
    this.state.clears[agent] = {
      reason,
      requestedAt: after ?? this.now(),
      holdFrom: this.state.nextId,
      typedAt: null,
      tell: tell ?? false,
      ...(clean ? { cleanOutput: true } : {}),
      ...(note ? { note } : {}),
      ...(stop ? { stop } : {}),
    }
    this.o.log(`${agent}: context to be cleared (${reason})`)
  }

  /**
   * Deletes the untracked files in _bmad-output of the agent's own worktree, ~/pmj/agents/<name>
   * (D-155). There BMAD keeps a developer's build plans, which a launcher start would otherwise
   * count as local changes that keep the worktree off the latest master.
   */
  private async cleanAgentOutput(agent: string): Promise<void> {
    const worktree = join(this.o.agentsDir, agent)
    try {
      if (await this.o.git.cleanOutput(worktree)) this.o.log(`${agent}: deleted _bmad-output in ${worktree}`)
    } catch (err) {
      this.alert(`${agent}: _bmad-output in ${worktree} could not be deleted: ${message(err)}`)
    }
  }

  /** Types /clear into idle sessions that wait for one and checks that it took. True when one finished. */
  private async processClears(): Promise<boolean> {
    const control = this.o.control!
    const { state } = this
    const now = this.clock()
    let finished = false
    const outputs: string[] = []
    const done = (agent: string, line: string): void => {
      if (state.clears[agent]?.cleanOutput) outputs.push(agent)
      delete state.clears[agent]
      finished = true
      this.o.log(line)
    }
    for (const [agent, request] of Object.entries(state.clears)) {
      if (this.starting.has(agent)) continue
      if (!this.running.has(agent)) {
        done(agent, `${agent} isn't running, so its next session starts with a fresh context anyway`)
        await this.tellCleared(agent, request)
        continue
      }
      const activity = control.activity(agent)
      if (request.typedAt !== null) {
        const typedAt = Date.parse(request.typedAt)
        if (activity?.state === 'cleared' && activity.at >= typedAt) {
          done(agent, `${agent}: context cleared (${request.reason})`)
          await this.tellCleared(agent, request)
        } else if (now - typedAt > CLEAR_CONFIRM_MS) {
          done(agent, `${agent}: /clear not confirmed`)
          this.alert(
            `/clear was typed into ${agent}'s session (${request.reason}), but the session didn't confirm it within a minute. Check its window: launch.sh attach.`,
          )
          if (request.tell) {
            try {
              await this.o.telegram?.tell(agent, `The clear didn't take effect. Check ${this.display(agent)}'s window on the PC: launch.sh attach.`)
            } catch (err) {
              this.o.log(`telling the human through ${agent}'s bot failed: ${message(err)}`)
            }
          }
        }
        continue
      }
      // Events queued before the request go first, and the turn they start must have ended.
      if (state.outbox.some((entry) => entry.agent === agent && entry.id < request.holdFrom)) continue
      const since = Math.max(Date.parse(request.requestedAt), Date.parse(state.lastDelivered[agent] ?? '') || 0)
      if (activity?.state === 'cleared' && activity.at > since) {
        done(agent, `${agent}: context already cleared (${request.reason})`)
        await this.tellCleared(agent, request)
        continue
      }
      if (!this.turnEnded(agent, since)) continue
      if (request.stop && !state.outbox.some((entry) => entry.agent === agent)) {
        try {
          await control.stop(agent)
          this.running.delete(agent)
          done(agent, `${agent}: stopped (${request.reason})`)
          await this.tellCleared(agent, request)
        } catch (err) {
          this.quiet(`stop-${agent}`, `stopping ${agent} failed: ${message(err)}`)
        }
        continue
      }
      try {
        await control.clear(agent)
        request.typedAt = this.now()
        this.o.log(`${agent}: typed /clear (${request.reason})`)
      } catch (err) {
        this.quiet(`clear-${agent}`, `typing /clear into ${agent} failed: ${message(err)}`)
      }
    }
    // Before the events held for the clear go out, so a new ticket's plan is never deleted.
    for (const agent of outputs) await this.cleanAgentOutput(agent)
    return finished
  }

  /**
   * Whether the agent is idle and a turn ended after `since`, or none started for so long that
   * none will come.
   */
  private turnEnded(agent: string, since: number): boolean {
    const now = this.clock()
    const activity = this.o.control!.activity(agent)
    if (activity === null) return now - since >= CLEAR_NO_TURN_MS
    if (activity.state === 'busy' || now - activity.at < CLEAR_QUIET_MS) return false
    return activity.at > since || now - since >= CLEAR_NO_TURN_MS
  }

  /**
   * Tells the human, through the agent's own bot, that the clear they asked for is done, or sends
   * the note of a clear they didn't ask for. Both take the buttons away.
   */
  private async tellCleared(agent: string, request: ClearRequest): Promise<void> {
    if (!request.tell) {
      if (request.note) await this.note(agent, request.note)
      return
    }
    try {
      await this.o.telegram?.tell(agent, `Context cleared. ${this.display(agent)} starts fresh from your next message.`, { buttons: [] })
    } catch (err) {
      this.o.log(`telling the human through ${agent}'s bot failed: ${message(err)}`)
    }
  }

  /** Tells the human without a sound why the buttons are gone, and takes them away. */
  private async note(agent: string, text: string): Promise<void> {
    try {
      await this.o.telegram?.tell(agent, text, { buttons: [], silent: true })
    } catch (err) {
      this.o.log(`telling the human through ${agent}'s bot failed: ${message(err)}`)
    }
  }

  private idleLimit(): number {
    return this.o.idleStopMs ?? 60 * 60_000
  }

  /** After how many minutes idle an agent is stopped; null when it never is. */
  private idleMinutes(): number | null {
    return this.idleLimit() > 0 ? Math.round(this.idleLimit() / 60_000) : null
  }

  /**
   * Stops agents idle for idleStopMs. Never a ticket's owner, or an agent with work waiting. An
   * agent whose context is open after a ticket first saves what the conversation left unfinished.
   */
  private async stopIdle(): Promise<void> {
    const control = this.o.control!
    const limit = this.idleLimit()
    if (limit <= 0) return
    const owners = new Set(Object.values(this.state.assignments).map((a) => a.agent))
    const now = this.clock()
    for (const agent of [...this.running]) {
      if (!this.managed(agent) || owners.has(agent) || this.starting.has(agent) || this.state.clears[agent]) continue
      if (this.state.outbox.some((entry) => entry.agent === agent)) continue
      const activity = control.activity(agent)
      if (!activity || activity.state === 'busy') continue
      const since = Math.max(activity.at, Date.parse(this.state.lastDelivered[agent] ?? '') || 0)
      if (now - since < limit) continue
      if (this.state.openContexts[agent]) {
        const minutes = Math.round((now - since) / 60_000)
        await this.closeContext(
          agent,
          `you were idle for ${minutes} minutes`,
          `${this.display(agent)} was idle for ${minutes} minutes and stopped. Its next conversation starts with a fresh context.`,
          true,
        )
        continue
      }
      try {
        await control.stop(agent)
        this.running.delete(agent)
        this.o.log(`${agent}: stopped after ${Math.round((now - since) / 60_000)} minutes idle`)
      } catch (err) {
        this.quiet(`stop-${agent}`, `stopping ${agent} failed: ${message(err)}`)
      }
    }
  }

  /**
   * Looks at stopped agents' bots. A message from the human starts the agent, whose Telegram
   * plugin then receives it. /clear or a button alone needs no session: it is answered and dropped.
   */
  private async wake(): Promise<void> {
    const telegram = this.o.telegram
    if (!telegram || !this.o.agents) return
    for (const agent of Object.keys(this.o.agents)) {
      if (!this.managed(agent) || this.running.has(agent) || this.starting.has(agent)) continue
      try {
        const pending = await telegram.pending(agent)
        if (!pending) continue
        if (pending.fromHuman === 0) {
          // Only strangers wrote; the agent's plugin would drop these too.
          await telegram.confirm(agent, pending.lastId)
          continue
        }
        if (pending.onlyContext) {
          await telegram.confirm(agent, pending.lastId)
          await telegram.tell(agent, `${this.display(agent)} isn't running, so its next conversation starts with a fresh context anyway.`, {
            buttons: [],
          })
          continue
        }
        if (this.wakeTold.get(agent) !== pending.lastId) {
          this.wakeTold.set(agent, pending.lastId)
          await telegram.tell(agent, `Starting ${this.display(agent)}. It answers in a minute or so.`)
        }
      } catch (err) {
        this.quiet(`telegram-${agent}`, `reading ${agent}'s Telegram bot failed: ${message(err)}`)
        continue
      }
      this.ensureStarted(agent, 'its human wrote to it in Telegram', true)
    }
  }

  /** Starts a stopped agent in the background, at most once every START_RETRY_MS. */
  private ensureStarted(agent: string, why: string, fromTelegram = false): void {
    const control = this.o.control
    if (!control || !this.managed(agent) || this.running.has(agent) || this.starting.has(agent)) return
    const last = this.lastStartTry.get(agent)
    if (last !== undefined && this.clock() - last < START_RETRY_MS) return
    this.lastStartTry.set(agent, this.clock())
    this.starting.add(agent)
    this.o.log(`starting ${agent}: ${why}`)
    const job = this.startChain.then(async () => {
      let failure: string | null = null
      try {
        const output = await control.start(agent)
        if (!(await control.running()).has(agent)) {
          failure = output.split('\n').filter((line) => line.startsWith(`${agent}:`)).join(' ') || 'launch.sh did not start it'
        }
      } catch (err) {
        failure = message(err)
      }
      await this.serialize(async () => {
        this.starting.delete(agent)
        if (failure === null) {
          this.running.add(agent)
          this.startFailed.delete(agent)
          this.o.log(`${agent}: started`)
          return
        }
        this.o.log(`${agent}: start failed: ${failure}`)
        if (!this.startFailed.has(agent)) {
          this.startFailed.add(agent)
          if (agent !== this.o.lead) this.alert(`${agent} could not be started: ${failure}. Run launch.sh status on the PC.`)
        }
        if (fromTelegram) {
          try {
            await this.o.telegram?.tell(agent, `${this.display(agent)} could not start. Run launch.sh status on the PC.`)
          } catch (err) {
            this.o.log(`telling the human through ${agent}'s bot failed: ${message(err)}`)
          }
        }
        this.o.save(this.state)
      })
    })
    this.startChain = job.catch(() => undefined)
    const tracked: Promise<unknown> = job
      .catch((err) => this.o.log(`starting ${agent} failed: ${message(err)}`))
      .finally(() => this.inflight.delete(tracked))
    this.inflight.add(tracked)
  }

  // ---- Events ----

  private send(agent: string, event: AgentEvent): number {
    const id = this.state.nextId++
    this.state.outbox.push({ id, agent, event, attempts: 0, queuedAt: this.now() })
    return id
  }

  private alert(text: string): void {
    this.o.log(`alert: ${text}`)
    this.send(this.o.lead, { type: 'alert', text })
  }

  /**
   * Delivers queued events in order. An agent that can't be reached keeps its events, in order,
   * and is started when it isn't running. Events queued after a clear was asked for wait for it.
   */
  private async flush(onlyAgent?: string): Promise<void> {
    const stuck = new Set<string>()
    const remaining = []
    for (const entry of this.state.outbox) {
      const clear = this.state.clears[entry.agent]
      const held = (clear !== undefined && entry.id >= clear.holdFrom) || this.starting.has(entry.agent)
      if ((onlyAgent && entry.agent !== onlyAgent) || stuck.has(entry.agent) || held) {
        if (held) stuck.add(entry.agent)
        remaining.push(entry)
        continue
      }
      const result = await this.o.transport.deliver(entry.agent, entry.event)
      if (result === 'delivered') {
        this.state.lastDelivered[entry.agent] = this.now()
        this.o.log(`sent ${entry.event.type}${entry.event.ticket ? ` ${entry.event.ticket}` : ''} to ${entry.agent}`)
        continue
      }
      if (result === 'rejected') {
        this.o.log(`${entry.agent} rejected ${entry.event.type}; dropped it`)
        continue
      }
      entry.attempts++
      const line = `${entry.agent} is not reachable (${entry.attempts} tries); ${entry.event.type} waits`
      if (entry.attempts === 1) this.o.log(line)
      else this.quiet(`unreachable-${entry.agent}`, line)
      stuck.add(entry.agent)
      remaining.push(entry)
      if (!this.running.has(entry.agent)) this.ensureStarted(entry.agent, `${entry.event.type} waits for it`)
    }
    this.state.outbox = remaining
  }
}

export function feedbackText(ticket: string, pr: number, items: Feedback[]): string {
  let text = `${ticket}: new feedback from your human on PR #${pr}. Follow pmj-ticket-workflow for pr_comment.\n`
  for (const item of items) {
    const kind = item.key.startsWith('rc') ? 'review comment' : item.key.startsWith('r') ? `review (${item.state ?? ''})` : 'comment'
    const body = item.body.length > MAX_ITEM_TEXT ? `${item.body.slice(0, MAX_ITEM_TEXT)} [cut]` : item.body
    const part = `\n${item.author}, ${kind}, ${item.url}\n${body}\n`
    if (text.length + part.length > MAX_EVENT_TEXT) {
      text += '\n[more feedback on the PR]\n'
      break
    }
    text += part
  }
  return text
}

/** Delivers events to an agent's pmj-events channel on 127.0.0.1. */
export function httpTransport(ports: Map<string, number>, secret: string, fetchImpl: typeof fetch = fetch): Transport {
  return {
    async deliver(agent, event) {
      const port = ports.get(agent)
      if (port === undefined) return 'rejected'
      try {
        const response = await fetchImpl(`http://127.0.0.1:${port}/event`, {
          method: 'POST',
          headers: { 'content-type': 'application/json', 'x-pmj-secret': secret },
          body: JSON.stringify(event),
          signal: AbortSignal.timeout(5_000),
        })
        if (response.ok) return 'delivered'
        return response.status === 400 || response.status === 413 ? 'rejected' : 'failed'
      } catch {
        return 'failed'
      }
    },
    async isUp(agent) {
      const port = ports.get(agent)
      if (port === undefined) return false
      try {
        const response = await fetchImpl(`http://127.0.0.1:${port}/health`, { signal: AbortSignal.timeout(2_000) })
        return response.ok
      } catch {
        return false
      }
    },
  }
}
