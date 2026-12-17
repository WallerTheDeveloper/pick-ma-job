// Telegram Bot API, for the bots of agents that aren't running. The dispatcher looks at a stopped
// agent's bot for messages from the human without taking them, so the agent's Telegram plugin
// still receives them once the dispatcher has started it. Telegram keeps a message for up to
// 24 hours until a getUpdates call with a higher offset confirms it
// (https://core.telegram.org/bots/api#getupdates).
//
// Never call this for a running agent: its plugin is that bot's only poller, and a second
// getUpdates caller makes Telegram answer one of them with 409 Conflict.

import { readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { AGENT_NAME } from '../../channel/src/core.ts'
import { parseEnvFile } from './config.ts'

const TIMEOUT_MS = 10_000
const BOT_TOKEN = /^[0-9]{1,20}:[A-Za-z0-9_-]{20,100}$/
const CLEAR = /^\/clear(@[A-Za-z0-9_]{1,64})?$/i

type Json = Record<string, any>

/** What waits on a stopped agent's bot. */
export type Pending = {
  /** The highest update_id: confirming it drops every waiting update. */
  lastId: number
  /** How many updates come from the human. */
  fromHuman: number
  /** Every update from the human is the text message /clear. */
  onlyClear: boolean
}

export type TelegramPort = {
  /** null when the agent has no bot token, or nothing waits. Throws when Telegram can't answer. */
  pending(agent: string): Promise<Pending | null>
  /** Drops every update up to and including lastId. */
  confirm(agent: string, lastId: number): Promise<void>
  /** Sends the human a message from the agent's bot. */
  tell(agent: string, text: string): Promise<void>
}

export class TelegramError extends Error {}

function senderOf(update: Json): string | null {
  for (const [key, value] of Object.entries(update)) {
    if (key === 'update_id' || typeof value !== 'object' || value === null) continue
    const id = value.from?.id ?? value.user?.id
    if (typeof id === 'number' || typeof id === 'string') return String(id)
  }
  return null
}

/** Sums up getUpdates results for one bot. null when there are none. */
export function summarize(updates: Json[], humanId: string): Pending | null {
  if (updates.length === 0) return null
  let lastId = 0
  let fromHuman = 0
  let onlyClear = true
  for (const update of updates) {
    if (typeof update.update_id === 'number') lastId = Math.max(lastId, update.update_id)
    if (senderOf(update) !== humanId) continue
    fromHuman++
    const text = update.message?.text
    if (typeof text !== 'string' || !CLEAR.test(text.trim())) onlyClear = false
  }
  return { lastId, fromHuman, onlyClear: fromHuman > 0 && onlyClear }
}

/** Reads TELEGRAM_BOT_TOKEN from ~/.config/pmj-agents/telegram/<agent>/.env, a mode 600 file. */
export function botTokenReader(telegramDir: string): (agent: string) => string | null {
  return (agent) => {
    if (!AGENT_NAME.test(agent)) return null
    const path = join(telegramDir, agent, '.env')
    try {
      if ((statSync(path).mode & 0o077) !== 0) return null
      const token = parseEnvFile(readFileSync(path, 'utf8')).TELEGRAM_BOT_TOKEN ?? ''
      return BOT_TOKEN.test(token) ? token : null
    } catch {
      return null
    }
  }
}

export class Telegram implements TelegramPort {
  constructor(
    private readonly humanId: string,
    private readonly tokenFor: (agent: string) => string | null,
    private readonly fetchImpl: typeof fetch = fetch,
    private readonly base = 'https://api.telegram.org',
  ) {}

  /** Calls a Bot API method. Errors never include the URL, which holds the token. */
  private async call(token: string, method: string, body: Json): Promise<any> {
    let response: Response
    try {
      response = await this.fetchImpl(`${this.base}/bot${token}/${method}`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(TIMEOUT_MS),
      })
    } catch (err) {
      throw new TelegramError(`Telegram ${method} failed: ${err instanceof Error ? err.name : 'network error'}`)
    }
    let data: Json = {}
    try {
      data = (await response.json()) as Json
    } catch {}
    if (!response.ok || data.ok !== true) {
      throw new TelegramError(`Telegram ${method} failed (${response.status}): ${String(data.description ?? '').slice(0, 200)}`)
    }
    return data.result
  }

  async pending(agent: string): Promise<Pending | null> {
    const token = this.tokenFor(agent)
    if (!token) return null
    // No offset: only unconfirmed updates come back, and none gets confirmed. No allowed_updates:
    // Telegram would keep that setting for the plugin's own calls.
    const result = await this.call(token, 'getUpdates', { timeout: 0, limit: 100 })
    return summarize(Array.isArray(result) ? result : [], this.humanId)
  }

  async confirm(agent: string, lastId: number): Promise<void> {
    const token = this.tokenFor(agent)
    if (!token) return
    await this.call(token, 'getUpdates', { offset: lastId + 1, timeout: 0, limit: 1 })
  }

  async tell(agent: string, text: string): Promise<void> {
    const token = this.tokenFor(agent)
    if (!token) return
    await this.call(token, 'sendMessage', { chat_id: this.humanId, text })
  }
}
