import { describe, expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { ConfigError, loadConfig, parseEnvFile, parseRemote, parseRoster, type ConfigIo } from '../src/config.ts'

const REPO_ROSTER = join(import.meta.dir, '..', '..', 'agents.toml')

const ROSTER = `
[[agent]]
name = "lead"
skill = "bmad"
port = 8801

[[agent]]
name = "sofia"
skill = "bmad-agent-po"
port = 8806
notion = true
github = true

[[agent]]
name = "amelia-1"
skill = "bmad-agent-dev"
port = 8811
notion = true
github = true

[plans]
"v2.0.0-landing" = "release/v2.0.0"

[dispatcher]
port = 8790
notion_data_source = "433012c7-399b-8184-8b3c-000b3cbe1ab4"
developers = ["amelia-1"]
product_owner = "sofia"
lead = "lead"
`

describe('parseRoster', () => {
  test('reads agents, plans and the dispatcher table', () => {
    const roster = parseRoster(ROSTER)
    expect(roster.developers).toEqual(['amelia-1'])
    expect(roster.productOwner).toBe('sofia')
    expect(roster.lead).toBe('lead')
    expect(roster.port).toBe(8790)
    expect(roster.plans).toEqual({ 'v2.0.0-landing': 'release/v2.0.0' })
    expect(roster.agents.get('amelia-1')?.port).toBe(8811)
  })

  test("the repo's agents.toml is valid", () => {
    const roster = parseRoster(readFileSync(REPO_ROSTER, 'utf8'))
    expect(roster.developers).toEqual(['amelia-1', 'amelia-2', 'amelia-3'])
    expect(roster.productOwner).toBe('sofia')
    expect(roster.lead).toBe('lead')
    const ports = [...roster.agents.values()].map((a) => a.port)
    expect(ports.every((p) => p !== null && p !== roster.port)).toBe(true)
  })

  test.each([
    ['developers = ["amelia-1"]', 'developers = ["lead"]', 'needs github = true'],
    ['developers = ["amelia-1"]', 'developers = ["nobody"]', 'not an agent'],
    ['developers = ["amelia-1"]', 'developers = []', 'at least one'],
    ['product_owner = "sofia"', 'product_owner = "lead"', 'needs github = true'],
    ['port = 8790', 'port = 8801', "dispatcher's port"],
    ['port = 8790', 'port = 80', 'port must be'],
    ['"433012c7-399b-8184-8b3c-000b3cbe1ab4"', '"nope"', 'notion_data_source'],
    ['"release/v2.0.0"', '"master"', 'release/<name>'],
  ])('refuses %s -> %s', (from, to, message) => {
    expect(() => parseRoster(ROSTER.replace(from, to))).toThrow(message)
  })

  test('refuses a roster without [dispatcher]', () => {
    expect(() => parseRoster(ROSTER.slice(0, ROSTER.indexOf('[dispatcher]')))).toThrow(ConfigError)
  })
})

describe('parseEnvFile and parseRemote', () => {
  test('the last line for a key wins; comments and junk are ignored', () => {
    expect(parseEnvFile('# c\nNOTION_TOKEN=a\nGH_TOKEN=b \nNOTION_TOKEN=c\nnot a line\n')).toEqual({ NOTION_TOKEN: 'c', GH_TOKEN: 'b' })
  })

  test.each([
    ['https://github.com/Owner/pick-ma-job.git', 'Owner', 'pick-ma-job'],
    ['https://x-access-token@github.com/Owner/repo', 'Owner', 'repo'],
    ['git@github.com:Owner/repo.git\n', 'Owner', 'repo'],
    ['ssh://git@github.com/Owner/repo.git', 'Owner', 'repo'],
  ])('%s', (url, owner, repo) => {
    expect(parseRemote(url)).toEqual({ owner, repo })
  })

  test('refuses a non-GitHub remote', () => {
    expect(() => parseRemote('https://gitlab.com/a/b')).toThrow(ConfigError)
  })
})

describe('loadConfig', () => {
  const SECRET = 'x'.repeat(40)
  function io(files: Record<string, { text: string; mode?: number }>): ConfigIo {
    return {
      readFile: (path) => {
        const file = files[path]
        if (!file) throw new Error('ENOENT')
        return file.text
      },
      fileMode: (path) => {
        const file = files[path]
        if (!file) throw new Error('ENOENT')
        return file.mode ?? 0o100600
      },
      originUrl: () => 'https://github.com/Owner/repo.git',
    }
  }
  const env = { HOME: '/h', PMJ_ROSTER: '/r/agents.toml' }
  const files = {
    '/r/agents.toml': { text: ROSTER },
    '/h/.config/pmj-agents/.env': { text: 'NOTION_TOKEN=n\nNOTION_HUMAN_USER_IDS=a, b\nGITHUB_HUMAN_LOGINS=Someone\n' },
    '/h/.config/pmj-agents/events-secret': { text: SECRET + '\n' },
  }

  test('reads everything with the default paths', () => {
    const config = loadConfig(env, io(files))
    expect(config.notionToken).toBe('n')
    expect(config.githubAppDir).toBe('/h/.config/pmj-agents/github-app')
    expect(config.humanNotionIds).toEqual(['a', 'b'])
    expect(config.humanGithubLogins).toEqual(['someone'])
    expect(config.secret).toBe(SECRET)
    expect(config.owner).toBe('Owner')
    expect(config.repoName).toBe('repo')
    expect(config.repo).toBe('/h/pmj/repo')
    expect(config.slotsDir).toBe('/h/pmj/slots')
    expect(config.agentsDir).toBe('/h/pmj/agents')
    expect(config.stateFile).toBe('/h/.local/state/pmj-agents/state.json')
    expect(config.intervalMs).toBe(60_000)
    expect(config.manageAgents).toBe(true)
    expect(config.launch.endsWith('/ops/agents/launch.sh')).toBe(true)
    expect(config.activityDir).toBe('/h/.local/state/pmj-agents/activity')
    expect(config.telegramDir).toBe('/h/.config/pmj-agents/telegram')
    expect(config.humanTelegramId).toBeNull()
    expect(config.idleStopMs).toBe(60 * 60_000)
    expect(config.maintainMs).toBe(10_000)
  })

  test('reads the session settings and the human Telegram id', () => {
    const config = loadConfig(
      { ...env, PMJ_IDLE_STOP_MINUTES: '0', PMJ_WAKE_SECONDS: '15', PMJ_MANAGE_AGENTS: '0', PMJ_LAUNCH: '/x/launch.sh', PMJ_STATE_DIR: '/s' },
      io({ ...files, '/h/.config/pmj-agents/telegram-user-id': { text: '123456789\n', mode: 0o100644 } }),
    )
    expect(config.idleStopMs).toBe(0)
    expect(config.maintainMs).toBe(15_000)
    expect(config.manageAgents).toBe(false)
    expect(config.launch).toBe('/x/launch.sh')
    expect(config.activityDir).toBe('/s/activity')
    expect(config.humanTelegramId).toBe('123456789')
    expect(() => loadConfig({ ...env, PMJ_WAKE_SECONDS: '2' }, io(files))).toThrow('PMJ_WAKE_SECONDS')
    expect(() => loadConfig({ ...env, PMJ_IDLE_STOP_MINUTES: 'x' }, io(files))).toThrow('PMJ_IDLE_STOP_MINUTES')
    expect(() => loadConfig({ ...env, PMJ_MANAGE_AGENTS: 'yes' }, io(files))).toThrow('PMJ_MANAGE_AGENTS')
  })

  test('refuses secrets files others can read, missing tokens, a short secret and a short interval', () => {
    expect(() => loadConfig(env, io({ ...files, '/h/.config/pmj-agents/.env': { text: 'NOTION_TOKEN=n', mode: 0o100644 } }))).toThrow('chmod 600')
    expect(() => loadConfig(env, io({ ...files, '/h/.config/pmj-agents/.env': { text: 'OTHER=1' } }))).toThrow('NOTION_TOKEN')
    expect(() => loadConfig(env, io({ ...files, '/h/.config/pmj-agents/events-secret': { text: 'short' } }))).toThrow('at least 32')
    expect(() => loadConfig({ ...env, PMJ_POLL_SECONDS: '5' }, io(files))).toThrow('PMJ_POLL_SECONDS')
  })
})
