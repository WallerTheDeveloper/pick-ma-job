import { describe, expect, test } from 'bun:test'
import { makeHandler } from '../src/http.ts'

const SECRET = 'k'.repeat(40)

function setup(
  result: 'delivered' | 'queued' = 'delivered',
  clear: 'accepted' | 'unavailable' = 'accepted',
  keep: 'kept' | 'clearing' | 'unavailable' = 'kept',
) {
  const messages: { from: string; to: string; text: string }[] = []
  const clears: string[] = []
  const keeps: string[] = []
  const backlog: { from: string; title: string; text: string; estimatedMinutes: number | null }[] = []
  const decisions: { from: string; kind: string; title: string; text: string }[] = []
  const handler = makeHandler({
    secret: SECRET,
    agents: new Set(['sofia', 'amelia-1']),
    agentMessage: async (from, to, text) => {
      messages.push({ from, to, text })
      return result
    },
    clearRequest: async (agent) => {
      clears.push(agent)
      return clear
    },
    keepRequest: async (agent) => {
      keeps.push(agent)
      return keep
    },
    addBacklog: async (from, title, text, estimatedMinutes) => {
      if (title === 'fail') throw new Error('Notion POST /v1/pages failed (400): bad')
      backlog.push({ from, title, text, estimatedMinutes })
      return 'https://www.notion.so/page'
    },
    proposeDecision: async (from, kind, title, text) => {
      if (title === 'fail') throw new Error('Notion POST /v1/pages failed (400): bad')
      decisions.push({ from, kind, title, text })
      return 'D-147 https://www.notion.so/d147'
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
  return { messages, clears, keeps, backlog, decisions, request }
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

  test('POST /clear-request asks for a roster agent; 503 when sessions are not managed', async () => {
    const { request, clears } = setup()
    expect((await request('/clear-request', { body: body({ from: 'sofia' }) })).status).toBe(202)
    expect((await request('/clear-request', { body: body({ from: 'ghost' }) })).status).toBe(400)
    expect((await request('/clear-request', { headers: { 'x-pmj-secret': 'wrong' }, body: body({ from: 'sofia' }) })).status).toBe(403)
    expect(clears).toEqual(['sofia'])
    expect((await setup('delivered', 'unavailable').request('/clear-request', { body: body({ from: 'sofia' }) })).status).toBe(503)
  })

  test('POST /keep-request asks for a roster agent; 409 once a clear is on its way, 503 when sessions are not managed', async () => {
    const { request, keeps } = setup()
    expect((await request('/keep-request', { body: body({ from: 'amelia-1' }) })).status).toBe(200)
    expect((await request('/keep-request', { body: body({ from: 'ghost' }) })).status).toBe(400)
    expect((await request('/keep-request', { headers: { 'x-pmj-secret': 'wrong' }, body: body({ from: 'amelia-1' }) })).status).toBe(403)
    expect(keeps).toEqual(['amelia-1'])
    const clearing = await setup('delivered', 'accepted', 'clearing').request('/keep-request', { body: body({ from: 'amelia-1' }) })
    expect(clearing.status).toBe(409)
    expect(await clearing.text()).toBe('your context is already being cleared, once this turn ends')
    expect((await setup('delivered', 'accepted', 'unavailable').request('/keep-request', { body: body({ from: 'amelia-1' }) })).status).toBe(503)
  })

  test('POST /backlog creates a Draft and answers its URL; refuses bad titles, texts and estimates', async () => {
    const { request, backlog } = setup()
    const response = await request('/backlog', { body: body({ from: 'amelia-1', title: ' Add retries ', text: ' Left: tests. ', estimatedMinutes: 5 }) })
    expect(response.status).toBe(201)
    expect(await response.text()).toBe('https://www.notion.so/page')
    expect(backlog).toEqual([{ from: 'amelia-1', title: 'Add retries', text: 'Left: tests.', estimatedMinutes: 5 }])
    for (const bad of [
      { from: 'ghost', title: 't', text: 'x' },
      { from: 'sofia', title: '', text: 'x' },
      { from: 'sofia', title: 'a\nb', text: 'x' },
      { from: 'sofia', title: 't'.repeat(201), text: 'x' },
      { from: 'sofia', title: 't', text: '' },
      { from: 'sofia', title: 't', text: 'x', estimatedMinutes: 0 },
      { from: 'sofia', title: 't', text: 'x', estimatedMinutes: '5' },
    ]) {
      expect((await request('/backlog', { body: body(bad) })).status).toBe(400)
    }
    const failed = await request('/backlog', { body: body({ from: 'sofia', title: 'fail', text: 'x' }) })
    expect(failed.status).toBe(502)
    expect(await failed.text()).toContain('Notion refused the page')
  })

  test('POST /backlog without an estimate, from a session started before the field existed, still creates the Draft', async () => {
    const { request, backlog } = setup()
    expect((await request('/backlog', { body: body({ from: 'sofia', title: 't', text: 'x' }) })).status).toBe(201)
    expect(backlog).toEqual([{ from: 'sofia', title: 't', text: 'x', estimatedMinutes: null }])
  })
})

describe('POST /decision', () => {
  test('adds a decision, defaulting kind to decision', async () => {
    const { request, decisions } = setup()
    const response = await request('/decision', { body: body({ from: 'sofia', title: ' Ship without sign-up. ', text: ' Why. ' }) })
    expect(response.status).toBe(201)
    expect(await response.text()).toBe('D-147 https://www.notion.so/d147')
    expect(decisions).toEqual([{ from: 'sofia', kind: 'decision', title: 'Ship without sign-up.', text: 'Why.' }])
  })

  test('adds a question with no text', async () => {
    const { request, decisions } = setup()
    expect((await request('/decision', { body: body({ from: 'sofia', kind: 'question', title: 'Which countries?' }) })).status).toBe(201)
    expect(decisions).toEqual([{ from: 'sofia', kind: 'question', title: 'Which countries?', text: '' }])
  })

  test('refuses bad bodies and answers 502 when Notion fails', async () => {
    const { request, decisions } = setup()
    for (const bad of [
      { from: 'ghost', title: 'x' },
      { from: 'sofia', title: ' ' },
      { from: 'sofia', title: 'a\nb' },
      { from: 'sofia', title: 'x'.repeat(1001) },
      { from: 'sofia', title: 'x', kind: 'decided' },
      { from: 'sofia', title: 'x', text: 3 },
    ]) {
      expect((await request('/decision', { body: body(bad) })).status).toBe(400)
    }
    expect((await request('/decision', { body: body({ from: 'sofia', title: 'fail' }) })).status).toBe(502)
    expect(decisions).toEqual([])
  })
})
