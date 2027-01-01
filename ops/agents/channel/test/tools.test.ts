import { describe, expect, test } from 'bun:test'
import { callTool, TOOLS } from '../src/tools.ts'

const SECRET = 's'.repeat(40)
const URL_ = 'http://127.0.0.1:8790/agent-message'

type Call = { url: string; init: RequestInit }

function fakeFetch(status = 200, body = 'ok') {
  const calls: Call[] = []
  const impl = (async (url: string, init: RequestInit) => {
    calls.push({ url, init })
    return new Response(body, { status })
  }) as unknown as typeof fetch
  return { calls, impl }
}

function ctx(fetchImpl: typeof fetch) {
  return { agentName: 'john', dispatcherUrl: URL_, secret: SECRET, fetchImpl }
}

describe('message_agent routing', () => {
  test('lists message_agent, clear_context, keep_context, add_backlog and propose_decision', () => {
    expect(TOOLS.map((t) => t.name)).toEqual(['message_agent', 'clear_context', 'keep_context', 'add_backlog', 'propose_decision'])
  })

  test('POSTs to the dispatcher with the secret and the session agent as sender', async () => {
    const { calls, impl } = fakeFetch()
    const result = await callTool('message_agent', { to: 'sofia', text: 'PMJ-3 is ready', from: 'mallory' }, ctx(impl))
    expect(result).toEqual({ content: [{ type: 'text', text: 'sent to sofia' }] })
    expect(calls).toHaveLength(1)
    expect(calls[0].url).toBe(URL_)
    expect(calls[0].init.method).toBe('POST')
    expect((calls[0].init.headers as Record<string, string>)['x-pmj-secret']).toBe(SECRET)
    expect(JSON.parse(calls[0].init.body as string)).toEqual({ from: 'john', to: 'sofia', text: 'PMJ-3 is ready' })
  })

  test('refuses messaging itself or an invalid name without calling the dispatcher', async () => {
    const { calls, impl } = fakeFetch()
    const self = await callTool('message_agent', { to: 'john', text: 'hi' }, ctx(impl))
    const bad = await callTool('message_agent', { to: 'not a name', text: 'hi' }, ctx(impl))
    expect(self.isError).toBe(true)
    expect(self.content[0].text).toBe('not sent: an agent cannot message itself')
    expect(bad.isError).toBe(true)
    expect(calls).toHaveLength(0)
  })

  test('reports a dispatcher refusal as a tool error', async () => {
    const { impl } = fakeFetch(404, 'no agent named zed')
    const result = await callTool('message_agent', { to: 'zed', text: 'hi' }, ctx(impl))
    expect(result).toEqual({
      content: [{ type: 'text', text: 'not sent: the dispatcher refused it (404): no agent named zed' }],
      isError: true,
    })
  })

  test('reports an unreachable dispatcher as a tool error', async () => {
    const impl = (async () => {
      throw new TypeError('connection refused')
    }) as unknown as typeof fetch
    const result = await callTool('message_agent', { to: 'sofia', text: 'hi' }, ctx(impl))
    expect(result.isError).toBe(true)
    expect(result.content[0].text).toBe(`not sent: the dispatcher is unreachable at ${URL_}`)
  })

  test('throws for an unknown tool', async () => {
    const { impl } = fakeFetch()
    expect(callTool('reply', {}, ctx(impl))).rejects.toThrow('unknown tool: reply')
  })
})

describe('clear_context', () => {
  test("asks the dispatcher to clear the session's own agent, whatever the arguments say", async () => {
    const { calls, impl } = fakeFetch(202, 'accepted')
    const result = await callTool('clear_context', { from: 'mallory' }, ctx(impl))
    expect(result).toEqual({ content: [{ type: 'text', text: 'Your context is cleared once this turn ends.' }] })
    expect(calls[0].url).toBe('http://127.0.0.1:8790/clear-request')
    expect((calls[0].init.headers as Record<string, string>)['x-pmj-secret']).toBe(SECRET)
    expect(JSON.parse(calls[0].init.body as string)).toEqual({ from: 'john' })
  })

  test('reports a dispatcher that does not run sessions', async () => {
    const { impl } = fakeFetch(503, 'the dispatcher does not run agent sessions (PMJ_MANAGE_AGENTS=0)')
    const result = await callTool('clear_context', {}, ctx(impl))
    expect(result.isError).toBe(true)
    expect(result.content[0].text).toBe(
      'not cleared: the dispatcher refused it (503): the dispatcher does not run agent sessions (PMJ_MANAGE_AGENTS=0)',
    )
  })
})

describe('keep_context', () => {
  test("asks the dispatcher to keep the session's own agent's context", async () => {
    const { calls, impl } = fakeFetch(200, 'kept')
    const result = await callTool('keep_context', { from: 'mallory' }, ctx(impl))
    expect(result).toEqual({ content: [{ type: 'text', text: 'Your context stays. The dispatcher told your human.' }] })
    expect(calls[0].url).toBe('http://127.0.0.1:8790/keep-request')
    expect(JSON.parse(calls[0].init.body as string)).toEqual({ from: 'john' })
  })

  test('reports a clear that is already on its way', async () => {
    const { impl } = fakeFetch(409, 'your context is already being cleared, once this turn ends')
    const result = await callTool('keep_context', {}, ctx(impl))
    expect(result).toEqual({
      content: [{ type: 'text', text: 'not kept: the dispatcher refused it (409): your context is already being cleared, once this turn ends' }],
      isError: true,
    })
  })
})

describe('add_backlog', () => {
  test('sends the title, text and estimate with the session agent as sender and returns the page URL', async () => {
    const { calls, impl } = fakeFetch(201, 'https://www.notion.so/abc')
    const result = await callTool('add_backlog', { title: ' Cache the job feed ', text: 'Left: tests.', estimated_minutes: 5, from: 'mallory' }, ctx(impl))
    expect(result).toEqual({ content: [{ type: 'text', text: 'added as a Draft ticket: https://www.notion.so/abc' }] })
    expect(calls[0].url).toBe('http://127.0.0.1:8790/backlog')
    expect(JSON.parse(calls[0].init.body as string)).toEqual({
      from: 'john',
      title: 'Cache the job feed',
      text: 'Left: tests.',
      estimatedMinutes: 5,
    })
  })

  test('refuses a missing or multi-line title and a missing text without calling the dispatcher', async () => {
    const { calls, impl } = fakeFetch()
    for (const args of [{ text: 'x' }, { title: 'a\nb', text: 'x' }, { title: 'x'.repeat(201), text: 'x' }, { title: 'x', text: ' ' }]) {
      expect((await callTool('add_backlog', { estimated_minutes: 5, ...args }, ctx(impl))).isError).toBe(true)
    }
    expect(calls).toHaveLength(0)
  })

  test('refuses a missing estimate and one that is not whole minutes, and says what it needs', async () => {
    const { calls, impl } = fakeFetch()
    for (const estimated_minutes of [undefined, 0, -5, 2.5, '5', null]) {
      const result = await callTool('add_backlog', { title: 'x', text: 'x', estimated_minutes }, ctx(impl))
      expect(result.isError).toBe(true)
      expect(result.content[0]!.text).toContain('estimated_minutes must be a whole number of at least 1')
    }
    expect(calls).toHaveLength(0)
  })
})

describe('propose_decision', () => {
  test('sends the decision with the session agent as sender and returns the D-number', async () => {
    const { calls, impl } = fakeFetch(201, 'D-147 https://www.notion.so/d147')
    const result = await callTool('propose_decision', { decision: ' Ship without sign-up. ', context: 'Owner, in Telegram.', from: 'mallory' }, ctx(impl))
    expect(result).toEqual({ content: [{ type: 'text', text: 'added to Decisions: D-147 https://www.notion.so/d147' }] })
    expect(calls[0].url).toBe('http://127.0.0.1:8790/decision')
    expect(JSON.parse(calls[0].init.body as string)).toEqual({ from: 'john', kind: 'decision', title: 'Ship without sign-up.', text: 'Owner, in Telegram.' })
  })

  test('a question goes as kind question, and context is optional', async () => {
    const { calls, impl } = fakeFetch(201, 'D-148 https://www.notion.so/d148')
    await callTool('propose_decision', { decision: 'Which countries first?', kind: 'question' }, ctx(impl))
    expect(JSON.parse(calls[0].init.body as string)).toEqual({ from: 'john', kind: 'question', title: 'Which countries first?', text: '' })
  })

  test('refuses a missing or multi-line decision and an unknown kind without calling the dispatcher', async () => {
    const { calls, impl } = fakeFetch()
    for (const args of [{}, { decision: 'a\nb' }, { decision: 'x'.repeat(1001) }, { decision: 'x', kind: 'decided' }, { decision: 'x', context: 3 }]) {
      expect((await callTool('propose_decision', args, ctx(impl))).isError).toBe(true)
    }
    expect(calls).toHaveLength(0)
  })
})
