// Reads the channel's settings from the environment and the shared secret from a file.
// The secret never comes from argv or the environment, so `ps` and child processes can't see it.

import { readFileSync, statSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { AGENT_NAME, isLocalUrl } from './core.ts'

export const DEFAULT_DISPATCHER_URL = 'http://127.0.0.1:8790/agent-message'
export const MIN_SECRET_CHARS = 32

export type ChannelConfig = {
  agentName: string
  port: number
  secret: string
  dispatcherUrl: string
}

export class ConfigError extends Error {}

export type SecretFile = { text: string; mode: number }

function readSecretFile(path: string): SecretFile {
  const mode = statSync(path).mode
  return { text: readFileSync(path, 'utf8'), mode }
}

export function defaultSecretPath(): string {
  return join(homedir(), '.config', 'pmj-agents', 'events-secret')
}

export function loadConfig(
  env: Record<string, string | undefined>,
  readSecret: (path: string) => SecretFile = readSecretFile,
): ChannelConfig {
  const agentName = env.PMJ_AGENT_NAME ?? ''
  if (!AGENT_NAME.test(agentName)) {
    throw new ConfigError('PMJ_AGENT_NAME must be an agent name from ops/agents/agents.toml')
  }

  const portText = env.PMJ_EVENTS_PORT ?? ''
  const port = Number(portText)
  if (!/^[0-9]+$/.test(portText) || port < 1024 || port > 65535) {
    throw new ConfigError('PMJ_EVENTS_PORT must be a port number from 1024 to 65535')
  }

  const dispatcherUrl = env.PMJ_DISPATCHER_URL || DEFAULT_DISPATCHER_URL
  if (!isLocalUrl(dispatcherUrl)) {
    throw new ConfigError('PMJ_DISPATCHER_URL must be an http URL on 127.0.0.1 or localhost')
  }

  const secretPath = env.PMJ_EVENTS_SECRET_FILE || defaultSecretPath()
  let file: SecretFile
  try {
    file = readSecret(secretPath)
  } catch {
    throw new ConfigError(`cannot read the secret file ${secretPath}`)
  }
  if ((file.mode & 0o077) !== 0) {
    throw new ConfigError(`the secret file ${secretPath} must be readable by its owner only (chmod 600)`)
  }
  const secret = file.text.trim()
  if (secret.length < MIN_SECRET_CHARS || /\s/.test(secret)) {
    throw new ConfigError(`the secret in ${secretPath} must be one line of at least ${MIN_SECRET_CHARS} characters`)
  }

  return { agentName, port, secret, dispatcherUrl }
}
