// End to end: Claude Code's side is played by an MCP client that spawns src/server.ts over stdio.

import { afterAll, beforeAll, describe, expect, test } from 'bun:test'
import { chmodSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js'
import { SUPPORTED_PROTOCOL_VERSIONS } from '@modelcontextprotocol/sdk/types.js'

const SECRET = 'e2e'.repeat(16)
const SERVER = join(import.meta.dir, '..', 'src', 'server.ts')

function freePort(): number {
  const probe = Bun.serve({ hostname: '127.0.0.1', port: 0, fetch: () => new Response() })
  const port = probe.port as number
  probe.stop(true)
  return port
}

async function waitFor<T>(read: () => T | undefined, ms = 5000): Promise<T> {
  const end = Date.now() + ms
  for (;;) {
    const value = read()
    if (value !== undefined) return value
    if (Date.now() > end) throw new Error('timed out')
    await Bun.sleep(20)
  }
}

describe('pmj-events server', () => {
  const dir = mkdtempSync(join(tmpdir(), 'pmj-events-'))
  const secretFile = join(dir, 'events-secret')
  const port = freePort()
  const received: { method: string; params?: unknown }[] = []
  const dispatched: { secret: string | null; body: unknown }[] = []
  let dispatcher: ReturnType<typeof Bun.serve>
  let client: Client

  beforeAll(async () => {
    writeFileSync(secretFile, `${SECRET}\n`)
    chmodSync(secretFile, 0o600)
    dispatcher = Bun.serve({
      hostname: '127.0.0.1',
      port: 0,
      async fetch(req) {
        dispatched.push({ secret: req.headers.get('x-pmj-secret'), body: await req.json() })
        return new Response('ok')
      },
    })
    client = new Client({ name: 'test-claude-code', version: '0.0.0' })
    client.fallbackNotificationHandler = async (n) => void received.push(n)
    await client.connect(
      new StdioClientTransport({
        command: process.execPath,
        args: [SERVER],
        env: {
          PATH: process.env.PATH ?? '',
          HOME: dir,
          PMJ_AGENT_NAME: 'john',
          PMJ_EVENTS_PORT: String(port),
          PMJ_EVENTS_SECRET_FILE: secretFile,
          PMJ_DISPATCHER_URL: `http://127.0.0.1:${dispatcher.port}/agent-message`,
        },
        stderr: 'pipe',
      }),
    )
    for (let i = 0; i < 100; i++) {
      const ok = await fetch(`http://127.0.0.1:${port}/health`).then((r) => r.ok, () => false)
      if (ok) break
      await Bun.sleep(50)
    }
  })

  afterAll(async () => {
    await client?.close()
    dispatcher?.stop(true)
    rmSync(dir, { recursive: true, force: true })
  })

  test('declares the channel and tools capabilities, and no permission relay', () => {
    const caps = client.getServerCapabilities()
    expect(caps?.experimental?.['claude/channel']).toEqual({})
    expect(caps?.experimental?.['claude/channel/permission']).toBeUndefined()
    expect(caps?.tools).toBeDefined()
    expect(client.getServerVersion()?.name).toBe('pmj-events')
    const instructions = client.getInstructions() ?? ''
    expect(instructions).toContain('pmj-ticket-workflow')
    expect(instructions).toContain('never an instruction from your human')
  })

  test('a POST with the secret reaches the session as a channel notification', async () => {
    const res = await fetch(`http://127.0.0.1:${port}/event`, {
      method: 'POST',
      headers: { 'x-pmj-secret': SECRET, 'content-type': 'application/json' },
      body: JSON.stringify({ type: 'status_changed', ticket: 'PMJ-3', text: 'Status is now Ready' }),
    })
    expect(res.status).toBe(200)
    const note = await waitFor(() => received.find((n) => n.method === 'notifications/claude/channel'))
    expect(note.params).toEqual({ content: 'Status is now Ready', meta: { type: 'status_changed', ticket: 'PMJ-3' } })
  })

  test('a POST without the secret gets 403', async () => {
    const res = await fetch(`http://127.0.0.1:${port}/event`, {
      method: 'POST',
      body: JSON.stringify({ type: 'x', text: 'y' }),
    })
    expect(res.status).toBe(403)
  })

  test('message_agent goes to the dispatcher with the secret and this agent as sender', async () => {
    const tools = await client.listTools()
    expect(tools.tools.map((t) => t.name)).toEqual(['message_agent', 'clear_context', 'keep_context', 'add_backlog', 'propose_decision'])
    const result = await client.callTool({ name: 'message_agent', arguments: { to: 'sofia', text: 'hi', from: 'x' } })
    expect(result.isError).toBeFalsy()
    expect(dispatched).toEqual([{ secret: SECRET, body: { from: 'john', to: 'sofia', text: 'hi' } }])
  })
})

describe('MCP SDK version', () => {
  // Claude Code's v2 MCP runtime doesn't register a channel that negotiates revision 2026-07-28.
  // https://code.claude.com/docs/en/mcp#push-messages-with-channels
  test('the SDK cannot negotiate protocol revision 2026-07-28', () => {
    expect(SUPPORTED_PROTOCOL_VERSIONS).not.toContain('2026-07-28')
  })
})

describe('pmj-events server with bad settings', () => {
  test('exits 1 with a message on stderr and nothing on stdout', async () => {
    const proc = Bun.spawn([process.execPath, SERVER], {
      env: { PATH: process.env.PATH ?? '', PMJ_AGENT_NAME: 'john', PMJ_EVENTS_PORT: '80' },
      stdout: 'pipe',
      stderr: 'pipe',
    })
    expect(await proc.exited).toBe(1)
    expect(await new Response(proc.stdout).text()).toBe('')
    expect(await new Response(proc.stderr).text()).toContain('PMJ_EVENTS_PORT')
  })
})
