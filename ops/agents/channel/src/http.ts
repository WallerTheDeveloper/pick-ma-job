// HTTP side of the pmj-events channel: the dispatcher POSTs events to /event.

import {
  checkRequest,
  EventError,
  MAX_BODY_BYTES,
  parseEvent,
  toNotification,
  type ChannelNotification,
} from './core.ts'

export type FetchHandlerOptions = {
  secret: string
  notify: (notification: ChannelNotification) => Promise<void>
}

export function makeFetchHandler(options: FetchHandlerOptions): (req: Request) => Promise<Response> {
  return async (req: Request): Promise<Response> => {
    const url = new URL(req.url)
    const isHealth = req.method === 'GET' && url.pathname === '/health'

    const refusal = checkRequest(req.headers, options.secret, !isHealth)
    if (refusal) return new Response(refusal.reason, { status: refusal.status })
    if (isHealth) return new Response('ok')

    if (url.pathname !== '/event') return new Response('not found', { status: 404 })
    if (req.method !== 'POST') return new Response('POST only', { status: 405 })

    if (Number(req.headers.get('content-length') ?? '0') > MAX_BODY_BYTES) {
      return new Response('body too large', { status: 413 })
    }
    const body = await req.text()
    if (body.length > MAX_BODY_BYTES) return new Response('body too large', { status: 413 })

    let notification: ChannelNotification
    try {
      notification = toNotification(parseEvent(JSON.parse(body)))
    } catch (err) {
      const reason = err instanceof EventError ? err.message : 'body must be JSON'
      return new Response(reason, { status: 400 })
    }
    await options.notify(notification)
    return new Response('ok')
  }
}
