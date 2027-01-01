// Pure logic of the pmj-events channel: request checks, event parsing, meta filtering
// and agent-to-agent messages. No I/O except sendAgentMessage's fetch.

import { createHash, timingSafeEqual } from 'node:crypto'

/** Claude Code drops meta keys that aren't identifiers, so we filter them first. */
export const META_KEY = /^[A-Za-z0-9_]+$/
/** Same rule as ops/agents/lib/roster.py. */
export const AGENT_NAME = /^[a-z0-9][a-z0-9-]{0,31}$/
const EVENT_TYPE = /^[a-z][a-z0-9_]{0,31}$/
const TICKET = /^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$/
/** Attributes Claude Code sets itself; an event must not be able to spoof them. */
const RESERVED_META = new Set(['source'])

export const MAX_BODY_BYTES = 64 * 1024
export const MAX_TEXT_CHARS = 16 * 1024
const MAX_META_VALUE_CHARS = 512

export type Refusal = { status: number; reason: string }

export type ChannelEvent = {
  type: string
  ticket?: string
  pr?: string
  text: string
  meta?: Record<string, unknown>
}

export type ChannelNotification = {
  method: 'notifications/claude/channel'
  params: { content: string; meta: Record<string, string> }
}

export type AgentMessage = { from: string; to: string; text: string }

export class EventError extends Error {}

export function isLocalHost(host: string | null): boolean {
  return /^(localhost|127\.0\.0\.1)(:\d+)?$/i.test(host ?? '')
}

/** Constant-time comparison. Hashing first makes both sides the same length. */
export function secretMatches(given: string | null, expected: string): boolean {
  if (!expected || given === null) return false
  const a = createHash('sha256').update(given).digest()
  const b = createHash('sha256').update(expected).digest()
  return timingSafeEqual(a, b)
}

/**
 * Every request must have a local Host and no Origin header: a web page on this machine
 * can reach the port, browsers add Origin, and DNS rebinding leaves a non-local Host.
 * Everything except GET /health also needs the shared secret.
 */
export function checkRequest(headers: Headers, secret: string, needsSecret: boolean): Refusal | null {
  if (!isLocalHost(headers.get('host')) || headers.has('origin')) {
    return { status: 403, reason: 'forbidden' }
  }
  if (needsSecret && !secretMatches(headers.get('x-pmj-secret'), secret)) {
    return { status: 403, reason: 'forbidden' }
  }
  return null
}

/** Keeps identifier keys with short string or number values; drops everything else. */
export function filterMeta(meta: Record<string, unknown>): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [key, value] of Object.entries(meta)) {
    if (!META_KEY.test(key) || RESERVED_META.has(key)) continue
    if (typeof value !== 'string' && typeof value !== 'number') continue
    const text = String(value)
    if (text.length === 0 || text.length > MAX_META_VALUE_CHARS || /[\r\n]/.test(text)) continue
    out[key] = text
  }
  return out
}

function optionalString(value: unknown, name: string, pattern: RegExp): string | undefined {
  if (value === undefined || value === null || value === '') return undefined
  if (typeof value !== 'string' || !pattern.test(value)) throw new EventError(`invalid ${name}`)
  return value
}

/** Validates a POST /event body: {type, ticket?, pr?, text, meta?}. */
export function parseEvent(raw: unknown): ChannelEvent {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    throw new EventError('body must be a JSON object')
  }
  const body = raw as Record<string, unknown>
  if (typeof body.type !== 'string' || !EVENT_TYPE.test(body.type)) throw new EventError('invalid type')
  if (typeof body.text !== 'string' || body.text.trim() === '') throw new EventError('text is required')
  if (body.text.length > MAX_TEXT_CHARS) throw new EventError('text is too long')
  const ticket = optionalString(body.ticket, 'ticket', TICKET)
  const pr = optionalString(
    typeof body.pr === 'number' ? String(body.pr) : body.pr,
    'pr',
    /^[0-9]{1,10}$|^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/pull\/[0-9]{1,10}$/,
  )
  let meta: Record<string, unknown> | undefined
  if (body.meta !== undefined) {
    if (typeof body.meta !== 'object' || body.meta === null || Array.isArray(body.meta)) {
      throw new EventError('meta must be an object')
    }
    meta = body.meta as Record<string, unknown>
  }
  return { type: body.type, ticket, pr, text: body.text, meta }
}

/** type, ticket and pr always win over keys of the same name in meta. */
export function toNotification(event: ChannelEvent): ChannelNotification {
  const meta = filterMeta({ ...(event.meta ?? {}), type: event.type, ticket: event.ticket, pr: event.pr })
  return { method: 'notifications/claude/channel', params: { content: event.text, meta } }
}

/** The sender is this session's own agent name, never a value from the tool call. */
export function buildAgentMessage(from: string, args: unknown): AgentMessage {
  const input = (typeof args === 'object' && args !== null ? args : {}) as Record<string, unknown>
  if (typeof input.to !== 'string' || !AGENT_NAME.test(input.to)) {
    throw new EventError('to must be an agent name from the roster, for example "sofia"')
  }
  if (input.to === from) throw new EventError('an agent cannot message itself')
  if (typeof input.text !== 'string' || input.text.trim() === '') throw new EventError('text is required')
  if (input.text.length > MAX_TEXT_CHARS) throw new EventError('text is too long')
  return { from, to: input.to, text: input.text }
}

/** POSTs the message to the dispatcher, which routes it to the target agent's channel. */
export async function sendAgentMessage(
  url: string,
  secret: string,
  message: AgentMessage,
  fetchImpl: typeof fetch = fetch,
): Promise<void> {
  await postToDispatcher(url, secret, message, fetchImpl)
}

/** Another path on the dispatcher, such as /backlog, from PMJ_DISPATCHER_URL (…/agent-message). */
export function dispatcherEndpoint(dispatcherUrl: string, path: string): string {
  return new URL(path, dispatcherUrl).toString()
}

/** POSTs a JSON body to the dispatcher and resolves with its answer's text. */
export async function postToDispatcher(
  url: string,
  secret: string,
  body: object,
  fetchImpl: typeof fetch = fetch,
): Promise<string> {
  const response = await fetchImpl(url, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-pmj-secret': secret },
    body: JSON.stringify(body),
  })
  const text = await response.text()
  if (!response.ok) throw new EventError(`the dispatcher refused it (${response.status}): ${text}`)
  return text
}

export const MAX_TITLE_CHARS = 200

/** Validates add_backlog's arguments. */
export function buildBacklog(from: string, args: unknown): { from: string; title: string; text: string; estimatedMinutes: number } {
  const input = (typeof args === 'object' && args !== null ? args : {}) as Record<string, unknown>
  const title = typeof input.title === 'string' ? input.title.trim() : ''
  if (title === '') throw new EventError('title is required')
  if (title.length > MAX_TITLE_CHARS || /[\r\n]/.test(title)) {
    throw new EventError(`title must be one line of at most ${MAX_TITLE_CHARS} characters`)
  }
  if (typeof input.text !== 'string' || input.text.trim() === '') throw new EventError('text is required')
  if (input.text.length > MAX_TEXT_CHARS) throw new EventError('text is too long')
  if (!isMinutes(input.estimated_minutes)) throw new EventError('estimated_minutes must be a whole number of at least 1')
  return { from, title, text: input.text, estimatedMinutes: input.estimated_minutes }
}

/** A ticket's estimated time: whole minutes, at least 1. */
export function isMinutes(value: unknown): value is number {
  return Number.isSafeInteger(value) && (value as number) >= 1
}

export const MAX_DECISION_CHARS = 1000

/** Validates propose_decision's arguments. */
export function buildDecision(
  from: string,
  args: unknown,
): { from: string; kind: 'decision' | 'question'; title: string; text: string } {
  const input = (typeof args === 'object' && args !== null ? args : {}) as Record<string, unknown>
  const kind = input.kind ?? 'decision'
  if (kind !== 'decision' && kind !== 'question') throw new EventError('kind must be decision or question')
  const title = typeof input.decision === 'string' ? input.decision.trim() : ''
  if (title === '') throw new EventError('decision is required')
  if (title.length > MAX_DECISION_CHARS || /[\r\n]/.test(title)) {
    throw new EventError(`decision must be one line of at most ${MAX_DECISION_CHARS} characters`)
  }
  if (input.context !== undefined && typeof input.context !== 'string') throw new EventError('context must be a string')
  const text = typeof input.context === 'string' ? input.context.trim() : ''
  if (text.length > MAX_TEXT_CHARS) throw new EventError('context is too long')
  return { from, kind, title, text }
}

/** The dispatcher URL must stay on this machine, because the secret goes with every call. */
export function isLocalUrl(url: string): boolean {
  try {
    const parsed = new URL(url)
    return parsed.protocol === 'http:' && (parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost')
  } catch {
    return false
  }
}
