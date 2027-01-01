import { afterEach, describe, expect, test } from 'bun:test'
import { chmodSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { Launcher, parseActivity, type CommandResult } from '../src/control.ts'
import { Notion, paragraphs } from '../src/notion.ts'
import { botTokenReader, CLEAR_BUTTON, KEEP_BUTTON, summarize, Telegram } from '../src/telegram.ts'

const TOKEN = '123456:' + 'A'.repeat(35)
let dirs: string[] = []

function tempDir(): string {
  const dir = mkdtempSync(join(tmpdir(), 'pmj-sessions-'))
  dirs.push(dir)
  return dir
}

afterEach(() => {
  for (const dir of dirs) rmSync(dir, { recursive: true, force: true })
  dirs = []
})

describe('Launcher', () => {
  test('parseActivity reads "<state> <ms>" and nothing else', () => {
    expect(parseActivity('idle 1765886400000\n')).toEqual({ state: 'idle', at: 1765886400000 })
    expect(parseActivity('cleared 5')).toEqual({ state: 'cleared', at: 5 })
    expect(parseActivity('sleeping 5')).toBeNull()
    expect(parseActivity('idle')).toBeNull()
    expect(parseActivity('idle 5 6')).toBeNull()
  })

  test('calls launch.sh with one command and agent, and lists running windows', async () => {
    const calls: string[][] = []
    const run = async (args: string[]): Promise<CommandResult> => {
      calls.push(args)
      if (args[2] === 'state') return { code: 0, stdout: 'control running\nmary running\njohn dead\n', stderr: '' }
      return { code: 0, stdout: `${args[3]}: started\n`, stderr: '' }
    }
    const launcher = new Launcher('/a/launch.sh', '/s/activity', run)
    expect(await launcher.running()).toEqual(new Set(['control', 'mary']))
    expect(await launcher.start('mary')).toBe('mary: started')
    await launcher.clear('mary')
    await launcher.stop('mary')
    expect(calls).toEqual([
      ['bash', '/a/launch.sh', 'state'],
      ['bash', '/a/launch.sh', 'start', 'mary'],
      ['bash', '/a/launch.sh', 'clear', 'mary'],
      ['bash', '/a/launch.sh', 'stop', 'mary'],
    ])
  })

  test('refuses invalid names and reports a failing launch.sh', async () => {
    const launcher = new Launcher('/a/launch.sh', '/s', async () => ({ code: 1, stdout: '', stderr: 'launch.sh: no agent named x' }))
    expect(launcher.start('../x')).rejects.toThrow('invalid agent name')
    expect(launcher.stop('x')).rejects.toThrow('launch.sh stop x failed: launch.sh: no agent named x')
  })

  test('reads activity files, and null for a missing or garbled one', () => {
    const dir = tempDir()
    writeFileSync(join(dir, 'mary'), 'busy 42\n')
    writeFileSync(join(dir, 'john'), 'garbage')
    const launcher = new Launcher('/a/launch.sh', dir)
    expect(launcher.activity('mary')).toEqual({ state: 'busy', at: 42 })
    expect(launcher.activity('john')).toBeNull()
    expect(launcher.activity('sofia')).toBeNull()
    expect(launcher.activity('../mary')).toBeNull()
  })
})

describe('Telegram', () => {
  const HUMAN = '111'
  const update = (id: number, from: number, text?: string) => ({ update_id: id, message: { from: { id: from }, text } })

  test('summarize counts the human, ignores strangers and spots a lone /clear', () => {
    expect(summarize([], HUMAN)).toBeNull()
    expect(summarize([update(3, 111, '/clear'), update(4, 222, 'hi')], HUMAN)).toEqual({ lastId: 4, fromHuman: 1, onlyContext: true })
    expect(summarize([update(5, 111, '/clear@mary_bot'), update(6, 111, 'hello')], HUMAN)).toEqual({
      lastId: 6,
      fromHuman: 2,
      onlyContext: false,
    })
    expect(summarize([update(7, 222, '/clear')], HUMAN)).toEqual({ lastId: 7, fromHuman: 0, onlyContext: false })
    expect(summarize([{ update_id: 8, callback_query: { from: { id: 111 } } }], HUMAN)).toEqual({
      lastId: 8,
      fromHuman: 1,
      onlyContext: false,
    })
  })

  test('summarize takes a press on a button like /clear, but not a sentence that holds its text', () => {
    const only = (...texts: string[]) => summarize(texts.map((text, i) => update(i + 1, 111, text)), HUMAN)?.onlyContext
    expect(only(CLEAR_BUTTON)).toBe(true)
    expect(only(KEEP_BUTTON, '/clear')).toBe(true)
    expect(only('Clear context and start PMJ-9')).toBe(false)
    expect(only(KEEP_BUTTON, 'why did the build fail?')).toBe(false)
  })

  test('tell shows buttons, takes them away, and can be silent', async () => {
    const bodies: Record<string, unknown>[] = []
    const fetchImpl = (async (_url: string, init: RequestInit) => {
      bodies.push(JSON.parse(String(init.body)))
      return new Response(JSON.stringify({ ok: true, result: {} }))
    }) as unknown as typeof fetch
    const telegram = new Telegram(HUMAN, () => TOKEN, fetchImpl, 'https://t')
    await telegram.tell('mary', 'Clear?', { buttons: [CLEAR_BUTTON, KEEP_BUTTON] })
    await telegram.tell('mary', 'Cleared.', { buttons: [], silent: true })
    expect(bodies).toEqual([
      {
        chat_id: HUMAN,
        text: 'Clear?',
        reply_markup: {
          keyboard: [[{ text: 'Clear context' }, { text: 'Continue conversation' }]],
          is_persistent: true,
          resize_keyboard: true,
        },
      },
      { chat_id: HUMAN, text: 'Cleared.', reply_markup: { remove_keyboard: true }, disable_notification: true },
    ])
  })

  test('botTokenReader reads a mode 600 .env only', () => {
    const dir = tempDir()
    for (const [agent, mode, token] of [
      ['mary', 0o600, TOKEN],
      ['john', 0o644, TOKEN],
      ['sofia', 0o600, 'not-a-token'],
    ] as const) {
      mkdirSync(join(dir, agent))
      writeFileSync(join(dir, agent, '.env'), `TELEGRAM_BOT_TOKEN=${token}\n`)
      chmodSync(join(dir, agent, '.env'), mode)
    }
    const read = botTokenReader(dir)
    expect(read('mary')).toBe(TOKEN)
    expect(read('john')).toBeNull()
    expect(read('sofia')).toBeNull()
    expect(read('lead')).toBeNull()
  })

  test('peeks without an offset, confirms with one, and sends to the human', async () => {
    const calls: { url: string; body: Record<string, unknown> }[] = []
    const fetchImpl = (async (url: string, init: RequestInit) => {
      calls.push({ url, body: JSON.parse(String(init.body)) })
      const result = url.endsWith('/getUpdates') ? [update(9, 111, 'hi')] : {}
      return new Response(JSON.stringify({ ok: true, result }))
    }) as unknown as typeof fetch
    const telegram = new Telegram(HUMAN, (agent) => (agent === 'mary' ? TOKEN : null), fetchImpl, 'https://t')
    expect(await telegram.pending('mary')).toEqual({ lastId: 9, fromHuman: 1, onlyContext: false })
    await telegram.confirm('mary', 9)
    await telegram.tell('mary', 'Starting Mary.')
    expect(await telegram.pending('john')).toBeNull()
    expect(calls).toEqual([
      { url: `https://t/bot${TOKEN}/getUpdates`, body: { timeout: 0, limit: 100 } },
      { url: `https://t/bot${TOKEN}/getUpdates`, body: { offset: 10, timeout: 0, limit: 1 } },
      { url: `https://t/bot${TOKEN}/sendMessage`, body: { chat_id: HUMAN, text: 'Starting Mary.' } },
    ])
  })

  test('errors never include the token', async () => {
    const refused = (async () =>
      new Response(JSON.stringify({ ok: false, description: 'Conflict: terminated by other getUpdates request' }), {
        status: 409,
      })) as unknown as typeof fetch
    const down = (async () => {
      throw new TypeError(`fetch to https://t/bot${TOKEN}/getUpdates failed`)
    }) as unknown as typeof fetch
    for (const fetchImpl of [refused, down]) {
      const error = await new Telegram(HUMAN, () => TOKEN, fetchImpl, 'https://t').pending('mary').catch((e: Error) => e)
      expect(String(error)).toContain('Telegram getUpdates failed')
      expect(String(error)).not.toContain(TOKEN)
    }
  })
})

describe('Notion createDraft', () => {
  test('paragraphs splits on blank lines and at 2000 characters, at most 100 blocks', () => {
    expect(paragraphs('a\n\n\nb\nc')).toEqual(['a', 'b\nc'])
    expect(paragraphs('x'.repeat(4500)).map((p) => p.length)).toEqual([2000, 2000, 500])
    expect(paragraphs(Array.from({ length: 150 }, (_, i) => `p${i}`).join('\n\n'))).toHaveLength(100)
  })

  test('creates an Agent ticket in Draft in the data source and returns its URL', async () => {
    const calls: { url: string; method: string; body: any }[] = []
    const fetchImpl = (async (url: string, init: RequestInit) => {
      calls.push({ url, method: init.method ?? 'GET', body: JSON.parse(String(init.body)) })
      return new Response(JSON.stringify({ id: 'new', url: 'https://www.notion.so/new' }))
    }) as unknown as typeof fetch
    const url = await new Notion('tok', [], fetchImpl, 'https://n').createDraft('ds-1', 'Add retries', 'Why.\n\nWhat is left.', 5)
    expect(url).toBe('https://www.notion.so/new')
    expect(calls[0]!.url).toBe('https://n/v1/pages')
    expect(calls[0]!.method).toBe('POST')
    expect(calls[0]!.body).toEqual({
      parent: { type: 'data_source_id', data_source_id: 'ds-1' },
      properties: {
        Name: { title: [{ type: 'text', text: { content: 'Add retries' } }] },
        Origin: { select: { name: 'Agent' } },
        Status: { status: { name: 'Draft' } },
        'Estimated time (min)': { number: 5 },
      },
      children: ['Why.', 'What is left.'].map((content) => ({
        object: 'block',
        type: 'paragraph',
        paragraph: { rich_text: [{ type: 'text', text: { content } }] },
      })),
    })
    await new Notion('tok', [], fetchImpl, 'https://n').createDraft('ds-1', 'Add retries', 'Why.', null)
    expect(calls[1]!.body.properties).not.toHaveProperty('Estimated time (min)')
  })
})

describe('Notion Decisions', () => {
  test('decisions reads No, Decision, Status (a select) and who edited last', async () => {
    const fetchImpl = (async () =>
      new Response(
        JSON.stringify({
          results: [
            {
              object: 'page',
              id: 'd1',
              last_edited_by: { id: 'u1' },
              properties: {
                Decision: { title: [{ plain_text: 'Ship it.' }] },
                No: { unique_id: { number: 139 } },
                Status: { select: { name: 'Proposed' } },
              },
            },
            { object: 'page', id: 'gone', in_trash: true, properties: {} },
          ],
          has_more: false,
        }),
      )) as unknown as typeof fetch
    expect(await new Notion('tok', [], fetchImpl, 'https://n').decisions('dec')).toEqual([
      { id: 'd1', number: 139, name: 'Ship it.', status: 'Proposed', lastEditedBy: 'u1' },
    ])
  })

  test('createDecision adds a row with Status and Source and returns the D-number and URL', async () => {
    const calls: { url: string; body: any }[] = []
    const fetchImpl = (async (url: string, init: RequestInit) => {
      calls.push({ url, body: JSON.parse(String(init.body)) })
      return new Response(JSON.stringify({ id: 'new', url: 'https://www.notion.so/new', properties: { No: { unique_id: { number: 147 } } } }))
    }) as unknown as typeof fetch
    const notion = new Notion('tok', [], fetchImpl, 'https://n')
    expect(await notion.createDecision('dec', 'Ship it.', 'Proposed', 'Sofia (sofia), 2026-12-18', '')).toBe('D-147 https://www.notion.so/new')
    expect(calls[0]!.body).toEqual({
      parent: { type: 'data_source_id', data_source_id: 'dec' },
      properties: {
        Decision: { title: [{ type: 'text', text: { content: 'Ship it.' } }] },
        Status: { select: { name: 'Proposed' } },
        Source: { rich_text: [{ type: 'text', text: { content: 'Sofia (sofia), 2026-12-18' } }] },
      },
    })
    await notion.setDecisionStatus('d1', 'Proposed')
    expect(calls[1]!).toEqual({ url: 'https://n/v1/pages/d1', body: { properties: { Status: { select: { name: 'Proposed' } } } } })
  })
})
