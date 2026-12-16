import { describe, expect, test } from 'bun:test'
import type { ChannelNotification } from '../src/core.ts'
import { makeFetchHandler } from '../src/http.ts'

const SECRET = 's'.repeat(40)

function setup() {
  const sent: ChannelNotification[] = []
  const handle = makeFetchHandler({ secret: SECRET, notify: async (n) => void sent.push(n) })
  return { sent, handle }
}

function request(path: string, init: RequestInit & { headers?: Record<string, string> } = {}): Request {
  return new Request(`http://127.0.0.1:9001${path}`, {
    ...init,
    headers: { host: '127.0.0.1:9001', ...(init.headers ?? {}) },
  })
}

function post(body: unknown, headers: Record<string, string> = { 'x-pmj-secret': SECRET }): Request {
  return request('/event', { method: 'POST', body: JSON.stringify(body), headers })
}

describe('POST /event', () => {
  test('emits a channel notification for a valid event', async () => {
    const { sent, handle } = setup()
    const res = await handle(post({ type: 'status_changed', ticket: 'PMJ-3', text: 'Status is now Ready' }))
    expect(res.status).toBe(200)
    expect(sent).toEqual([
      {
        method: 'notifications/claude/channel',
        params: { content: 'Status is now Ready', meta: { type: 'status_changed', ticket: 'PMJ-3' } },
      },
    ])
  })

  test('refuses a request without the secret with 403 and emits nothing', async () => {
    const { sent, handle } = setup()
    expect((await handle(post({ type: 'x', text: 'y' }, {}))).status).toBe(403)
    expect((await handle(post({ type: 'x', text: 'y' }, { 'x-pmj-secret': 'wrong' }))).status).toBe(403)
    expect(sent).toEqual([])
  })

  test('refuses a non-local Host and any Origin with 403', async () => {
    const { sent, handle } = setup()
    const body = JSON.stringify({ type: 'x', text: 'y' })
    const badHost = new Request('http://127.0.0.1:9001/event', {
      method: 'POST',
      body,
      headers: { host: 'evil.example', 'x-pmj-secret': SECRET },
    })
    expect((await handle(badHost)).status).toBe(403)
    expect((await handle(post({ type: 'x', text: 'y' }, { 'x-pmj-secret': SECRET, origin: 'http://evil.example' }))).status).toBe(403)
    expect(sent).toEqual([])
  })

  test('answers 400 with the reason for an invalid body', async () => {
    const { sent, handle } = setup()
    const notJson = request('/event', { method: 'POST', body: '{', headers: { 'x-pmj-secret': SECRET } })
    const res1 = await handle(notJson)
    expect(res1.status).toBe(400)
    expect(await res1.text()).toBe('body must be JSON')
    const res2 = await handle(post({ type: 'x' }))
    expect(res2.status).toBe(400)
    expect(await res2.text()).toBe('text is required')
    expect(sent).toEqual([])
  })

  test('answers 413 for a body over 64 KB', async () => {
    const { sent, handle } = setup()
    const res = await handle(post({ type: 'x', text: 'y', meta: { pad: 'z'.repeat(70_000) } }))
    expect(res.status).toBe(413)
    expect(sent).toEqual([])
  })
})

describe('other routes', () => {
  test('GET /health needs no secret', async () => {
    const { handle } = setup()
    const res = await handle(request('/health'))
    expect(res.status).toBe(200)
    expect(await res.text()).toBe('ok')
  })

  test('GET /health still refuses an Origin header', async () => {
    const { handle } = setup()
    expect((await handle(request('/health', { headers: { origin: 'http://evil.example' } }))).status).toBe(403)
  })

  test('unknown paths need the secret, then answer 404', async () => {
    const { handle } = setup()
    expect((await handle(request('/other'))).status).toBe(403)
    expect((await handle(request('/other', { headers: { 'x-pmj-secret': SECRET } }))).status).toBe(404)
  })

  test('GET /event answers 405', async () => {
    const { handle } = setup()
    expect((await handle(request('/event', { headers: { 'x-pmj-secret': SECRET } }))).status).toBe(405)
  })
})
