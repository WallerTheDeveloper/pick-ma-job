// GitHub REST client: finds a ticket branch's PR and the human's comments and reviews on it.
// Read-only: the dispatcher never writes to GitHub.

export const GITHUB_API_VERSION = '2026-03-10'
const TIMEOUT_MS = 30_000
const MAX_PAGES = 10
/** Comment authors whose association says they can write to the repo. */
const TRUSTED_ASSOCIATIONS = new Set(['OWNER', 'MEMBER', 'COLLABORATOR'])

export class GitHubError extends Error {}

export type PullRequest = { number: number; state: string; merged: boolean; url: string; base: string }

export type Feedback = {
  key: string // unique per item: c<id> issue comment, r<id> review, rc<id> review comment
  author: string
  authorType: string
  association: string
  body: string
  url: string
  state: string | null // reviews only
}

type Json = Record<string, any>

export class GitHub {
  private machineLogin: string | null = null

  constructor(
    private readonly token: string,
    readonly owner: string,
    readonly repo: string,
    private readonly fetchImpl: typeof fetch = fetch,
    private readonly base = 'https://api.github.com',
  ) {}

  private async get(path: string): Promise<any> {
    const response = await this.fetchImpl(`${this.base}${path}`, {
      headers: {
        authorization: `Bearer ${this.token}`,
        accept: 'application/vnd.github+json',
        'x-github-api-version': GITHUB_API_VERSION,
        'user-agent': 'pmj-dispatcher',
      },
      signal: AbortSignal.timeout(TIMEOUT_MS),
    })
    if (!response.ok) {
      throw new GitHubError(`GitHub GET ${path} failed (${response.status}): ${(await response.text()).slice(0, 300)}`)
    }
    return response.json()
  }

  private async all(path: string): Promise<Json[]> {
    const items: Json[] = []
    for (let page = 1; page <= MAX_PAGES; page++) {
      const batch = await this.get(`${path}${path.includes('?') ? '&' : '?'}per_page=100&page=${page}`)
      if (!Array.isArray(batch)) throw new GitHubError(`GitHub GET ${path} did not return a list`)
      items.push(...batch)
      if (batch.length < 100) break
    }
    return items
  }

  /** The login of the token's account: the agents' machine account. */
  async login(): Promise<string> {
    if (this.machineLogin === null) this.machineLogin = String((await this.get('/user')).login)
    return this.machineLogin
  }

  /** The newest PR whose head is `branch` in this repo, or null. */
  async pullForBranch(branch: string): Promise<PullRequest | null> {
    const head = encodeURIComponent(`${this.owner}:${branch}`)
    const pulls = (await this.get(`/repos/${this.owner}/${this.repo}/pulls?state=all&head=${head}&per_page=10`)) as Json[]
    if (!Array.isArray(pulls) || pulls.length === 0) return null
    const pr = pulls.reduce((a, b) => (b.number > a.number ? b : a))
    return {
      number: Number(pr.number),
      state: String(pr.state),
      merged: pr.merged_at !== null && pr.merged_at !== undefined,
      url: String(pr.html_url),
      base: String(pr.base?.ref ?? ''),
    }
  }

  /** Issue comments, reviews and review comments on a PR. */
  async feedback(pr: number): Promise<Feedback[]> {
    const repo = `/repos/${this.owner}/${this.repo}`
    const toItem = (prefix: string, item: Json, extra = ''): Feedback => ({
      key: `${prefix}${item.id}`,
      author: String(item.user?.login ?? ''),
      authorType: String(item.user?.type ?? ''),
      association: String(item.author_association ?? ''),
      body: `${extra}${String(item.body ?? '')}`,
      url: String(item.html_url ?? ''),
      state: typeof item.state === 'string' ? item.state : null,
    })
    const comments = (await this.all(`${repo}/issues/${pr}/comments`)).map((c) => ({ ...toItem('c', c), state: null }))
    const reviews = (await this.all(`${repo}/pulls/${pr}/reviews`)).map((r) => toItem('r', r))
    const inline = (await this.all(`${repo}/pulls/${pr}/comments`)).map((c) => ({
      ...toItem('rc', c, c.path ? `${c.path}${c.line ? `:${c.line}` : ''}: ` : ''),
      state: null,
    }))
    return [...comments, ...reviews, ...inline]
  }
}

/**
 * Feedback the owning developer should see: written by a person who can write to the repo,
 * not by the machine account or a bot, and with something to read. A review without a body
 * counts only when it requests changes.
 */
export function humanFeedback(items: Feedback[], machineLogin: string, allowLogins: string[] = []): Feedback[] {
  const machine = machineLogin.toLowerCase()
  return items.filter((item) => {
    const login = item.author.toLowerCase()
    if (!login || login === machine || item.authorType !== 'User') return false
    if (!TRUSTED_ASSOCIATIONS.has(item.association)) return false
    if (allowLogins.length > 0 && !allowLogins.includes(login)) return false
    if (item.state === 'PENDING') return false
    return item.body.trim() !== '' || item.state === 'CHANGES_REQUESTED'
  })
}
