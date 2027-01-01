// pmj-dispatcher: polls Notion and GitHub and hands ticket work to the agent team. No LLM.
//
//   bun src/main.ts           run: poll every PMJ_POLL_SECONDS (default 60), look after the agents'
//                             sessions every PMJ_WAKE_SECONDS (default 10), serve 127.0.0.1:<port>
//   bun src/main.ts --check   check the settings, tokens and hook, print what was found, exit

import { AppAuth, AppError } from '../../github/app.ts'
import { ConfigError, loadConfig } from './config.ts'
import { Launcher } from './control.ts'
import { Dispatcher, httpTransport } from './dispatcher.ts'
import { Git } from './git.ts'
import { GitHub } from './github.ts'
import { makeHandler } from './http.ts'
import { Notion } from './notion.ts'
import { loadState, saveState } from './state.ts'
import { botTokenReader, Telegram } from './telegram.ts'

const TURN_TICK_MS = 1_000

function log(line: string): void {
  process.stderr.write(`${new Date().toISOString()} ${line}\n`)
}

function fail(line: string): never {
  log(`pmj-dispatcher: ${line}`)
  process.exit(1)
}

async function main(argv: string[]): Promise<void> {
  const checkOnly = argv.includes('--check')
  let config
  let app
  try {
    config = loadConfig(process.env)
    app = AppAuth.load(config.githubAppDir)
  } catch (err) {
    if (err instanceof ConfigError || err instanceof AppError) fail(err.message)
    throw err
  }

  const git = new Git(config.repo)
  const hookProblem = await git.hooksProblem()
  if (hookProblem) fail(hookProblem)

  const notion = new Notion(config.notionToken, config.humanNotionIds)
  const github = new GitHub(app, config.owner, config.repoName)
  const login = github.login()
  let botId: string
  try {
    botId = await notion.me()
    await github.check()
  } catch (err) {
    fail(`token check failed: ${(err as Error).message}`)
  }

  if (checkOnly) {
    let tickets
    try {
      tickets = await notion.tickets(config.dataSource)
    } catch (err) {
      fail(`reading the Tickets data source failed: ${(err as Error).message}`)
    }
    process.stdout.write(
      [
        `Notion integration user: ${botId}`,
        `Tickets in the data source: ${tickets.length}`,
        `GitHub account: ${login} on ${config.owner}/${config.repoName}`,
        `Developers: ${config.developers.join(', ')}; product owner: ${config.productOwner}; alerts to: ${config.lead}`,
        `Plans: ${Object.entries(config.plans).map(([plan, branch]) => `${plan} -> ${branch}`).join(', ') || 'none'}`,
        `State file: ${config.stateFile}`,
        config.manageAgents
          ? `Agent sessions: started on demand, stopped after ${config.idleStopMs > 0 ? `${config.idleStopMs / 60_000} minutes idle` : 'never'}; Telegram wake-up ${config.humanTelegramId ? 'on' : 'off (no telegram-user-id)'}`
          : 'Agent sessions: not managed (PMJ_MANAGE_AGENTS=0)',
        'OK',
      ].join('\n') + '\n',
    )
    return
  }

  const ports = new Map<string, number>()
  for (const agent of config.agents.values()) if (agent.port !== null) ports.set(agent.name, agent.port)
  const stateFile = config.stateFile
  const displays: Record<string, string> = {}
  for (const agent of config.agents.values()) displays[agent.name] = agent.display
  const control = config.manageAgents ? new Launcher(config.launch, config.activityDir) : undefined
  const telegram =
    control && config.humanTelegramId ? new Telegram(config.humanTelegramId, botTokenReader(config.telegramDir)) : undefined
  const dispatcher = new Dispatcher({
    dataSource: config.dataSource,
    ...(config.decisionsSource ? { decisionsSource: config.decisionsSource } : {}),
    developers: config.developers,
    productOwner: config.productOwner,
    lead: config.lead,
    plans: config.plans,
    slotsDir: config.slotsDir,
    agentsDir: config.agentsDir,
    humanGithubLogins: config.humanGithubLogins,
    notion,
    github,
    git,
    transport: httpTransport(ports, config.secret),
    state: loadState(stateFile),
    save: (state) => saveState(stateFile, state),
    log,
    control,
    telegram,
    agents: displays,
    idleStopMs: config.idleStopMs,
  })

  const server = Bun.serve({
    hostname: '127.0.0.1',
    port: config.port,
    fetch: makeHandler({
      secret: config.secret,
      agents: new Set(ports.keys()),
      agentMessage: (from, to, text) => dispatcher.agentMessage(from, to, text),
      clearRequest: (agent) => dispatcher.clearRequest(agent),
      keepRequest: (agent) => dispatcher.keepRequest(agent),
      addBacklog: (from, title, text, estimatedMinutes) => dispatcher.addBacklog(from, title, text, estimatedMinutes),
      proposeDecision: (from, kind, title, text) => dispatcher.proposeDecision(from, kind, title, text),
    }),
  })
  log(`pmj-dispatcher on 127.0.0.1:${config.port}, polling every ${config.intervalMs / 1000} s as ${login}`)

  let timer: ReturnType<typeof setTimeout> | undefined
  let maintainTimer: ReturnType<typeof setTimeout> | undefined
  let turnTimer: ReturnType<typeof setTimeout> | undefined
  let stopping = false
  const loop = async (): Promise<void> => {
    try {
      await dispatcher.tick()
    } catch (err) {
      log(`poll failed: ${(err as Error).message}`)
    }
    if (!stopping) timer = setTimeout(loop, config.intervalMs)
  }
  const maintain = async (): Promise<void> => {
    try {
      await dispatcher.maintain()
    } catch (err) {
      log(`looking after the agents' sessions failed: ${(err as Error).message}`)
    }
    if (!stopping) maintainTimer = setTimeout(maintain, config.maintainMs)
  }
  // Look every second, so what waits for the end of an agent's turn happens right after it.
  const turns = async (): Promise<void> => {
    try {
      if (dispatcher.hasTurnWork()) await dispatcher.turnTick()
    } catch (err) {
      log(`following up on an agent's turn failed: ${(err as Error).message}`)
    }
    if (!stopping) turnTimer = setTimeout(turns, TURN_TICK_MS)
  }
  const stop = async (): Promise<void> => {
    stopping = true
    if (timer) clearTimeout(timer)
    if (maintainTimer) clearTimeout(maintainTimer)
    if (turnTimer) clearTimeout(turnTimer)
    server.stop()
    await dispatcher.serialize(async () => undefined)
    log('pmj-dispatcher stopped')
    process.exit(0)
  }
  process.on('SIGTERM', stop)
  process.on('SIGINT', stop)
  await loop()
  if (control) {
    void turns()
    await maintain()
  }
}

await main(process.argv.slice(2))
