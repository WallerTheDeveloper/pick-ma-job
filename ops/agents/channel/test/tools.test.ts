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
  test('is the only tool listed', () => {
    expect(TOOLS.map((t) => t.name)).toEqual(['message_agent'])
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
      content: [{ type: 'text', text: 'not sent: dispatcher refused the message (404): no agent named zed' }],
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
