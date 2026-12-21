// Git operations on the shared clone: ticket worktrees under the developer slots.
// Every worktree shares the clone's config, so the pre-push hook (core.hooksPath) applies.

import { existsSync, mkdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { RELEASE_BRANCH } from './config.ts'

const TICKET_BRANCH = /^agent\/pmj-[0-9]+-[a-z0-9][a-z0-9-]*$/
/** BMAD's output folder, `core.output_folder` in _bmad/config.toml. */
export const BMAD_OUTPUT = '_bmad-output'
const TIMEOUT_MS = 120_000

export class GitError extends Error {}

export type GitResult = { code: number; stdout: string; stderr: string }
export type RunGit = (args: string[]) => Promise<GitResult>

export function spawnGit(args: string[]): Promise<GitResult> {
  const proc = Bun.spawn(['git', ...args], {
    stdin: 'ignore',
    stdout: 'pipe',
    stderr: 'pipe',
    env: { ...process.env, GIT_TERMINAL_PROMPT: '0' },
    timeout: TIMEOUT_MS,
  })
  return Promise.all([new Response(proc.stdout).text(), new Response(proc.stderr).text(), proc.exited]).then(
    ([stdout, stderr, code]) => ({ code, stdout, stderr }),
  )
}

export class Git {
  constructor(
    private readonly repo: string,
    private readonly run: RunGit = spawnGit,
  ) {}

  private async git(args: string[], cwd = this.repo): Promise<string> {
    const result = await this.run(['-C', cwd, ...args])
    if (result.code !== 0) {
      throw new GitError(`git ${args.join(' ')} failed: ${(result.stderr || result.stdout).trim().slice(0, 300)}`)
    }
    return result.stdout.trim()
  }

  /** null when the clone runs the team's pre-push hook, otherwise what is wrong. */
  async hooksProblem(): Promise<string | null> {
    const result = await this.run(['-C', this.repo, 'config', '--get', 'core.hooksPath'])
    const path = result.stdout.trim()
    if (result.code !== 0 || !path) return `core.hooksPath is not set in ${this.repo}; run ops/agents/launch.sh setup`
    const absolute = path.startsWith('/') ? path : join(this.repo, path)
    if (!existsSync(join(absolute, 'pre-push'))) return `${absolute}/pre-push does not exist; run ops/agents/launch.sh setup`
    return null
  }

  /**
   * Makes `path` a worktree on `branch`. A new branch starts at origin/<base> after a fetch.
   * An existing worktree at `path` is reused only when it is on `branch`.
   */
  async prepareWorktree(branch: string, base: string, path: string): Promise<void> {
    if (!TICKET_BRANCH.test(branch)) throw new GitError(`${branch} is not a ticket branch`)
    if (!RELEASE_BRANCH.test(base)) throw new GitError(`${base} is not a release branch`)
    if (existsSync(path)) {
      const current = await this.git(['branch', '--show-current'], path)
      if (current !== branch) throw new GitError(`${path} exists and is on ${current || 'no branch'}, not ${branch}`)
      return
    }
    await this.git(['fetch', '--quiet', 'origin', base])
    mkdirSync(dirname(path), { recursive: true, mode: 0o700 })
    const exists = (await this.run(['-C', this.repo, 'rev-parse', '--verify', '--quiet', `refs/heads/${branch}`])).code === 0
    if (exists) await this.git(['worktree', 'add', '--quiet', path, branch])
    else await this.git(['worktree', 'add', '--quiet', '--no-track', '-b', branch, path, `origin/${base}`])
  }

  /**
   * Deletes the untracked and ignored files under `<worktree>/_bmad-output`, where BMAD writes its
   * plans; tracked files there stay. False when the worktree has no such folder.
   */
  async cleanOutput(worktree: string): Promise<boolean> {
    if (!existsSync(join(worktree, BMAD_OUTPUT))) return false
    await this.git(['clean', '-d', '-x', '--force', '--quiet', '--', BMAD_OUTPUT], worktree)
    return true
  }

  /** Removes a ticket worktree. Git refuses when it has uncommitted changes; the branch stays. */
  async removeWorktree(path: string): Promise<void> {
    if (!existsSync(path)) {
      await this.git(['worktree', 'prune'])
      return
    }
    await this.git(['worktree', 'remove', path])
  }
}
