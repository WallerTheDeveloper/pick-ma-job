import { describe, expect, test } from 'bun:test'
import {
  buildAgentMessage,
  checkRequest,
  EventError,
  filterMeta,
  isLocalUrl,
  MAX_TEXT_CHARS,
  parseEvent,
  secretMatches,
  toNotification,
} from '../src/core.ts'

const SECRET = 's'.repeat(40)

function headers(values: Record<string, string>): Headers {
  return new Headers(values)
}

describe('secret check', () => {
  test('accepts the exact secret only', () => {
    expect(secretMatches(SECRET, SECRET)).toBe(true)
    expect(secretMatches(SECRET + 'x', SECRET)).toBe(false)
    expect(secretMatches('', SECRET)).toBe(false)
    expect(secretMatches(null, SECRET)).toBe(false)
  })

  test('an empty expected secret matches nothing', () => {
    expect(secretMatches('', '')).toBe(false)
  })

  test('checkRequest refuses a missing or wrong secret when one is needed', () => {
    expect(checkRequest(headers({ host: '127.0.0.1:9001' }), SECRET, true)?.status).toBe(403)
    expect(checkRequest(headers({ host: '127.0.0.1:9001', 'x-pmj-secret': 'nope' }), SECRET, true)?.status).toBe(403)
    expect(checkRequest(headers({ host: '127.0.0.1:9001', 'x-pmj-secret': SECRET }), SECRET, true)).toBeNull()
    expect(checkRequest(headers({ host: '127.0.0.1:9001' }), SECRET, false)).toBeNull()
  })
})

describe('Host and Origin refusals', () => {
  test.each(['localhost', 'localhost:9001', '127.0.0.1', '127.0.0.1:9001', 'LOCALHOST:9001'])('accepts Host %s', (host) => {
    expect(checkRequest(headers({ host, 'x-pmj-secret': SECRET }), SECRET, true)).toBeNull()
  })

  test.each(['evil.example', 'localhost.evil.example', '127.0.0.1.nip.io', '10.0.0.5:9001', '[::1]:9001', ''])(
    'refuses Host %p',
    (host) => {
      expect(checkRequest(headers({ host, 'x-pmj-secret': SECRET }), SECRET, true)?.status).toBe(403)
    },
  )

  test('refuses any Origin header, even with the secret and a local Host', () => {
    const h = headers({ host: '127.0.0.1:9001', origin: 'http://127.0.0.1:9001', 'x-pmj-secret': SECRET })
    expect(checkRequest(h, SECRET, true)?.status).toBe(403)
    expect(checkRequest(h, SECRET, false)?.status).toBe(403)
  })
})

describe('meta key filter', () => {
  test('keeps identifier keys with short string or number values', () => {
    expect(filterMeta({ type: 'status_changed', ticket_id: 'PMJ-12', pr: 42, Run_1: 'x' })).toEqual({
      type: 'status_changed',
      ticket_id: 'PMJ-12',
      pr: '42',
      Run_1: 'x',
    })
  })

  test('drops keys that are not identifiers', () => {
    expect(filterMeta({ 'ticket-id': 'a', 'a b': 'b', 'ü': 'c', '': 'd', 'x.y': 'e' })).toEqual({})
  })

  test('drops the reserved source key so an event cannot spoof it', () => {
    expect(filterMeta({ source: 'plugin:telegram', ok: 'yes' })).toEqual({ ok: 'yes' })
  })

  test('drops empty, long, multi-line and non-scalar values', () => {
    expect(
      filterMeta({ a: '', b: 'x'.repeat(513), c: 'one\ntwo', d: 'one\rtwo', e: { x: 1 }, f: ['x'], g: true, h: null }),
    ).toEqual({})
    expect(filterMeta({ a: 'x'.repeat(512) })).toEqual({ a: 'x'.repeat(512) })
  })
})

describe('event parsing', () => {
  test('accepts a full event', () => {
    expect(
      parseEvent({ type: 'status_changed', ticket: 'PMJ-12', pr: 7, text: 'Ready', meta: { status: 'Ready' } }),
    ).toEqual({ type: 'status_changed', ticket: 'PMJ-12', pr: '7', text: 'Ready', meta: { status: 'Ready' } })
  })

  test('accepts a GitHub pull request URL as pr', () => {
    const pr = 'https://github.com/owner/repo/pull/12'
    expect(parseEvent({ type: 'pr_review', pr, text: 'x' }).pr).toBe(pr)
  })

  test.each([
    [null, 'body must be a JSON object'],
    [[1], 'body must be a JSON object'],
    [{ text: 'x' }, 'invalid type'],
    [{ type: 'Bad-Type', text: 'x' }, 'invalid type'],
    [{ type: 'ok' }, 'text is required'],
    [{ type: 'ok', text: '   ' }, 'text is required'],
    [{ type: 'ok', text: 'x'.repeat(MAX_TEXT_CHARS + 1) }, 'text is too long'],
    [{ type: 'ok', text: 'x', ticket: 'has space' }, 'invalid ticket'],
    [{ type: 'ok', text: 'x', pr: 'https://evil.example/pull/1' }, 'invalid pr'],
    [{ type: 'ok', text: 'x', meta: 'nope' }, 'meta must be an object'],
  ])('refuses %p', (body, message) => {
    expect(() => parseEvent(body)).toThrow(new EventError(message))
  })

  test('type, ticket and pr win over meta keys of the same name', () => {
    const n = toNotification(
      parseEvent({ type: 'real', ticket: 'T-1', text: 'body', meta: { type: 'fake', ticket: 'T-2', extra: 'y' } }),
    )
    expect(n).toEqual({
      method: 'notifications/claude/channel',
      params: { content: 'body', meta: { type: 'real', ticket: 'T-1', extra: 'y' } },
    })
  })
})

describe('agent messages', () => {
  test('the sender is the given agent name, never a value from the arguments', () => {
    expect(buildAgentMessage('john', { to: 'sofia', text: 'hi', from: 'mallory' })).toEqual({
      from: 'john',
      to: 'sofia',
      text: 'hi',
    })
  })

  test.each([
    [{ to: 'john', text: 'hi' }, 'an agent cannot message itself'],
    [{ to: 'Sofia', text: 'hi' }, 'to must be an agent name from the roster, for example "sofia"'],
    [{ to: '../x', text: 'hi' }, 'to must be an agent name from the roster, for example "sofia"'],
    [{ text: 'hi' }, 'to must be an agent name from the roster, for example "sofia"'],
    [{ to: 'sofia', text: '' }, 'text is required'],
    [{ to: 'sofia', text: 'x'.repeat(MAX_TEXT_CHARS + 1) }, 'text is too long'],
  ])('refuses %p', (args, message) => {
    expect(() => buildAgentMessage('john', args)).toThrow(new EventError(message))
  })

  test('isLocalUrl allows only http on this machine', () => {
    expect(isLocalUrl('http://127.0.0.1:8790/agent-message')).toBe(true)
    expect(isLocalUrl('http://localhost:8790/agent-message')).toBe(true)
    expect(isLocalUrl('https://127.0.0.1:8790/agent-message')).toBe(false)
    expect(isLocalUrl('http://example.com/agent-message')).toBe(false)
    expect(isLocalUrl('http://127.0.0.1.nip.io/agent-message')).toBe(false)
    expect(isLocalUrl('not a url')).toBe(false)
  })
})
