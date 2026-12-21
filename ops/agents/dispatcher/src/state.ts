// The dispatcher's memory between polls, in ~/.local/state/pmj-agents/state.json.
// Writes go to a temporary file that is renamed over the old one, so a crash never leaves half a file.

import { chmodSync, mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import { dirname } from 'node:path'
import type { Assignment } from './rules.ts'

export type AgentEvent = {
  type: string
  ticket?: string
  pr?: string
  text: string
  meta?: Record<string, string>
}

export type OutboxEntry = { id: number; agent: string; event: AgentEvent; attempts: number; queuedAt: string }
export type QueueEntry = { page: string; since: string; blocker: string | null }

/** A /clear the dispatcher types into an agent's session once the session is idle. */
export type ClearRequest = {
  reason: string
  requestedAt: string
  /** Events from this outbox id on wait until the clear is done; earlier ones are delivered first. */
  holdFrom: number
  /** When /clear was typed; null until then. */
  typedAt: string | null
  /** Tell the human through the agent's bot once the clear is done (they sent /clear). */
  tell?: boolean
  /** Delete _bmad-output in the agent's own worktree once the clear is done: its ticket is Done or Dropped. */
  cleanOutput?: boolean
}

export type State = {
  version: 1
  /** false until the first poll has recorded the board as it was. */
  seeded: boolean
  /** Notion page id -> the status seen at the last poll. */
  statuses: Record<string, string | null>
  /** Approved tickets waiting to start, oldest first. */
  queue: QueueEntry[]
  /** Notion page id -> the developer slot working on it. */
  assignments: Record<string, Assignment>
  /** Notion page id -> GitHub feedback already sent to the owner. */
  seenFeedback: Record<string, string[]>
  /** Events not yet delivered, oldest first. */
  outbox: OutboxEntry[]
  nextId: number
  /** Notion page id -> agents that exchanged messages with the ticket's developer while it ran. */
  involved: Record<string, string[]>
  /** Agent -> a pending /clear. */
  clears: Record<string, ClearRequest>
  /** Agent -> when an event was last delivered to it. */
  lastDelivered: Record<string, string>
  /** false until the first Decisions poll has recorded the rows as they were. */
  decisionsSeeded: boolean
  /** Decisions page id -> the Status seen at the last poll. */
  decisionStatuses: Record<string, string | null>
}

export class StateError extends Error {}

export function emptyState(): State {
  return {
    version: 1,
    seeded: false,
    statuses: {},
    queue: [],
    assignments: {},
    seenFeedback: {},
    outbox: [],
    nextId: 1,
    involved: {},
    clears: {},
    lastDelivered: {},
    decisionsSeeded: false,
    decisionStatuses: {},
  }
}

export function loadState(path: string): State {
  let text: string
  try {
    text = readFileSync(path, 'utf8')
  } catch (err) {
    if ((err as NodeJS.ErrnoException).code === 'ENOENT') return emptyState()
    throw new StateError(`cannot read ${path}: ${(err as Error).message}`)
  }
  let data: unknown
  try {
    data = JSON.parse(text)
  } catch {
    throw new StateError(`${path} is not valid JSON; move it away to start from an empty state`)
  }
  if (typeof data !== 'object' || data === null || (data as State).version !== 1) {
    throw new StateError(`${path} is not a version 1 state file`)
  }
  return { ...emptyState(), ...(data as State) }
}

export function saveState(path: string, state: State): void {
  mkdirSync(dirname(path), { recursive: true, mode: 0o700 })
  const temporary = `${path}.${process.pid}.tmp`
  writeFileSync(temporary, JSON.stringify(state, null, 2) + '\n', { mode: 0o600 })
  chmodSync(temporary, 0o600)
  renameSync(temporary, path)
}
