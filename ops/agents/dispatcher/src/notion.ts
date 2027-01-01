// Notion API client for the Tickets data source. Acts as the "PMJ agents" integration.

import { parseTouches, type Editor, type Ticket } from './rules.ts'

/** Pinned. 2026-12-01 trims query results to the title unless filter_properties is given. */
export const NOTION_VERSION = '2026-03-11'
const TIMEOUT_MS = 30_000
const MAX_TEXT = 2000
/** Notion takes at most 100 blocks in one request. */
const MAX_BLOCKS = 100

/** Property names of the Tickets database (see _bmad/custom/ticketing-store-config.toml). */
export const PROPS = {
  name: 'Name',
  ticketId: 'Ticket ID',
  origin: 'Origin',
  status: 'Status',
  dependsOn: 'Depends on',
  plan: 'Plan',
  touches: 'Touches',
  prLink: 'PR link',
  estimatedTime: 'Estimated time (min)',
} as const

/** Property names of the Decisions database. "No" is its unique ID: D-<No>. */
export const DECISION_PROPS = {
  name: 'Decision',
  number: 'No',
  status: 'Status',
  source: 'Source',
} as const

export type DecisionPage = {
  id: string
  number: number | null
  name: string
  status: string | null
  lastEditedBy: string | null
}

export function decisionRef(page: { id: string; number: number | null }): string {
  return page.number === null ? page.id : `D-${page.number}`
}

export class NotionError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message)
  }
}

export type TicketPage = { ticket: Ticket; lastEditedBy: string | null }

type Json = Record<string, any>

function plain(items: unknown): string {
  return Array.isArray(items) ? items.map((item: Json) => (typeof item?.plain_text === 'string' ? item.plain_text : '')).join('') : ''
}

/** A page from the Tickets data source -> Ticket. Missing properties become null or empty. */
export function parsePage(page: Json): TicketPage {
  const props: Json = page.properties ?? {}
  const number = props[PROPS.ticketId]?.unique_id?.number
  const relation = props[PROPS.dependsOn]?.relation
  return {
    ticket: {
      id: String(page.id),
      number: typeof number === 'number' ? number : null,
      name: plain(props[PROPS.name]?.title).trim(),
      origin: props[PROPS.origin]?.select?.name ?? null,
      status: props[PROPS.status]?.status?.name ?? null,
      plan: props[PROPS.plan]?.select?.name ?? null,
      touches: parseTouches(plain(props[PROPS.touches]?.rich_text)),
      dependsOn: Array.isArray(relation) ? relation.map((item: Json) => String(item.id)) : [],
      dependsOnMore: props[PROPS.dependsOn]?.has_more === true,
      prLink: props[PROPS.prLink]?.url ?? null,
    },
    lastEditedBy: typeof page.last_edited_by?.id === 'string' ? page.last_edited_by.id : null,
  }
}

/** A page from the Decisions data source -> DecisionPage. */
export function parseDecision(page: Json): DecisionPage {
  const props: Json = page.properties ?? {}
  const number = props[DECISION_PROPS.number]?.unique_id?.number
  return {
    id: String(page.id),
    number: typeof number === 'number' ? number : null,
    name: plain(props[DECISION_PROPS.name]?.title).trim(),
    status: props[DECISION_PROPS.status]?.select?.name ?? null,
    lastEditedBy: typeof page.last_edited_by?.id === 'string' ? page.last_edited_by.id : null,
  }
}

function textBlocks(body: string): Json[] {
  return paragraphs(body).map((content) => ({
    object: 'block',
    type: 'paragraph',
    paragraph: { rich_text: [{ type: 'text', text: { content } }] },
  }))
}

/** Text -> paragraphs of at most 2000 characters, Notion's limit for one rich text item. */
export function paragraphs(text: string): string[] {
  const out: string[] = []
  for (const part of text.split(/\n{2,}/)) {
    const trimmed = part.trim()
    for (let i = 0; i < trimmed.length; i += MAX_TEXT) out.push(trimmed.slice(i, i + MAX_TEXT))
  }
  return out.slice(0, MAX_BLOCKS)
}

export function sameId(a: string, b: string): boolean {
  return a.replace(/-/g, '').toLowerCase() === b.replace(/-/g, '').toLowerCase()
}

export class Notion {
  private botId: string | null = null
  private readonly userTypes = new Map<string, string>()

  constructor(
    private readonly token: string,
    private readonly humanIds: string[] = [],
    private readonly fetchImpl: typeof fetch = fetch,
    private readonly base = 'https://api.notion.com',
  ) {}

  private async request(method: string, path: string, body?: unknown): Promise<Json> {
    const response = await this.fetchImpl(`${this.base}${path}`, {
      method,
      headers: {
        authorization: `Bearer ${this.token}`,
        'notion-version': NOTION_VERSION,
        ...(body === undefined ? {} : { 'content-type': 'application/json' }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    })
    const text = await response.text()
    if (!response.ok) {
      let reason = text.slice(0, 300)
      try {
        reason = JSON.parse(text).message ?? reason
      } catch {}
      throw new NotionError(`Notion ${method} ${path} failed (${response.status}): ${reason}`, response.status)
    }
    return JSON.parse(text) as Json
  }

  /** The integration's own bot user id. */
  async me(): Promise<string> {
    if (this.botId === null) this.botId = String((await this.request('GET', '/v1/users/me')).id)
    return this.botId
  }

  /** Every page of a data source that isn't in the trash, all pages of results. */
  private async queryAll(dataSource: string, what: string): Promise<Json[]> {
    const pages: Json[] = []
    let cursor: string | undefined
    for (let round = 0; round < 50; round++) {
      const result = await this.request('POST', `/v1/data_sources/${dataSource}/query`, {
        page_size: 100,
        ...(cursor ? { start_cursor: cursor } : {}),
      })
      for (const page of result.results ?? []) {
        if (page?.object === 'page' && page.in_trash !== true) pages.push(page)
      }
      if (!result.has_more || !result.next_cursor) return pages
      cursor = String(result.next_cursor)
    }
    throw new NotionError(`the ${what} data source has more than 5000 pages`, 0)
  }

  /** Every ticket of the Tickets data source. */
  async tickets(dataSource: string): Promise<TicketPage[]> {
    return (await this.queryAll(dataSource, 'Tickets')).map(parsePage)
  }

  /** Every row of the Decisions data source. */
  async decisions(dataSource: string): Promise<DecisionPage[]> {
    return (await this.queryAll(dataSource, 'Decisions')).map(parseDecision)
  }

  /**
   * Who a user id is: the integration itself, the human (a Notion person, or one listed in
   * NOTION_HUMAN_USER_IDS when that is set) or someone else. Throws when Notion can't say.
   */
  async editorOf(userId: string | null): Promise<Editor> {
    if (userId === null) return 'other'
    if (sameId(userId, await this.me())) return 'integration'
    if (this.humanIds.length > 0) return this.humanIds.some((id) => sameId(id, userId)) ? 'human' : 'other'
    let type = this.userTypes.get(userId)
    if (type === undefined) {
      type = String((await this.request('GET', `/v1/users/${userId}`)).type)
      this.userTypes.set(userId, type)
    }
    return type === 'person' ? 'human' : 'other'
  }

  async setStatus(pageId: string, status: string): Promise<void> {
    await this.request('PATCH', `/v1/pages/${pageId}`, {
      properties: { [PROPS.status]: { status: { name: status } } },
    })
  }

  /** Creates an Agent ticket in Draft with only a Name, a note and, when given, an estimated time. Returns the page's URL. */
  async createDraft(dataSource: string, title: string, body: string, estimatedMinutes: number | null): Promise<string> {
    const result = await this.request('POST', '/v1/pages', {
      parent: { type: 'data_source_id', data_source_id: dataSource },
      properties: {
        [PROPS.name]: { title: [{ type: 'text', text: { content: title.slice(0, MAX_TEXT) } }] },
        [PROPS.origin]: { select: { name: 'Agent' } },
        [PROPS.status]: { status: { name: 'Draft' } },
        ...(estimatedMinutes === null ? {} : { [PROPS.estimatedTime]: { number: estimatedMinutes } }),
      },
      children: textBlocks(body),
    })
    return String(result.url ?? result.id)
  }

  /** Decisions' Status is a select, not a status property. */
  async setDecisionStatus(pageId: string, status: string): Promise<void> {
    await this.request('PATCH', `/v1/pages/${pageId}`, {
      properties: { [DECISION_PROPS.status]: { select: { name: status } } },
    })
  }

  /** Adds a row to Decisions. Resolves with "D-<n> <url>", or the URL when Notion gives no number. */
  async createDecision(dataSource: string, title: string, status: string, source: string, body: string): Promise<string> {
    const result = await this.request('POST', '/v1/pages', {
      parent: { type: 'data_source_id', data_source_id: dataSource },
      properties: {
        [DECISION_PROPS.name]: { title: [{ type: 'text', text: { content: title.slice(0, MAX_TEXT) } }] },
        [DECISION_PROPS.status]: { select: { name: status } },
        [DECISION_PROPS.source]: { rich_text: [{ type: 'text', text: { content: source.slice(0, MAX_TEXT) } }] },
      },
      ...(body.trim() === '' ? {} : { children: textBlocks(body) }),
    })
    const url = String(result.url ?? result.id)
    const number = result.properties?.[DECISION_PROPS.number]?.unique_id?.number
    return typeof number === 'number' ? `D-${number} ${url}` : url
  }

  async comment(pageId: string, text: string): Promise<void> {
    await this.request('POST', '/v1/comments', {
      parent: { page_id: pageId },
      rich_text: [{ type: 'text', text: { content: text.slice(0, MAX_TEXT) } }],
    })
  }
}
