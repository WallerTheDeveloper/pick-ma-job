// The dispatcher's HTTP side on 127.0.0.1: agents' channels POST messages for other agents here.

import { AGENT_NAME, checkRequest, MAX_BODY_BYTES, MAX_TEXT_CHARS } from '../../channel/src/core.ts'

export type HandlerOptions = {
  secret: string
  agents: Set<string>
  agentMessage: (from: string, to: string, text: string) => Promise<'delivered' | 'queued'>
}

export class MessageError extends Error {}

export function parseAgentMessage(raw: unknown, agents: Set<string>): { from: string; to: string; text: string } {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) throw new MessageError('body must be a JSON object')
  const body = raw as Record<string, unknown>
  for (const key of ['from', 'to'] as const) {
    const value = body[key]
    if (typeof value !== 'string' || !AGENT_NAME.test(value) || !agents.has(value)) {
      throw new MessageError(`${key} must be an agent in the roster`)
    }
  }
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

    if (url.pathname !== '/agent-message') return new Response('not found', { status: 404 })
    if (req.method !== 'POST') return new Response('POST only', { status: 405 })
    if (Number(req.headers.get('content-length') ?? '0') > MAX_BODY_BYTES) {
      return new Response('body too large', { status: 413 })
    }
    const body = await req.text()
    if (body.length > MAX_BODY_BYTES) return new Response('body too large', { status: 413 })

    let parsed: { from: string; to: string; text: string }
    try {
      parsed = parseAgentMessage(JSON.parse(body), options.agents)
    } catch (err) {
      return new Response(err instanceof MessageError ? err.message : 'body must be JSON', { status: 400 })
    }
    const result = await options.agentMessage(parsed.from, parsed.to, parsed.text)
    return new Response(result, { status: result === 'delivered' ? 200 : 202 })
  }
}
