import { describe, expect, test } from 'bun:test'
import { makeHandler } from '../src/http.ts'

const SECRET = 'k'.repeat(40)

function setup(result: 'delivered' | 'queued' = 'delivered') {
  const messages: { from: string; to: string; text: string }[] = []
  const handler = makeHandler({
    secret: SECRET,
    agents: new Set(['sofia', 'amelia-1']),
    agentMessage: async (from, to, text) => {
      messages.push({ from, to, text })
      return result
    },
  })
  const request = (path: string, init: { method?: string; headers?: Record<string, string>; body?: string } = {}) =>
    handler(
      new Request(`http://127.0.0.1:8790${path}`, {
        method: init.method ?? 'POST',
        headers: { host: '127.0.0.1:8790', 'x-pmj-secret': SECRET, ...init.headers },
        body: init.body,
      }),
    )
  return { messages, request }
}

const body = (value: unknown) => JSON.stringify(value)

describe('dispatcher HTTP', () => {
  test('GET /health needs no secret but a local Host and no Origin', async () => {
    const { request } = setup()
    expect((await request('/health', { method: 'GET', headers: { 'x-pmj-secret': '' } })).status).toBe(200)
    expect((await request('/health', { method: 'GET', headers: { host: 'evil.example' } })).status).toBe(403)
    expect((await request('/health', { method: 'GET', headers: { origin: 'http://127.0.0.1' } })).status).toBe(403)
  })

  test('POST /agent-message routes a valid message', async () => {
    const { request, messages } = setup()
    const response = await request('/agent-message', { body: body({ from: 'sofia', to: 'amelia-1', text: 'PMJ-3 is ready' }) })
    expect(response.status).toBe(200)
    expect(await response.text()).toBe('delivered')
    expect(messages).toEqual([{ from: 'sofia', to: 'amelia-1', text: 'PMJ-3 is ready' }])
  })

  test('a queued message answers 202', async () => {
    const { request } = setup('queued')
    expect((await request('/agent-message', { body: body({ from: 'sofia', to: 'amelia-1', text: 'x' }) })).status).toBe(202)
  })

  test('refuses a wrong secret, unknown agents, self-messages and bad bodies', async () => {
    const { request, messages } = setup()
    expect((await request('/agent-message', { headers: { 'x-pmj-secret': 'wrong' }, body: body({ from: 'sofia', to: 'amelia-1', text: 'x' }) })).status).toBe(403)
    for (const bad of [
      { from: 'sofia', to: 'mallory', text: 'x' },
      { from: 'ghost', to: 'sofia', text: 'x' },
      { from: 'sofia', to: 'sofia', text: 'x' },
      { from: 'sofia', to: 'amelia-1', text: ' ' },
      { from: 'sofia', to: 'amelia-1', text: 'x'.repeat(20_000) },
      [1, 2],
    ]) {
      expect((await request('/agent-message', { body: body(bad) })).status).toBe(400)
    }
    expect((await request('/agent-message', { body: '{not json' })).status).toBe(400)
    expect((await request('/agent-message', { body: 'x'.repeat(70_000) })).status).toBe(413)
    expect((await request('/agent-message', { method: 'GET' })).status).toBe(405)
    expect((await request('/nope', { body: '{}' })).status).toBe(404)
    expect(messages).toEqual([])
  })
})
