// Starting, clearing and stopping agents' sessions, through ops/agents/launch.sh, and reading
// whether a session is busy or idle from what ops/agents/claude/hooks/activity.sh wrote.

import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { AGENT_NAME } from '../../channel/src/core.ts'

export type ActivityState = 'busy' | 'idle' | 'started' | 'cleared'
/** `at` is in milliseconds since the epoch. */
export type Activity = { state: ActivityState; at: number }

export type ControlPort = {
  /** The names of the tmux windows that run. */
  running(): Promise<Set<string>>
  /** Starts the agent and resolves with what launch.sh printed, once it has started or skipped it. */
  start(agent: string): Promise<string>
  stop(agent: string): Promise<void>
  /** Types /clear into the agent's session. */
  clear(agent: string): Promise<void>
  activity(agent: string): Activity | null
}

export class ControlError extends Error {}

/** "<state> <milliseconds>" -> Activity, or null for anything else. */
export function parseActivity(text: string): Activity | null {
  const match = /^(busy|idle|started|cleared) ([0-9]{1,16})\s*$/.exec(text)
  if (!match) return null
  return { state: match[1] as ActivityState, at: Number(match[2]) }
}

export type CommandResult = { code: number; stdout: string; stderr: string }
export type RunCommand = (args: string[], timeoutMs: number) => Promise<CommandResult>

export function spawnCommand(args: string[], timeoutMs: number): Promise<CommandResult> {
  const proc = Bun.spawn(args, { stdin: 'ignore', stdout: 'pipe', stderr: 'pipe', timeout: timeoutMs })
  return Promise.all([new Response(proc.stdout).text(), new Response(proc.stderr).text(), proc.exited]).then(
    ([stdout, stderr, code]) => ({ code, stdout, stderr }),
  )
}

const START_TIMEOUT_MS = 180_000
const TIMEOUT_MS = 30_000

/** ControlPort over `launch.sh start|stop|clear|state <agent>`. */
export class Launcher implements ControlPort {
  constructor(
    private readonly launch: string,
    private readonly activityDir: string,
    private readonly run: RunCommand = spawnCommand,
  ) {}

  private async call(command: string, agent: string | null, timeoutMs = TIMEOUT_MS): Promise<string> {
    if (agent !== null && !AGENT_NAME.test(agent)) throw new ControlError(`invalid agent name ${agent}`)
    const args = ['bash', this.launch, command, ...(agent === null ? [] : [agent])]
    const result = await this.run(args, timeoutMs)
    if (result.code !== 0) {
      throw new ControlError(`launch.sh ${args.slice(2).join(' ')} failed: ${(result.stderr || result.stdout).trim().slice(0, 300)}`)
    }
    return result.stdout.trim()
  }

  async running(): Promise<Set<string>> {
    const names = new Set<string>()
    for (const line of (await this.call('state', null)).split('\n')) {
      const [name, state] = line.trim().split(' ')
      if (name && state === 'running') names.add(name)
    }
    return names
  }

  async start(agent: string): Promise<string> {
    return await this.call('start', agent, START_TIMEOUT_MS)
  }

  async stop(agent: string): Promise<void> {
    await this.call('stop', agent)
  }

  async clear(agent: string): Promise<void> {
    await this.call('clear', agent)
  }

  activity(agent: string): Activity | null {
    if (!AGENT_NAME.test(agent)) return null
    try {
      return parseActivity(readFileSync(join(this.activityDir, agent), 'utf8'))
    } catch {
      return null
    }
  }
}
