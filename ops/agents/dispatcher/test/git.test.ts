import { afterAll, beforeAll, describe, expect, test } from 'bun:test'
import { appendFileSync, existsSync, mkdirSync, mkdtempSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { Git, spawnGit } from '../src/git.ts'
import { emptyState, loadState, saveState } from '../src/state.ts'

let root: string
let repo: string

async function git(...args: string[]): Promise<string> {
  const result = await spawnGit(args)
  if (result.code !== 0) throw new Error(result.stderr)
  return result.stdout.trim()
}

beforeAll(async () => {
  root = mkdtempSync(join(tmpdir(), 'pmj-dispatcher-git-'))
  const origin = join(root, 'origin.git')
  const seed = join(root, 'seed')
  repo = join(root, 'repo')
  await git('init', '--quiet', '--bare', origin)
  await git('init', '--quiet', '-b', 'master', seed)
  writeFileSync(join(seed, 'README.md'), 'x\n')
  await git('-C', seed, '-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false', 'commit', '--quiet', '--allow-empty', '-m', 'init')
  await git('-C', seed, 'branch', 'release/v2.0.0')
  await git('-C', seed, 'push', '--quiet', origin, 'master', 'release/v2.0.0')
  await git('clone', '--quiet', origin, repo)
})

afterAll(() => rmSync(root, { recursive: true, force: true }))

describe('Git', () => {
  test('hooksProblem until core.hooksPath has a pre-push hook', async () => {
    const g = new Git(repo)
    expect(await g.hooksProblem()).toContain('core.hooksPath is not set')
    const hooks = join(root, 'hooks')
    mkdirSync(hooks)
    await git('-C', repo, 'config', 'core.hooksPath', hooks)
    expect(await g.hooksProblem()).toContain('pre-push does not exist')
    writeFileSync(join(hooks, 'pre-push'), '#!/bin/sh\n', { mode: 0o755 })
    expect(await g.hooksProblem()).toBeNull()
  })

  test('prepareWorktree creates the ticket branch from origin/<base>, without tracking, and reuses it', async () => {
    const g = new Git(repo)
    const path = join(root, 'slots', 'amelia-1', 'pmj-3')
    await g.prepareWorktree('agent/pmj-3-hero', 'release/v2.0.0', path)
    expect(await git('-C', path, 'branch', '--show-current')).toBe('agent/pmj-3-hero')
    expect(await git('-C', path, 'rev-parse', 'HEAD')).toBe(await git('-C', repo, 'rev-parse', 'origin/release/v2.0.0'))
    expect((await spawnGit(['-C', path, 'rev-parse', '--abbrev-ref', '@{upstream}'])).code).not.toBe(0)
    expect(statSync(join(root, 'slots', 'amelia-1')).mode & 0o777).toBe(0o700)

    await g.prepareWorktree('agent/pmj-3-hero', 'release/v2.0.0', path)
    await expect(g.prepareWorktree('agent/pmj-4-other', 'release/v2.0.0', path)).rejects.toThrow('not agent/pmj-4-other')
  })

  test('removeWorktree keeps the branch, refuses dirty worktrees, and prunes missing ones', async () => {
    const g = new Git(repo)
    const path = join(root, 'slots', 'amelia-2', 'pmj-5')
    await g.prepareWorktree('agent/pmj-5-x', 'release/v2.0.0', path)
    writeFileSync(join(path, 'wip.txt'), 'unsaved\n')
    await expect(g.removeWorktree(path)).rejects.toThrow()
    rmSync(join(path, 'wip.txt'))
    await g.removeWorktree(path)
    expect(existsSync(path)).toBe(false)
    expect(await git('-C', repo, 'rev-parse', '--verify', 'refs/heads/agent/pmj-5-x')).toMatch(/^[0-9a-f]{40}$/)

    await g.prepareWorktree('agent/pmj-5-x', 'release/v2.0.0', path)
    expect(await git('-C', path, 'branch', '--show-current')).toBe('agent/pmj-5-x')
    rmSync(path, { recursive: true, force: true })
    await g.removeWorktree(path)
    expect(await git('-C', repo, 'worktree', 'list')).not.toContain('pmj-5')
  })

  test('cleanOutput deletes untracked and ignored files under _bmad-output only, so the worktree can be removed', async () => {
    const g = new Git(repo)
    const path = join(root, 'slots', 'amelia-2', 'pmj-6')
    await g.prepareWorktree('agent/pmj-6-x', 'release/v2.0.0', path)
    expect(await g.cleanOutput(path)).toBe(false)

    const output = join(path, '_bmad-output')
    mkdirSync(join(output, 'research-x'), { recursive: true })
    writeFileSync(join(output, 'tracked.md'), 'kept\n')
    await git('-C', path, 'add', '_bmad-output/tracked.md')
    await git('-C', path, '-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false', 'commit', '--quiet', '-m', 'tracked')
    writeFileSync(join(output, 'plan-pmj-6-x.md'), 'plan\n')
    writeFileSync(join(output, 'research-x', 'notes.md'), 'notes\n')
    appendFileSync(join(repo, '.git', 'info', 'exclude'), '*.log\n')
    writeFileSync(join(output, 'ignored.log'), 'log\n')
    writeFileSync(join(path, 'wip.txt'), 'unsaved\n')
    await expect(g.removeWorktree(path)).rejects.toThrow()

    expect(await g.cleanOutput(path)).toBe(true)
    expect(existsSync(join(output, 'tracked.md'))).toBe(true)
    expect(existsSync(join(output, 'plan-pmj-6-x.md'))).toBe(false)
    expect(existsSync(join(output, 'research-x'))).toBe(false)
    expect(existsSync(join(output, 'ignored.log'))).toBe(false)
    expect(existsSync(join(path, 'wip.txt'))).toBe(true)
    await expect(g.removeWorktree(path)).rejects.toThrow()
    rmSync(join(path, 'wip.txt'))
    await g.removeWorktree(path)
    expect(existsSync(path)).toBe(false)
  })

  test('refuses branch and base names outside the team patterns', async () => {
    const g = new Git(repo)
    await expect(g.prepareWorktree('master', 'release/v2.0.0', join(root, 'x'))).rejects.toThrow('not a ticket branch')
    await expect(g.prepareWorktree('agent/pmj-1-x', 'master', join(root, 'x'))).rejects.toThrow('not a release branch')
  })
})

describe('state file', () => {
  test('a missing file is an empty state; saves are private and round-trip', () => {
    const path = join(root, 'state', 'state.json')
    expect(loadState(path)).toEqual(emptyState())
    const state = { ...emptyState(), seeded: true, statuses: { p1: 'Approved' } }
    saveState(path, state)
    expect(statSync(path).mode & 0o777).toBe(0o600)
    expect(statSync(join(root, 'state')).mode & 0o777).toBe(0o700)
    expect(loadState(path)).toEqual(state)
  })

  test('a corrupt file stops the dispatcher instead of starting over', () => {
    const path = join(root, 'bad.json')
    writeFileSync(path, '{nope')
    expect(() => loadState(path)).toThrow('not valid JSON')
    writeFileSync(path, '{"version": 2}')
    expect(() => loadState(path)).toThrow('version 1')
  })
})
