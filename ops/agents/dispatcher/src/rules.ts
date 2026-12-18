// The dispatcher's rules as pure functions: no I/O, so every rule has a unit test.

export const HUMAN_ONLY = new Set(['Approved', 'Changes Requested', 'Not Approved After PR'])
/** A ticket in one of these is running: its Touches block overlapping tickets. */
export const ACTIVE = new Set(['In Progress', 'In Review (PR)', 'Not Approved After PR'])

export type Ticket = {
  id: string // Notion page id
  number: number | null // Ticket ID, PMJ-<number>
  name: string
  origin: string | null
  status: string | null
  plan: string | null
  touches: string[]
  dependsOn: string[] // page ids
  /** Notion returns at most 25 relations in a query; true when there are more. */
  dependsOnMore?: boolean
  prLink: string | null
}

/** A ticket handed to a developer slot. Kept until the ticket is Done or Dropped. */
export type Assignment = {
  ticket: string // PMJ-<n>
  agent: string
  branch: string
  base: string
  worktree: string
  pr: number | null
  /** One-time notices already sent for this ticket, such as "merged". */
  notified: string[]
}

export type Editor = 'human' | 'integration' | 'other'

export function ticketRef(ticket: Ticket): string {
  return ticket.number === null ? ticket.id : `PMJ-${ticket.number}`
}

/** Lowercase, no leading "./" or trailing "/", single slashes. */
export function normalizePath(path: string): string {
  return path
    .trim()
    .replace(/\\/g, '/')
    .replace(/\/{2,}/g, '/')
    .replace(/^(\.\/)+/, '')
    .replace(/\/+$/, '')
    .toLowerCase()
}

/** Two Touches lists overlap when a path equals the other or one is a folder of the other. */
export function touchesOverlap(a: string[], b: string[]): string | null {
  for (const rawA of a) {
    const pa = normalizePath(rawA)
    if (!pa) continue
    for (const rawB of b) {
      const pb = normalizePath(rawB)
      if (!pb) continue
      if (pa === pb || pa.startsWith(pb + '/') || pb.startsWith(pa + '/')) return pa.length <= pb.length ? pa : pb
    }
  }
  return null
}

/** Touches is one path per line; blank lines and list markers are ignored. */
export function parseTouches(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((line) => line.replace(/^\s*[-*•]\s*/, '').replace(/`/g, '').trim())
    .filter((line) => line.length > 0)
}

/** "T03 Hero section!" -> "hero-section". Never empty, at most 40 characters. */
export function slugify(name: string): string {
  const slug = name
    .replace(/^T\d+\s+/i, '')
    .toLowerCase()
    .normalize('NFKD')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 40)
    .replace(/-+$/g, '')
  return slug || 'ticket'
}

export function branchFor(ticket: Ticket): string {
  return `agent/pmj-${ticket.number}-${slugify(ticket.name)}`
}

export type StartCheck =
  | { ok: true; agent: string; base: string }
  | { ok: false; blocker: string }

/**
 * Whether an Approved ticket may start now, and on which developer slot and base branch.
 * `running` lists tickets that hold Touches: active ones and ones already handed to a slot.
 */
export function checkStart(
  ticket: Ticket,
  tickets: Map<string, Ticket>,
  running: Ticket[],
  freeSlots: string[],
  plans: Record<string, string>,
  noSlot = 'every developer slot is busy',
): StartCheck {
  if (ticket.number === null) return { ok: false, blocker: 'the ticket has no Ticket ID' }
  if (!ticket.plan) return { ok: false, blocker: 'the ticket has no Plan' }
  const base = plans[ticket.plan]
  if (!base) return { ok: false, blocker: `plan ${ticket.plan} has no release branch in ops/agents/agents.toml [plans]` }
  if (ticket.touches.length === 0) return { ok: false, blocker: 'the ticket has no Touches' }

  if (ticket.dependsOnMore) return { ok: false, blocker: 'it has more than 25 Depends on, which the dispatcher cannot check' }
  for (const dep of ticket.dependsOn) {
    const other = tickets.get(dep)
    if (!other) return { ok: false, blocker: `a ticket it depends on (${dep}) isn't in the Tickets database` }
    if (other.status !== 'Done') {
      return { ok: false, blocker: `it depends on ${ticketRef(other)}, which is ${other.status ?? 'without a status'}, not Done` }
    }
  }
  for (const other of running) {
    if (other.id === ticket.id) continue
    const overlap = touchesOverlap(ticket.touches, other.touches)
    if (overlap) return { ok: false, blocker: `its Touches overlap ${ticketRef(other)} (${overlap}), which is running` }
  }
  const agent = freeSlots[0]
  if (!agent) return { ok: false, blocker: noSlot }
  return { ok: true, agent, base }
}

export type StatusChange = { ticket: Ticket; from: string | null; to: string | null; editor: Editor }

export type Action =
  | { kind: 'queue' }
  | { kind: 'unqueue' }
  | { kind: 'send'; to: 'owner' | 'po'; type: 'changes_requested' | 'pr_not_approved' | 'ticket_dropped' }
  | { kind: 'revert'; to: string }
  | { kind: 'release' }
  | { kind: 'alert'; text: string }

/** What to do about one status change of a ticket. Human tickets never get actions. */
export function decide(change: StatusChange, assigned: boolean): Action[] {
  const { ticket, from, to, editor } = change
  if (ticket.origin !== 'Agent' || from === to) return []
  const ref = ticketRef(ticket)
  const actions: Action[] = []

  if (to !== null && HUMAN_ONLY.has(to) && editor !== 'human') {
    const who = editor === 'integration' ? 'an agent' : 'someone other than the human'
    if (from === null) {
      // A new page has no earlier status to go back to: alert only. Nothing starts.
      return [{ kind: 'alert', text: `${ref} was created as ${to} by ${who}. The dispatcher won't act on it; set its status yourself.` }]
    }
    return [
      { kind: 'revert', to: from },
      { kind: 'alert', text: `${ref} was set to ${to} by ${who}. The dispatcher set it back to ${from}.` },
    ]
  }
  if (from === 'Approved') actions.push({ kind: 'unqueue' })

  if (editor === 'human') {
    if (to === 'Approved') actions.push({ kind: 'queue' })
    if (to === 'Changes Requested') actions.push({ kind: 'send', to: 'po', type: 'changes_requested' })
    if (to === 'Not Approved After PR') {
      actions.push(
        assigned
          ? { kind: 'send', to: 'owner', type: 'pr_not_approved' }
          : { kind: 'alert', text: `${ref} is Not Approved After PR, but no developer slot owns it.` },
      )
    }
  }
  if (assigned && to === 'Dropped') actions.push({ kind: 'send', to: 'owner', type: 'ticket_dropped' })
  if (assigned && (to === 'Done' || to === 'Dropped')) actions.push({ kind: 'release' })
  return actions
}

// ---- Decisions database (D-140) ----

/** Decision statuses only the human sets. Anyone may add a row as Open or Proposed. */
export const DECISION_HUMAN_ONLY = new Set(['Decided', 'Rejected', 'Superseded'])

export type DecisionChange = { from: string | null; to: string | null; editor: Editor }

/**
 * The status to put a decision back to when someone other than the human set Decided, Rejected
 * or Superseded; null when the change stands. A new row gets Proposed.
 */
export function decisionRevert(change: DecisionChange): string | null {
  const { from, to, editor } = change
  if (from === to || to === null || !DECISION_HUMAN_ONLY.has(to) || editor === 'human') return null
  return from ?? 'Proposed'
}
