// The dispatcher's HTTP side on 127.0.0.1. Agents' channels POST here: messages for other agents
// (/agent-message), a request to clear the agent's own context (/clear-request) or to keep it
// after a ticket (/keep-request), unfinished work to keep as a Draft ticket (/backlog) and a
// decision or open question for Decisions (/decision).

import { AGENT_NAME, checkRequest, isMinutes, MAX_BODY_BYTES, MAX_TEXT_CHARS } from '../../channel/src/core.ts'

export const MAX_TITLE_CHARS = 200
/** A decision is one line in the Decisions database's title. */
export const MAX_DECISION_CHARS = 1000

export type DecisionKind = 'decision' | 'question'

export type HandlerOptions = {
  secret: string
  agents: Set<string>
  agentMessage: (from: string, to: string, text: string) => Promise<'delivered' | 'queued'>
  clearRequest: (agent: string) => Promise<'accepted' | 'unavailable'>
  keepRequest: (agent: string) => Promise<'kept' | 'clearing' | 'unavailable'>
  addBacklog: (from: string, title: string, text: string, estimatedMinutes: number | null) => Promise<string>
  proposeDecision: (from: string, kind: DecisionKind, title: string, text: string) => Promise<string>
}

export class MessageError extends Error {}

const PATHS = ['/agent-message', '/clear-request', '/keep-request', '/backlog', '/decision']
const NOT_MANAGED = 'the dispatcher does not run agent sessions (PMJ_MANAGE_AGENTS=0)'

function objectBody(raw: unknown): Record<string, unknown> {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) throw new MessageError('body must be a JSON object')
  return raw as Record<string, unknown>
}

function rosterAgent(body: Record<string, unknown>, key: string, agents: Set<string>): string {
  const value = body[key]
  if (typeof value !== 'string' || !AGENT_NAME.test(value) || !agents.has(value)) {
    throw new MessageError(`${key} must be an agent in the roster`)
  }
  return value
}

/** The body of /clear-request and /keep-request: only the agent whose context it is. */
export function parseContextRequest(raw: unknown, agents: Set<string>): { from: string } {
  return { from: rosterAgent(objectBody(raw), 'from', agents) }
}

/** estimatedMinutes is null when it is missing: a session started before the field existed sends none. */
export function parseBacklog(
  raw: unknown,
  agents: Set<string>,
): { from: string; title: string; text: string; estimatedMinutes: number | null } {
  const body = objectBody(raw)
  const from = rosterAgent(body, 'from', agents)
  const title = typeof body.title === 'string' ? body.title.trim() : ''
  if (title === '') throw new MessageError('title is required')
  if (title.length > MAX_TITLE_CHARS || /[\r\n]/.test(title)) {
    throw new MessageError(`title must be one line of at most ${MAX_TITLE_CHARS} characters`)
  }
  if (typeof body.text !== 'string' || body.text.trim() === '') throw new MessageError('text is required')
  if (body.text.length > MAX_TEXT_CHARS) throw new MessageError('text is too long')
  const estimatedMinutes = body.estimatedMinutes ?? null
  if (estimatedMinutes !== null && !isMinutes(estimatedMinutes)) {
    throw new MessageError('estimatedMinutes must be a whole number of at least 1')
  }
  return { from, title, text: body.text.trim(), estimatedMinutes }
}

export function parseDecision(
  raw: unknown,
  agents: Set<string>,
): { from: string; kind: DecisionKind; title: string; text: string } {
  const body = objectBody(raw)
  const from = rosterAgent(body, 'from', agents)
  const kind = body.kind ?? 'decision'
  if (kind !== 'decision' && kind !== 'question') throw new MessageError('kind must be decision or question')
  const title = typeof body.title === 'string' ? body.title.trim() : ''
  if (title === '') throw new MessageError('title is required')
  if (title.length > MAX_DECISION_CHARS || /[\r\n]/.test(title)) {
    throw new MessageError(`title must be one line of at most ${MAX_DECISION_CHARS} characters`)
  }
  if (body.text !== undefined && typeof body.text !== 'string') throw new MessageError('text must be a string')
  const text = typeof body.text === 'string' ? body.text.trim() : ''
  if (text.length > MAX_TEXT_CHARS) throw new MessageError('text is too long')
  return { from, kind, title, text }
}

export function parseAgentMessage(raw: unknown, agents: Set<string>): { from: string; to: string; text: string } {
  const body = objectBody(raw)
  for (const key of ['from', 'to'] as const) rosterAgent(body, key, agents)
  if (body.from === body.to) throw new MessageError('an agent cannot message itself')
  if (typeof body.text !== 'string' || body.text.trim() === '') throw new MessageError('text is required')
  if (body.text.length > MAX_TEXT_CHARS) throw new MessageError('text is too long')
  return { from: body.from as string, to: body.to as string, text: body.text }
}

export function makeHandler(options: HandlerOptions): (req: Request) => Promise<Response> {
  return async (req: Request): Promise<Response> => {
    const url = new URL(req.url)
    const isHealth = req.method === 'GET' && url.pathname === '/health'
    const refusal = checkRequest(req.headers, options.secret, !isHealth)
    if (refusal) return new Response(refusal.reason, { status: refusal.status })
    if (isHealth) return new Response('ok')

    if (!PATHS.includes(url.pathname)) {
      return new Response('not found', { status: 404 })
    }
    if (req.method !== 'POST') return new Response('POST only', { status: 405 })
    if (Number(req.headers.get('content-length') ?? '0') > MAX_BODY_BYTES) {
      return new Response('body too large', { status: 413 })
    }
    const body = await req.text()
    if (body.length > MAX_BODY_BYTES) return new Response('body too large', { status: 413 })

    let raw: unknown
    try {
      raw = JSON.parse(body)
    } catch {
      return new Response('body must be JSON', { status: 400 })
    }
    try {
      if (url.pathname === '/clear-request') {
        const { from } = parseContextRequest(raw, options.agents)
        const result = await options.clearRequest(from)
        return result === 'accepted' ? new Response('accepted', { status: 202 }) : new Response(NOT_MANAGED, { status: 503 })
      }
      if (url.pathname === '/keep-request') {
        const { from } = parseContextRequest(raw, options.agents)
        const result = await options.keepRequest(from)
        if (result === 'unavailable') return new Response(NOT_MANAGED, { status: 503 })
        return result === 'kept'
          ? new Response('kept')
          : new Response('your context is already being cleared, once this turn ends', { status: 409 })
      }
      if (url.pathname === '/backlog') {
        const { from, title, text, estimatedMinutes } = parseBacklog(raw, options.agents)
        try {
          return new Response(await options.addBacklog(from, title, text, estimatedMinutes), { status: 201 })
        } catch (err) {
          return new Response(`Notion refused the page: ${err instanceof Error ? err.message : String(err)}`, { status: 502 })
        }
      }
      if (url.pathname === '/decision') {
        const { from, kind, title, text } = parseDecision(raw, options.agents)
        try {
          return new Response(await options.proposeDecision(from, kind, title, text), { status: 201 })
        } catch (err) {
          return new Response(`not added: ${err instanceof Error ? err.message : String(err)}`, { status: 502 })
        }
      }
      const parsed = parseAgentMessage(raw, options.agents)
      const result = await options.agentMessage(parsed.from, parsed.to, parsed.text)
      return new Response(result, { status: result === 'delivered' ? 200 : 202 })
    } catch (err) {
      if (err instanceof MessageError) return new Response(err.message, { status: 400 })
      throw err
    }
  }
}
