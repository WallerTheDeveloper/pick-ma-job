// Reads the dispatcher's settings: the roster (ops/agents/agents.toml), the secrets file
// (~/.config/pmj-agents/.env), the events secret and the repo's GitHub remote.
// Secrets come only from files with mode 600, never from argv or the environment.

import { readFileSync, statSync } from 'node:fs'
import { homedir } from 'node:os'
import { join, resolve } from 'node:path'
import { AGENT_NAME } from '../../channel/src/core.ts'

export const MIN_SECRET_CHARS = 32
export const RELEASE_BRANCH = /^release\/[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/
const PLAN_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/
const NOTION_ID = /^[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}$/i

export class ConfigError extends Error {}

export type RosterAgent = {
  name: string
  display: string
  skill: string
  port: number | null
  notion: boolean
  github: boolean
}

export type Roster = {
  agents: Map<string, RosterAgent>
  plans: Record<string, string>
  /** The dispatcher's own HTTP port on 127.0.0.1. */
  port: number
  /** Notion data source of the Tickets database. */
  dataSource: string
  /** Notion data source of the Decisions database; null when not set. */
  decisionsSource: string | null
  /** Developer slots, in the order they are handed tickets. */
  developers: string[]
  productOwner: string
  lead: string
}

export type DispatcherConfig = Roster & {
  repo: string
  slotsDir: string
  /** The agents' own worktrees, ~/pmj/agents/<name>. */
  agentsDir: string
  stateFile: string
  notionToken: string
  githubToken: string
  /** Empty: every Notion person counts as the human. */
  humanNotionIds: string[]
  /** Empty: every repo owner, member or collaborator except the machine account counts. */
  humanGithubLogins: string[]
  secret: string
  owner: string
  repoName: string
  intervalMs: number
  /** false when PMJ_MANAGE_AGENTS=0: the dispatcher then only delivers events. */
  manageAgents: boolean
  /** ops/agents/launch.sh, which starts, clears and stops agents. */
  launch: string
  /** Where claude/hooks/activity.sh writes whether each session is busy or idle. */
  activityDir: string
  /** Holds each agent's <name>/.env with its bot token. */
  telegramDir: string
  /** The human's Telegram user id; null when setup hasn't stored it. */
  humanTelegramId: string | null
  /** Stop an agent idle this long; 0: never. */
  idleStopMs: number
  /** How often sessions are looked after: events, clears, idle stops, Telegram. */
  maintainMs: number
}

function isPort(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 1024 && value <= 65535
}

function table(value: unknown, what: string): Record<string, unknown> {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) throw new ConfigError(`${what} must be a table`)
  return value as Record<string, unknown>
}

/** Parses agents.toml: [[agent]] entries, [plans] and [dispatcher]. */
export function parseRoster(text: string): Roster {
  let data: Record<string, unknown>
  try {
    data = Bun.TOML.parse(text) as Record<string, unknown>
  } catch (err) {
    throw new ConfigError(`agents.toml is not valid TOML: ${(err as Error).message}`)
  }

  const entries = data.agent
  if (!Array.isArray(entries) || entries.length === 0) throw new ConfigError('agents.toml has no [[agent]] entries')
  const agents = new Map<string, RosterAgent>()
  for (const raw of entries) {
    const entry = table(raw, '[[agent]]')
    const name = entry.name
    if (typeof name !== 'string' || !AGENT_NAME.test(name)) throw new ConfigError(`agent name ${String(name)} is invalid`)
    if (agents.has(name)) throw new ConfigError(`agent ${name} appears twice`)
    if (entry.port !== undefined && !isPort(entry.port)) throw new ConfigError(`agent ${name}: port must be 1024-65535`)
    agents.set(name, {
      name,
      display: typeof entry.display === 'string' ? entry.display : name,
      skill: typeof entry.skill === 'string' ? entry.skill : '',
      port: isPort(entry.port) ? entry.port : null,
      notion: entry.notion === true,
      github: entry.github === true,
    })
  }

  const plans: Record<string, string> = {}
  for (const [plan, branch] of Object.entries(table(data.plans ?? {}, '[plans]'))) {
    if (!PLAN_NAME.test(plan)) throw new ConfigError(`plan name ${plan} is invalid`)
    if (typeof branch !== 'string' || !RELEASE_BRANCH.test(branch)) {
      throw new ConfigError(`plan ${plan}: branch must be release/<name>`)
    }
    plans[plan] = branch
  }

  const section = table(data.dispatcher, '[dispatcher]')
  if (!isPort(section.port)) throw new ConfigError('[dispatcher] port must be 1024-65535')
  const port = section.port
  if (typeof section.notion_data_source !== 'string' || !NOTION_ID.test(section.notion_data_source)) {
    throw new ConfigError('[dispatcher] notion_data_source must be the Tickets data source id')
  }
  const decisions = section.decisions_data_source
  if (decisions !== undefined && (typeof decisions !== 'string' || !NOTION_ID.test(decisions))) {
    throw new ConfigError('[dispatcher] decisions_data_source must be the Decisions data source id')
  }

  const agentNamed = (name: unknown, what: string): RosterAgent => {
    const agent = typeof name === 'string' ? agents.get(name) : undefined
    if (!agent) throw new ConfigError(`[dispatcher] ${what}: ${String(name)} is not an agent in the roster`)
    if (agent.port === null) throw new ConfigError(`[dispatcher] ${what}: agent ${agent.name} has no port`)
    if (agent.port === port) throw new ConfigError(`agent ${agent.name} uses the dispatcher's port ${port}`)
    return agent
  }
  if (!Array.isArray(section.developers) || section.developers.length === 0) {
    throw new ConfigError('[dispatcher] developers must list at least one agent')
  }
  const developers = section.developers.map((name) => {
    const agent = agentNamed(name, 'developers')
    if (!agent.github || !agent.notion) throw new ConfigError(`[dispatcher] developer ${agent.name} needs github = true and notion = true`)
    return agent.name
  })
  if (new Set(developers).size !== developers.length) throw new ConfigError('[dispatcher] developers lists an agent twice')
  const po = agentNamed(section.product_owner, 'product_owner')
  if (!po.github || !po.notion) throw new ConfigError(`[dispatcher] product owner ${po.name} needs github = true and notion = true`)
  const lead = agentNamed(section.lead, 'lead')

  return {
    agents,
    plans,
    port,
    dataSource: section.notion_data_source,
    decisionsSource: decisions ?? null,
    developers,
    productOwner: po.name,
    lead: lead.name,
  }
}

/** KEY=value lines; the last line for a key wins, like ops/agents/notion-mcp/run.sh. */
export function parseEnvFile(text: string): Record<string, string> {
  const values: Record<string, string> = {}
  for (const line of text.split(/\r?\n/)) {
    const match = /^([A-Za-z_][A-Za-z0-9_]*)=(.*)$/.exec(line)
    if (match) values[match[1]!] = match[2]!.trim()
  }
  return values
}

/** https://github.com/o/r(.git) or git@github.com:o/r(.git) -> { owner, repo }. */
export function parseRemote(url: string): { owner: string; repo: string } {
  const match = /^(?:https:\/\/(?:[^@/]+@)?github\.com\/|git@github\.com:|ssh:\/\/git@github\.com\/)([\w.-]+)\/([\w.-]+?)(?:\.git)?\/?$/.exec(
    url.trim(),
  )
  if (!match) throw new ConfigError(`origin is not a GitHub repository: ${url.trim()}`)
  return { owner: match[1]!, repo: match[2]! }
}

function list(value: string | undefined): string[] {
  return (value ?? '')
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
}

export type ConfigIo = {
  readFile: (path: string) => string
  fileMode: (path: string) => number
  originUrl: (repo: string) => string
}

const realIo: ConfigIo = {
  readFile: (path) => readFileSync(path, 'utf8'),
  fileMode: (path) => statSync(path).mode,
  originUrl: (repo) => {
    const proc = Bun.spawnSync(['git', '-C', repo, 'remote', 'get-url', 'origin'], { stderr: 'pipe' })
    if (proc.exitCode !== 0) throw new ConfigError(`cannot read the origin remote of ${repo}`)
    return proc.stdout.toString()
  },
}

function readPrivate(io: ConfigIo, path: string, what: string): string {
  let mode: number
  let text: string
  try {
    mode = io.fileMode(path)
    text = io.readFile(path)
  } catch {
    throw new ConfigError(`cannot read ${what} ${path}`)
  }
  if ((mode & 0o077) !== 0) throw new ConfigError(`${what} ${path} must be readable by its owner only (chmod 600)`)
  return text
}

export function loadConfig(env: Record<string, string | undefined>, io: ConfigIo = realIo): DispatcherConfig {
  const home = env.HOME || homedir()
  const here = resolve(import.meta.dir, '..', '..')
  const rosterPath = env.PMJ_ROSTER || join(here, 'agents.toml')
  let rosterText: string
  try {
    rosterText = io.readFile(rosterPath)
  } catch {
    throw new ConfigError(`cannot read the roster ${rosterPath}`)
  }
  const roster = parseRoster(rosterText)

  const configDir = env.PMJ_CONFIG_DIR || join(home, '.config', 'pmj-agents')
  const secrets = parseEnvFile(readPrivate(io, join(configDir, '.env'), 'the secrets file'))
  const notionToken = secrets.NOTION_TOKEN ?? ''
  const githubToken = secrets.GH_TOKEN ?? ''
  if (!notionToken) throw new ConfigError(`no NOTION_TOKEN in ${join(configDir, '.env')}`)
  if (!githubToken) throw new ConfigError(`no GH_TOKEN in ${join(configDir, '.env')}`)

  const secretPath = env.PMJ_EVENTS_SECRET_FILE || join(configDir, 'events-secret')
  const secret = readPrivate(io, secretPath, 'the events secret file').trim()
  if (secret.length < MIN_SECRET_CHARS || /\s/.test(secret)) {
    throw new ConfigError(`the secret in ${secretPath} must be one line of at least ${MIN_SECRET_CHARS} characters`)
  }

  const repo = env.PMJ_REPO || join(home, 'pmj', 'repo')
  const { owner, repo: repoName } = parseRemote(io.originUrl(repo))
  const intervalText = env.PMJ_POLL_SECONDS || '60'
  if (!/^[0-9]+$/.test(intervalText) || Number(intervalText) < 30) {
    throw new ConfigError('PMJ_POLL_SECONDS must be a whole number of at least 30')
  }
  const idleText = env.PMJ_IDLE_STOP_MINUTES || '60'
  if (!/^[0-9]{1,6}$/.test(idleText)) throw new ConfigError('PMJ_IDLE_STOP_MINUTES must be a whole number (0: never)')
  const maintainText = env.PMJ_WAKE_SECONDS || '10'
  if (!/^[0-9]{1,6}$/.test(maintainText) || Number(maintainText) < 5) {
    throw new ConfigError('PMJ_WAKE_SECONDS must be a whole number of at least 5')
  }
  const manage = env.PMJ_MANAGE_AGENTS ?? '1'
  if (manage !== '0' && manage !== '1') throw new ConfigError('PMJ_MANAGE_AGENTS must be 0 or 1')
  let humanTelegramId: string | null = null
  try {
    const id = io.readFile(join(configDir, 'telegram-user-id')).trim()
    if (/^[0-9]{1,20}$/.test(id)) humanTelegramId = id
  } catch {}
  const stateDir = env.PMJ_STATE_DIR || join(home, '.local', 'state', 'pmj-agents')

  return {
    ...roster,
    repo,
    slotsDir: env.PMJ_SLOTS_DIR || join(home, 'pmj', 'slots'),
    agentsDir: env.PMJ_AGENTS_DIR || join(home, 'pmj', 'agents'),
    stateFile: join(stateDir, 'state.json'),
    notionToken,
    githubToken,
    humanNotionIds: list(secrets.NOTION_HUMAN_USER_IDS),
    humanGithubLogins: list(secrets.GITHUB_HUMAN_LOGINS).map((login) => login.toLowerCase()),
    secret,
    owner,
    repoName,
    intervalMs: Number(intervalText) * 1000,
    manageAgents: manage === '1',
    launch: env.PMJ_LAUNCH || join(here, 'launch.sh'),
    activityDir: join(stateDir, 'activity'),
    telegramDir: join(configDir, 'telegram'),
    humanTelegramId,
    idleStopMs: Number(idleText) * 60_000,
    maintainMs: Number(maintainText) * 1000,
  }
}
