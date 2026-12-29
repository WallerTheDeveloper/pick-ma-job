import { afterAll, describe, expect, test } from 'bun:test'
import { createPublicKey, generateKeyPairSync, verify } from 'node:crypto'
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { AppAuth, register } from '../../github/app.ts'

// GitHub's private keys are PKCS#1 PEM files ("BEGIN RSA PRIVATE KEY").
const { privateKey, publicKey } = generateKeyPairSync('rsa', { modulusLength: 2048 })
const PEM = privateKey.export({ type: 'pkcs1', format: 'pem' }).toString()
const NOW = Date.parse('2026-12-29T12:00:00Z')
const LOGIN = 'pick-ma-job-agents[bot]'
const GITHUB_DIR = join(import.meta.dir, '..', '..', 'github')

const root = mkdtempSync(join(tmpdir(), 'pmj-app-'))
afterAll(() => rmSync(root, { recursive: true, force: true }))
let count = 0
const newDir = (): string => join(root, `d${count++}`)

type Call = { url: string; method: string; credential: string; body: any }
type Route = { status?: number; json: unknown }

function github(overrides: Record<string, Route> = {}): { fetch: typeof fetch; calls: Call[] } {
  const calls: Call[] = []
  let minted = 0
  const routes: Record<string, () => Route> = {
    'GET /app': () => ({ json: { slug: 'pick-ma-job-agents' } }),
    'GET /repos/Owner/repo/installation': () => ({
      json: { id: 77, permissions: { pull_requests: 'write', contents: 'write', metadata: 'read' } },
    }),
    'POST /app/installations/77/access_tokens': () => ({
      status: 201,
      json: { token: `ghs_1_${'x'.repeat(500)}.${++minted}`, expires_at: new Date(NOW + 3_600_000).toISOString() },
    }),
    'GET /users/pick-ma-job-agents%5Bbot%5D': () => ({ json: { id: 4242 } }),
  }
  const impl = async (input: string | URL | Request, init?: RequestInit): Promise<Response> => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const credential = (new Headers(init?.headers).get('authorization') ?? '').replace('Bearer ', '')
    calls.push({ url, method, credential, body: init?.body ? JSON.parse(String(init.body)) : undefined })
    const key = `${method} ${new URL(url).pathname}`
    const { status = 200, json } = overrides[key] ?? routes[key]?.() ?? { status: 404, json: { message: 'Not Found' } }
    return new Response(JSON.stringify(json), { status })
  }
  return { fetch: impl as typeof fetch, calls }
}

const claims = (jwt: string): any => JSON.parse(Buffer.from(jwt.split('.')[1]!, 'base64url').toString())
const mode = (path: string): number => statSync(path).mode & 0o777

describe('register', () => {
  test('checks the App with GitHub, then stores it for its owner only', async () => {
    const dir = newDir()
    const { fetch, calls } = github()
    const done = await register(dir, 'Iv23liABC', PEM, 'Owner', 'repo', { fetch, now: () => NOW })
    expect(done).toEqual({ login: LOGIN, userId: 4242, permissions: 'contents:write,metadata:read,pull_requests:write' })
    expect(mode(dir)).toBe(0o700)
    expect(mode(join(dir, 'app.json'))).toBe(0o600)
    expect(mode(join(dir, 'key.pem'))).toBe(0o600)
    expect(AppAuth.load(dir).login).toBe(LOGIN)

    // The JWT: signed by the App's key, from a minute ago, for less than GitHub's 10 minutes.
    const jwt = calls[0]!.credential
    const [header, payload, signature] = jwt.split('.')
    expect(JSON.parse(Buffer.from(header!, 'base64url').toString())).toEqual({ alg: 'RS256', typ: 'JWT' })
    expect(claims(jwt)).toEqual({ iss: 'Iv23liABC', iat: NOW / 1000 - 60, exp: NOW / 1000 + 540 })
    const signed = Buffer.from(`${header}.${payload}`)
    expect(verify('sha256', signed, createPublicKey(publicKey.export({ type: 'spki', format: 'pem' })), Buffer.from(signature!, 'base64url'))).toBe(true)
  })

  test.each([
    ['a wrong client ID or key', { 'GET /app': { status: 401, json: { message: 'A JSON web token could not be decoded' } } }, 'did not accept the client ID'],
    ['an App that is not installed', { 'GET /repos/Owner/repo/installation': { status: 404, json: {} } }, 'settings/apps/pick-ma-job-agents/installations'],
    [
      'an App that may not write PRs',
      { 'GET /repos/Owner/repo/installation': { json: { id: 77, permissions: { contents: 'write', pull_requests: 'read' } } } },
      'needs Read and write on: pull_requests',
    ],
    ['a refused token', { 'POST /app/installations/77/access_tokens': { status: 403, json: { message: 'suspended' } } }, '403: suspended'],
  ] as [string, Record<string, Route>, string][])('stores nothing for %s', async (_, overrides, message) => {
    const dir = newDir()
    const { fetch, calls } = github(overrides)
    const error = await register(dir, 'Iv23liABC', PEM, 'Owner', 'repo', { fetch, now: () => NOW }).catch((e: Error) => e)
    expect(String(error)).toContain(message)
    expect(String(error)).not.toContain(calls[0]!.credential)
    expect(existsSync(dir)).toBe(false)
  })

  test('refuses a file that is not an RSA private key', async () => {
    const ec = generateKeyPairSync('ec', { namedCurve: 'P-256' }).privateKey.export({ type: 'pkcs8', format: 'pem' }).toString()
    await expect(register(newDir(), 'a', 'hello', 'Owner', 'repo')).rejects.toThrow('not a PEM private key')
    await expect(register(newDir(), 'a', ec, 'Owner', 'repo')).rejects.toThrow('not an RSA key')
  })
})

describe('AppAuth', () => {
  async function registered(): Promise<string> {
    const dir = newDir()
    await register(dir, 'Iv23liABC', PEM, 'Owner', 'repo', { fetch: github().fetch, now: () => NOW })
    return dir
  }

  test('reuses one token until five minutes before it expires, and shares it between processes', async () => {
    const dir = await registered()
    const { fetch, calls } = github()
    let now = NOW
    const app = AppAuth.load(dir, { fetch, now: () => now })
    const first = await app.token()
    expect(first.length).toBeGreaterThan(500)
    expect(calls).toHaveLength(1)
    expect(calls[0]!.body).toEqual({ repositories: ['repo'] })
    expect(mode(join(dir, 'token.json'))).toBe(0o600)

    now = NOW + 54 * 60_000
    expect(await app.token()).toBe(first)
    expect(await AppAuth.load(dir, { fetch, now: () => now }).token()).toBe(first)
    expect(calls).toHaveLength(1)

    now = NOW + 56 * 60_000
    expect(await app.token()).not.toBe(first)
    expect(calls).toHaveLength(2)
  })

  test('replaces a damaged token file and a token of an earlier installation', async () => {
    const dir = await registered()
    const { fetch, calls } = github()
    const app = AppAuth.load(dir, { fetch, now: () => NOW })
    writeFileSync(join(dir, 'token.json'), '{"tok')
    await app.token()
    writeFileSync(join(dir, 'token.json'), JSON.stringify({ installation: 5, token: 'ghs_old', expiresAt: new Date(NOW + 3_600_000).toISOString() }))
    expect(await app.token()).not.toBe('ghs_old')
    expect(calls).toHaveLength(2)
  })

  test('registering again drops the old token, so new permissions apply at once', async () => {
    const dir = await registered()
    await AppAuth.load(dir, { fetch: github().fetch, now: () => NOW }).token()
    await register(dir, 'Iv23liABC', PEM, 'Owner', 'repo', { fetch: github().fetch, now: () => NOW })
    expect(existsSync(join(dir, 'token.json'))).toBe(false)
  })

  test('refuses a missing App and a key others can read', async () => {
    expect(() => AppAuth.load(newDir())).toThrow('set-github-app')
    const dir = await registered()
    chmodSync(join(dir, 'key.pem'), 0o644)
    expect(() => AppAuth.load(dir)).toThrow('chmod 600')
  })
})

describe('the gh wrapper and the git credential helper, with the real app.ts', () => {
  const config = join(root, 'config')
  const dir = join(config, 'github-app')
  const realGh = join(root, 'real-gh')

  async function sh(script: string, args: string[], stdin = ''): Promise<{ code: number; out: string; err: string }> {
    const proc = Bun.spawn(['bash', join(GITHUB_DIR, script), ...args], {
      env: { ...process.env, PMJ_CONFIG_DIR: config, PMJ_GH: realGh },
      cwd: root,
      stdin: Buffer.from(stdin),
      stdout: 'pipe',
      stderr: 'pipe',
    })
    const [out, err, code] = await Promise.all([new Response(proc.stdout).text(), new Response(proc.stderr).text(), proc.exited])
    return { code, out, err }
  }

  test('both give the current token, even in a folder with its own bunfig.toml', async () => {
    writeFileSync(realGh, '#!/usr/bin/env bash\nprintf "token=%s args=%s\\n" "$GH_TOKEN" "$*"\n', { mode: 0o755 })
    writeFileSync(join(root, 'bunfig.toml'), 'preload = ["./missing.ts"]\n')
    const request = 'protocol=https\nhost=github.com\n\n'
    expect((await sh('git-credential.sh', ['get'], request)).out).toBe('')
    expect(await sh('bin/gh', ['pr', 'view'])).toMatchObject({ code: 1, err: expect.stringContaining('set-github-app') })

    mkdirSync(config, { recursive: true })
    await register(dir, 'Iv23liABC', PEM, 'Owner', 'repo', { fetch: github().fetch, now: () => NOW })
    const expiresAt = new Date(Date.now() + 3_600_000).toISOString()
    writeFileSync(join(dir, 'token.json'), JSON.stringify({ installation: 77, token: 'ghs_1_abc', expiresAt }), { mode: 0o600 })
    expect(await sh('git-credential.sh', ['get'], request)).toEqual({ code: 0, out: 'username=x-access-token\npassword=ghs_1_abc\n', err: '' })
    expect(await sh('bin/gh', ['pr', 'view', '3'])).toEqual({ code: 0, out: 'token=ghs_1_abc args=pr view 3\n', err: '' })
    expect(readFileSync(join(dir, 'token.json'), 'utf8')).toContain('ghs_1_abc')
  })
})
