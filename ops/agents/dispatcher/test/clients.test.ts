import { describe, expect, test } from 'bun:test'
import { GITHUB_API_VERSION } from '../../github/app.ts'
import { GitHub, humanFeedback, type Feedback } from '../src/github.ts'
import { Notion, NOTION_VERSION, parsePage } from '../src/notion.ts'

type Call = { url: string; method: string; headers: Record<string, string>; body: unknown }

function fakeFetch(route: (call: Call) => { status?: number; json: unknown }): { fetch: typeof fetch; calls: Call[] } {
  const calls: Call[] = []
  const impl = async (input: string | URL | Request, init?: RequestInit): Promise<Response> => {
    const headers = Object.fromEntries(new Headers(init?.headers).entries())
    const call = { url: String(input), method: init?.method ?? 'GET', headers, body: init?.body ? JSON.parse(String(init.body)) : undefined }
    calls.push(call)
    const { status = 200, json } = route(call)
    return new Response(JSON.stringify(json), { status })
  }
  return { fetch: impl as typeof fetch, calls }
}

export function notionPage(overrides: Record<string, unknown> = {}): Record<string, any> {
  return {
    object: 'page',
    id: 'p1',
    last_edited_by: { object: 'user', id: 'human-1' },
    properties: {
      Name: { type: 'title', title: [{ plain_text: 'T01 ' }, { plain_text: 'Hero' }] },
      'Ticket ID': { type: 'unique_id', unique_id: { prefix: 'PMJ', number: 3 } },
      Origin: { type: 'select', select: { name: 'Agent' } },
      Status: { type: 'status', status: { name: 'Approved' } },
      'Depends on': { type: 'relation', relation: [{ id: 'p0' }], has_more: false },
      Plan: { type: 'select', select: { name: 'v2.0.0-landing' } },
      Touches: { type: 'rich_text', rich_text: [{ plain_text: 'frontend/src\n- api/routes' }] },
      'PR link': { type: 'url', url: null },
    },
    ...overrides,
  }
}

describe('Notion', () => {
  test('parsePage reads every ticket property', () => {
    expect(parsePage(notionPage())).toEqual({
      ticket: {
        id: 'p1',
        number: 3,
        name: 'T01 Hero',
        origin: 'Agent',
        status: 'Approved',
        plan: 'v2.0.0-landing',
        touches: ['frontend/src', 'api/routes'],
        dependsOn: ['p0'],
        dependsOnMore: false,
        prLink: null,
      },
      lastEditedBy: 'human-1',
    })
    const empty = parsePage({ object: 'page', id: 'p2', properties: {} })
    expect(empty.ticket).toMatchObject({ number: null, origin: null, status: null, touches: [], dependsOn: [] })
    expect(empty.lastEditedBy).toBeNull()
  })

  test('tickets() pages through the data source with the pinned version and skips trashed pages', async () => {
    const { fetch, calls } = fakeFetch((call) => {
      const body = call.body as { start_cursor?: string }
      return body.start_cursor
        ? { json: { results: [notionPage({ id: 'p2' }), notionPage({ id: 'p3', in_trash: true })], has_more: false } }
        : { json: { results: [notionPage()], has_more: true, next_cursor: 'c2' } }
    })
    const pages = await new Notion('tok', [], fetch, 'https://n').tickets('ds-1')
    expect(pages.map((p) => p.ticket.id)).toEqual(['p1', 'p2'])
    expect(calls[0]).toMatchObject({ url: 'https://n/v1/data_sources/ds-1/query', method: 'POST' })
    expect(calls[0]!.headers['notion-version']).toBe(NOTION_VERSION)
    expect(calls[0]!.headers.authorization).toBe('Bearer tok')
    expect(calls[1]!.body).toEqual({ page_size: 100, start_cursor: 'c2' })
  })

  test('editorOf: the bot is the integration, persons are the human, other bots are other', async () => {
    const { fetch, calls } = fakeFetch((call) => {
      if (call.url.endsWith('/v1/users/me')) return { json: { id: 'bot-1', type: 'bot' } }
      if (call.url.endsWith('/v1/users/person-1')) return { json: { id: 'person-1', type: 'person' } }
      if (call.url.endsWith('/v1/users/bot-2')) return { json: { id: 'bot-2', type: 'bot' } }
      return { status: 404, json: { message: 'not found' } }
    })
    const notion = new Notion('tok', [], fetch, 'https://n')
    expect(await notion.editorOf('bot1')).toBe('integration')
    expect(await notion.editorOf('person-1')).toBe('human')
    expect(await notion.editorOf('person-1')).toBe('human')
    expect(await notion.editorOf('bot-2')).toBe('other')
    expect(await notion.editorOf(null)).toBe('other')
    await expect(notion.editorOf('ghost')).rejects.toThrow('404')
    expect(calls.filter((c) => c.url.endsWith('/person-1'))).toHaveLength(1)
  })

  test('editorOf with an allowlist needs no user lookups', async () => {
    const { fetch, calls } = fakeFetch(() => ({ json: { id: 'bot-1' } }))
    const notion = new Notion('tok', ['AAAA-bbbb'], fetch, 'https://n')
    expect(await notion.editorOf('aaaabbbb')).toBe('human')
    expect(await notion.editorOf('someone-else')).toBe('other')
    expect(calls).toHaveLength(1)
  })

  test('setStatus and comment send the documented bodies', async () => {
    const { fetch, calls } = fakeFetch(() => ({ json: {} }))
    const notion = new Notion('tok', [], fetch, 'https://n')
    await notion.setStatus('p1', 'Ready For Review')
    await notion.comment('p1', 'x'.repeat(2500))
    expect(calls[0]).toMatchObject({
      url: 'https://n/v1/pages/p1',
      method: 'PATCH',
      body: { properties: { Status: { status: { name: 'Ready For Review' } } } },
    })
    const comment = calls[1]!.body as { parent: unknown; rich_text: { text: { content: string } }[] }
    expect(comment.parent).toEqual({ page_id: 'p1' })
    expect(comment.rich_text[0]!.text.content.length).toBe(2000)
  })

  test('errors carry the status and Notion message, never the token', async () => {
    const { fetch } = fakeFetch(() => ({ status: 401, json: { message: 'API token is invalid.' } }))
    const error = await new Notion('secret-token', [], fetch, 'https://n').me().catch((e: Error) => e)
    expect(String(error)).toContain('401')
    expect(String(error)).toContain('API token is invalid.')
    expect(String(error)).not.toContain('secret-token')
  })
})

describe('GitHub', () => {
  const auth = { login: 'pmj-agents[bot]', token: async () => 'tok' }

  test('pullForBranch asks for the head branch and returns the newest PR', async () => {
    const { fetch, calls } = fakeFetch(() => ({
      json: [
        { number: 4, state: 'closed', merged_at: '2026-12-01T00:00:00Z', html_url: 'u4', base: { ref: 'release/v2.0.0' } },
        { number: 9, state: 'open', merged_at: null, html_url: 'u9', base: { ref: 'release/v2.0.0' } },
      ],
    }))
    const gh = new GitHub(auth, 'Owner', 'repo', fetch, 'https://g')
    expect(await gh.pullForBranch('agent/pmj-3-hero')).toEqual({ number: 9, state: 'open', merged: false, url: 'u9', base: 'release/v2.0.0' })
    expect(calls[0]!.url).toBe('https://g/repos/Owner/repo/pulls?state=all&head=Owner%3Aagent%2Fpmj-3-hero&per_page=10')
    expect(calls[0]!.headers['x-github-api-version']).toBe(GITHUB_API_VERSION)
    expect(calls[0]!.headers.authorization).toBe('Bearer tok')
  })

  test('pullForBranch returns null without a PR', async () => {
    const { fetch } = fakeFetch(() => ({ json: [] }))
    expect(await new GitHub(auth, 'o', 'r', fetch, 'https://g').pullForBranch('agent/pmj-1-x')).toBeNull()
  })

  test('feedback reads comments, reviews and review comments, all pages', async () => {
    const user = { login: 'human', type: 'User' }
    const { fetch, calls } = fakeFetch((call) => {
      if (call.url.includes('/issues/5/comments')) {
        const page = Number(new URL(call.url).searchParams.get('page'))
        const count = page === 1 ? 100 : 1
        return { json: Array.from({ length: count }, (_, i) => ({ id: page * 1000 + i, user, author_association: 'OWNER', body: 'c' })) }
      }
      if (call.url.includes('/pulls/5/reviews')) return { json: [{ id: 7, user, author_association: 'OWNER', body: '', state: 'CHANGES_REQUESTED' }] }
      return { json: [{ id: 8, user, author_association: 'OWNER', body: 'fix', path: 'a.ts', line: 3 }] }
    })
    const items = await new GitHub(auth, 'o', 'r', fetch, 'https://g').feedback(5)
    expect(items).toHaveLength(103)
    expect(items.find((i) => i.key === 'r7')?.state).toBe('CHANGES_REQUESTED')
    expect(items.find((i) => i.key === 'rc8')?.body).toBe('a.ts:3: fix')
    expect(calls.filter((c) => c.url.includes('/issues/5/comments'))).toHaveLength(2)
  })

  test('humanFeedback keeps only people who can write to the repo, not the agents', () => {
    const item = (overrides: Partial<Feedback>): Feedback => ({
      key: 'c1',
      author: 'human',
      authorType: 'User',
      association: 'OWNER',
      body: 'please rename',
      url: 'u',
      state: null,
      ...overrides,
    })
    const items = [
      item({ key: 'c1' }),
      item({ key: 'c2', author: 'PMJ-Agents[bot]' }),
      item({ key: 'c3', authorType: 'Bot', author: 'ci[bot]' }),
      item({ key: 'c4', association: 'NONE', author: 'stranger' }),
      item({ key: 'r5', body: '', state: 'APPROVED' }),
      item({ key: 'r6', body: '', state: 'CHANGES_REQUESTED' }),
      item({ key: 'r7', state: 'PENDING' }),
      item({ key: 'c8', author: 'teammate', association: 'COLLABORATOR' }),
    ]
    expect(humanFeedback(items, 'pmj-agents[bot]').map((i) => i.key)).toEqual(['c1', 'r6', 'c8'])
    expect(humanFeedback(items, 'pmj-agents[bot]', ['human']).map((i) => i.key)).toEqual(['c1', 'r6'])
  })
})
