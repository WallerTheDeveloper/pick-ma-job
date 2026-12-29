// The agents' GitHub App (D-159). It signs in as the App and hands out installation tokens,
// which last one hour, to the dispatcher, the `gh` wrapper (bin/gh) and git (git-credential.sh).
//
//   bun app.ts register --dir DIR --app CLIENT_ID --key FILE --repo OWNER/NAME
//       check the App, its key and its installation on the repo with GitHub, store them in DIR,
//       print "<login> <user id> <permissions>"
//   bun app.ts token --dir DIR
//       print a token that is valid for at least five more minutes
//
// DIR (~/.config/pmj-agents/github-app, mode 700) holds app.json, key.pem and token.json, the
// current token. No key or token is ever put in an error message.

import { createPrivateKey, sign, type KeyObject } from 'node:crypto'
import { chmodSync, mkdirSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

export const GITHUB_API = 'https://api.github.com'
export const GITHUB_API_VERSION = '2026-03-10'
const TIMEOUT_MS = 30_000
/** A token with less time left than this is replaced. */
const MIN_LEFT_MS = 5 * 60_000
/** What pushing a branch and opening and commenting on its PR need. */
const NEEDED = ['contents', 'pull_requests'] as const

export class AppError extends Error {}

export type AppSettings = {
  /** The App's client ID (or its numeric App ID): the issuer of its JWTs. */
  app: string
  installation: number
  owner: string
  repo: string
  /** The account the App acts as, such as "pick-ma-job-agents[bot]". */
  login: string
}

type Token = { installation: number; token: string; expiresAt: string }
type Json = Record<string, any>
export type Io = { fetch?: typeof fetch; now?: () => number; base?: string }

function parseKey(pem: string): KeyObject {
  let key: KeyObject
  try {
    key = createPrivateKey(pem)
  } catch {
    throw new AppError('the private key file is not a PEM private key')
  }
  if (key.asymmetricKeyType !== 'rsa') throw new AppError('the private key is not an RSA key')
  return key
}

/** A JWT that proves we are the App. GitHub accepts at most 10 minutes. */
export function appJwt(app: string, key: KeyObject, now: number): string {
  const part = (value: unknown): string => Buffer.from(JSON.stringify(value)).toString('base64url')
  const seconds = Math.floor(now / 1000)
  // Issued a minute ago, in case this PC's clock runs ahead of GitHub's.
  const body = `${part({ alg: 'RS256', typ: 'JWT' })}.${part({ iat: seconds - 60, exp: seconds + 540, iss: app })}`
  return `${body}.${sign('sha256', Buffer.from(body), key).toString('base64url')}`
}

async function call(io: Io, method: string, path: string, credential: string, body?: unknown): Promise<{ status: number; json: Json }> {
  const response = await (io.fetch ?? fetch)(`${io.base ?? GITHUB_API}${path}`, {
    method,
    headers: {
      authorization: `Bearer ${credential}`,
      accept: 'application/vnd.github+json',
      'x-github-api-version': GITHUB_API_VERSION,
      'user-agent': 'pmj-agents',
      ...(body === undefined ? {} : { 'content-type': 'application/json' }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    signal: AbortSignal.timeout(TIMEOUT_MS),
  })
  let json: Json = {}
  try {
    json = (await response.json()) as Json
  } catch {}
  return { status: response.status, json }
}

function refused(what: string, answer: { status: number; json: Json }): AppError {
  return new AppError(`${what} (GitHub answered ${answer.status}: ${String(answer.json?.message ?? 'no message').slice(0, 200)})`)
}

/** A new installation token, limited to the one repo even if the App is installed on more. */
async function mint(io: Io, settings: Pick<AppSettings, 'app' | 'installation' | 'repo'>, key: KeyObject): Promise<Token> {
  const jwt = appJwt(settings.app, key, (io.now ?? Date.now)())
  const answer = await call(io, 'POST', `/app/installations/${settings.installation}/access_tokens`, jwt, {
    repositories: [settings.repo],
  })
  const { token, expires_at: expiresAt } = answer.json
  // The token's format and length are GitHub's business: they changed in 2026.
  if (answer.status !== 201 || typeof token !== 'string' || !/^\S+$/.test(token) || Number.isNaN(Date.parse(expiresAt))) {
    throw refused('could not get a token for the GitHub App', answer)
  }
  return { installation: settings.installation, token, expiresAt }
}

function writePrivate(path: string, text: string): void {
  const temporary = `${path}.${process.pid}.tmp`
  rmSync(temporary, { force: true })
  writeFileSync(temporary, text, { mode: 0o600 })
  renameSync(temporary, path)
}

/** Tokens of the registered App. Every process shares the current one through DIR/token.json. */
export class AppAuth {
  private constructor(
    private readonly dir: string,
    private readonly settings: AppSettings,
    private readonly key: KeyObject,
    private readonly io: Io,
  ) {}

  static load(dir: string, io: Io = {}): AppAuth {
    let settings: AppSettings
    let pem: string
    let mode: number
    try {
      settings = JSON.parse(readFileSync(join(dir, 'app.json'), 'utf8')) as AppSettings
      pem = readFileSync(join(dir, 'key.pem'), 'utf8')
      mode = statSync(join(dir, 'key.pem')).mode
    } catch {
      throw new AppError(`no GitHub App in ${dir}; run launch.sh set-github-app`)
    }
    if ((mode & 0o077) !== 0) throw new AppError(`${join(dir, 'key.pem')} must be readable by its owner only (chmod 600)`)
    return new AppAuth(dir, settings, parseKey(pem), io)
  }

  /** The account the App's commits, PRs and comments show. */
  get login(): string {
    return this.settings.login
  }

  async token(): Promise<string> {
    const path = join(this.dir, 'token.json')
    try {
      const current = JSON.parse(readFileSync(path, 'utf8')) as Token
      const left = Date.parse(current.expiresAt) - (this.io.now ?? Date.now)()
      if (current.installation === this.settings.installation && current.token && left > MIN_LEFT_MS) return current.token
    } catch {}
    const fresh = await mint(this.io, this.settings, this.key)
    writePrivate(path, JSON.stringify(fresh))
    return fresh.token
  }
}

export type Registered = { login: string; userId: number; permissions: string }

/** Checks everything with GitHub first; stores the App only when all of it works. */
export async function register(dir: string, app: string, pem: string, owner: string, repo: string, io: Io = {}): Promise<Registered> {
  const key = parseKey(pem)
  const jwt = appJwt(app, key, (io.now ?? Date.now)())

  const self = await call(io, 'GET', '/app', jwt)
  if (self.status !== 200) throw refused('GitHub did not accept the client ID with this private key', self)
  const slug = String(self.json.slug ?? '')
  if (!/^[A-Za-z0-9-]+$/.test(slug)) throw new AppError('GitHub did not say the name of the App')

  const installed = await call(io, 'GET', `/repos/${owner}/${repo}/installation`, jwt)
  if (installed.status === 404) {
    throw new AppError(`the App is not installed on ${owner}/${repo}; install it at https://github.com/settings/apps/${slug}/installations`)
  }
  if (installed.status !== 200) throw refused(`could not read the App's installation on ${owner}/${repo}`, installed)
  const granted = (installed.json.permissions ?? {}) as Record<string, string>
  const missing = NEEDED.filter((name) => granted[name] !== 'write')
  if (missing.length > 0) {
    throw new AppError(
      `the App needs Read and write on: ${missing.join(', ')}. Change it at https://github.com/settings/apps/${slug}/permissions, then accept the change on the installation`,
    )
  }

  const settings: AppSettings = { app, installation: Number(installed.json.id), owner, repo, login: `${slug}[bot]` }
  const { token } = await mint(io, settings, key)
  const user = await call(io, 'GET', `/users/${encodeURIComponent(settings.login)}`, token)
  const userId = Number(user.json.id)
  if (user.status !== 200 || !Number.isInteger(userId)) throw refused(`could not read the account ${settings.login}`, user)

  mkdirSync(dir, { recursive: true, mode: 0o700 })
  chmodSync(dir, 0o700)
  rmSync(join(dir, 'token.json'), { force: true })
  writePrivate(join(dir, 'key.pem'), pem)
  writePrivate(join(dir, 'app.json'), JSON.stringify(settings, null, 2) + '\n')
  const permissions = Object.entries(granted)
    .map(([name, level]) => `${name}:${level}`)
    .sort()
    .join(',')
  return { login: settings.login, userId, permissions }
}

async function main(argv: string[]): Promise<void> {
  const [command, ...rest] = argv
  const option = (name: string): string => {
    const at = rest.indexOf(`--${name}`)
    const value = at >= 0 ? rest[at + 1] : undefined
    if (!value) throw new AppError(`${command}: --${name} is missing`)
    return value
  }
  if (command === 'token') {
    process.stdout.write(`${await AppAuth.load(option('dir')).token()}\n`)
  } else if (command === 'register') {
    const match = /^([\w.-]+)\/([\w.-]+)$/.exec(option('repo'))
    if (!match) throw new AppError('--repo must be OWNER/NAME')
    let pem: string
    try {
      pem = readFileSync(option('key'), 'utf8')
    } catch {
      throw new AppError(`cannot read ${option('key')}`)
    }
    const done = await register(option('dir'), option('app'), pem, match[1]!, match[2]!)
    process.stdout.write(`${done.login} ${done.userId} ${done.permissions}\n`)
  } else {
    throw new AppError('usage: app.ts register|token (see the top of the file)')
  }
}

if (import.meta.main) {
  main(process.argv.slice(2)).catch((err: unknown) => {
    process.stderr.write(`github app: ${err instanceof Error ? err.message : String(err)}\n`)
    process.exit(1)
  })
}
