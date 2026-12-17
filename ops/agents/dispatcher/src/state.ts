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
}

export class StateError extends Error {}

export function emptyState(): State {
  return { version: 1, seeded: false, statuses: {}, queue: [], assignments: {}, seenFeedback: {}, outbox: [], nextId: 1 }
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
