// One poll ("tick"): read the board, act on the human's status changes, start queued tickets,
// read the agents' PRs, then deliver events. All state changes happen inside `serialize`.

import { join } from 'node:path'
import type { Feedback, PullRequest } from './github.ts'
import { humanFeedback } from './github.ts'
import { ACTIVE, branchFor, checkStart, decide, ticketRef, type Action, type Editor, type Ticket } from './rules.ts'
import type { AgentEvent, State } from './state.ts'
import type { TicketPage } from './notion.ts'

const MAX_EVENT_TEXT = 15_000
const MAX_ITEM_TEXT = 2_000

export type NotionPort = {
  tickets(dataSource: string): Promise<TicketPage[]>
  editorOf(userId: string | null): Promise<Editor>
  setStatus(pageId: string, status: string): Promise<void>
  comment(pageId: string, text: string): Promise<void>
}
export type GitHubPort = {
  login(): Promise<string>
  pullForBranch(branch: string): Promise<PullRequest | null>
  feedback(pr: number): Promise<Feedback[]>
}
export type GitPort = {
  prepareWorktree(branch: string, base: string, path: string): Promise<void>
  removeWorktree(path: string): Promise<void>
}
export type Delivery = 'delivered' | 'failed' | 'rejected'
export type Transport = {
  deliver(agent: string, event: AgentEvent): Promise<Delivery>
  isUp(agent: string): Promise<boolean>
}

export type DispatcherOptions = {
  dataSource: string
  developers: string[]
  productOwner: string
  lead: string
  plans: Record<string, string>
  slotsDir: string
  humanGithubLogins: string[]
  notion: NotionPort
  github: GitHubPort
  git: GitPort
  transport: Transport
  state: State
  save: (state: State) => void
  log: (line: string) => void
  now?: () => Date
}

function message(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

export class Dispatcher {
  readonly state: State
  private tickets = new Map<string, Ticket>()
  private lock: Promise<unknown> = Promise.resolve()
  lastTick: string | null = null

  constructor(private readonly o: DispatcherOptions) {
    this.state = o.state
  }

  private now(): string {
    return (this.o.now ?? (() => new Date()))().toISOString()
  }

  /** Runs `fn` after every earlier call has finished, so ticks and messages never interleave. */
  serialize<T>(fn: () => Promise<T>): Promise<T> {
    const run = this.lock.then(fn, fn)
    this.lock = run.catch(() => undefined)
    return run
  }

  tick(): Promise<void> {
    return this.serialize(async () => {
      let boardRead = false
      try {
        await this.pollNotion()
        boardRead = true
      } catch (err) {
        this.o.log(`Notion poll failed: ${message(err)}`)
      }
      if (boardRead) {
        try {
          await this.startQueued()
        } catch (err) {
          this.o.log(`starting queued tickets failed: ${message(err)}`)
        }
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
      const id = this.send(to, { type: 'agent_message', text, meta: { from } })
      await this.flush(to)
      this.o.save(this.state)
      return this.state.outbox.some((entry) => entry.id === id) ? 'queued' : 'delivered'
    })
  }

  // ---- Notion ----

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
    }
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
          await this.o.git.removeWorktree(assignment.worktree)
        } catch (err) {
          this.alert(`${ref} is ${ticket.status}, but its worktree ${assignment.worktree} could not be removed: ${message(err)}`)
        }
        delete state.assignments[ticket.id]
        delete state.seenFeedback[ticket.id]
        this.o.log(`${ref}: ${assignment.agent} is free again`)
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
    const idle = this.o.developers.filter((name) => !busy.has(name))
    const free: string[] = []
    for (const name of idle) if (await this.o.transport.isUp(name)) free.push(name)
    // A slot that is idle but not running makes "busy" the wrong reason to give.
    const noSlot = free.length < idle.length ? 'no free developer slot is running' : 'every developer slot is busy'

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

  private async pollGitHub(): Promise<void> {
    const { state } = this
    for (const [page, assignment] of Object.entries(state.assignments)) {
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
      const seen = new Set(state.seenFeedback[page] ?? [])
      const fresh = humanFeedback(await this.o.github.feedback(pr.number), await this.o.github.login(), this.o.humanGithubLogins).filter(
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

  /** Delivers queued events in order. An agent that can't be reached keeps its events, in order. */
  private async flush(onlyAgent?: string): Promise<void> {
    const stuck = new Set<string>()
    const remaining = []
    for (const entry of this.state.outbox) {
      if ((onlyAgent && entry.agent !== onlyAgent) || stuck.has(entry.agent)) {
        remaining.push(entry)
        continue
      }
      const result = await this.o.transport.deliver(entry.agent, entry.event)
      if (result === 'delivered') {
        this.o.log(`sent ${entry.event.type}${entry.event.ticket ? ` ${entry.event.ticket}` : ''} to ${entry.agent}`)
        continue
      }
      if (result === 'rejected') {
        this.o.log(`${entry.agent} rejected ${entry.event.type}; dropped it`)
        continue
      }
      entry.attempts++
      if (entry.attempts === 1 || entry.attempts % 10 === 0) {
        this.o.log(`${entry.agent} is not reachable (${entry.attempts} tries); ${entry.event.type} waits`)
      }
      stuck.add(entry.agent)
      remaining.push(entry)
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
