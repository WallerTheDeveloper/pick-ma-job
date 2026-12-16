// pmj-dispatcher: polls Notion and GitHub and hands ticket work to the agent team. No LLM.
//
//   bun src/main.ts           run: poll every PMJ_POLL_SECONDS (default 60) and serve 127.0.0.1:<port>
//   bun src/main.ts --check   check the settings, tokens and hook, print what was found, exit

import { ConfigError, loadConfig } from './config.ts'
import { Dispatcher, httpTransport } from './dispatcher.ts'
import { Git } from './git.ts'
import { GitHub } from './github.ts'
import { makeHandler } from './http.ts'
import { Notion } from './notion.ts'
import { loadState, saveState } from './state.ts'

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
  try {
    config = loadConfig(process.env)
  } catch (err) {
    if (err instanceof ConfigError) fail(err.message)
    throw err
  }

  const git = new Git(config.repo)
  const hookProblem = await git.hooksProblem()
  if (hookProblem) fail(hookProblem)

  const notion = new Notion(config.notionToken, config.humanNotionIds)
  const github = new GitHub(config.githubToken, config.owner, config.repoName)
  let botId: string
  let login: string
  try {
    botId = await notion.me()
    login = await github.login()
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
        'OK',
      ].join('\n') + '\n',
    )
    return
  }

  const ports = new Map<string, number>()
  for (const agent of config.agents.values()) if (agent.port !== null) ports.set(agent.name, agent.port)
  const stateFile = config.stateFile
  const dispatcher = new Dispatcher({
    dataSource: config.dataSource,
    developers: config.developers,
    productOwner: config.productOwner,
    lead: config.lead,
    plans: config.plans,
    slotsDir: config.slotsDir,
    humanGithubLogins: config.humanGithubLogins,
    notion,
    github,
    git,
    transport: httpTransport(ports, config.secret),
    state: loadState(stateFile),
    save: (state) => saveState(stateFile, state),
    log,
  })

  const server = Bun.serve({
    hostname: '127.0.0.1',
    port: config.port,
    fetch: makeHandler({
      secret: config.secret,
      agents: new Set(ports.keys()),
      agentMessage: (from, to, text) => dispatcher.agentMessage(from, to, text),
    }),
  })
  log(`pmj-dispatcher on 127.0.0.1:${config.port}, polling every ${config.intervalMs / 1000} s as ${login}`)

  let timer: ReturnType<typeof setTimeout> | undefined
  let stopping = false
  const loop = async (): Promise<void> => {
    try {
      await dispatcher.tick()
    } catch (err) {
      log(`poll failed: ${(err as Error).message}`)
    }
    if (!stopping) timer = setTimeout(loop, config.intervalMs)
  }
  const stop = async (): Promise<void> => {
    stopping = true
    if (timer) clearTimeout(timer)
    server.stop()
    await dispatcher.serialize(async () => undefined)
    log('pmj-dispatcher stopped')
    process.exit(0)
  }
  process.on('SIGTERM', stop)
  process.on('SIGINT', stop)
  await loop()
}

await main(process.argv.slice(2))
