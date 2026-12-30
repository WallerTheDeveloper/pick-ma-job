const POLL_MS = 10_000
/** While a run waits for its process, which takes only a moment. */
const QUEUED_POLL_MS = 2_000
/** Without a limit, one request that never ends would stop the polling for good. */
const TIMEOUT_MS = 30_000

export interface Run {
  id: number
  kind: string
  status: string
  started_at: string | null
  finished_at: string | null
  duration_seconds: number | null
  counts: Record<string, unknown>
  error: string | null
}

export interface Stats {
  corpus: {
    total: number
    cap: number
    by_language: Record<string, number>
    by_work_mode: Record<string, number>
    by_ats: Record<string, number>
  }
  boards: Record<string, number>
  current_run: Run | null
  runs: Run[]
}

export interface View {
  /** The last ones that arrived; they stay when a later request fails. */
  stats: Stats | null
  loadError: string | null
  startError: string | null
  /** From the press of the button until the page knows what came of it. */
  starting: boolean
}

export interface Connection {
  /** Loads the numbers now, unless a request is under way. */
  refresh: () => void
  startRun: () => void
  close: () => void
}

/** Keeps the numbers up to date with one request at a time, and reports each change to `show`. */
export function connect(show: (change: Partial<View>) => void): Connection {
  let stats: Stats | null = null
  let request: AbortController | null = null
  let timer: ReturnType<typeof setTimeout> | undefined

  function cancel() {
    clearTimeout(timer)
    request?.abort()
    request = null
  }

  /** Replaces the request under way, whose answer then counts for nothing: `isCurrent` tells. */
  async function send(path: string, init?: RequestInit) {
    cancel()
    const controller = new AbortController()
    request = controller
    const timeout = setTimeout(() => controller.abort(), TIMEOUT_MS)
    const isCurrent = () => request === controller
    try {
      const response = await fetch(path, { cache: "no-store", ...init, signal: controller.signal })
      const body: unknown = response.ok ? await response.json() : null
      return { status: response.status, body, isCurrent }
    } catch {
      return { status: null, body: null, isCurrent }
    } finally {
      clearTimeout(timeout)
    }
  }

  async function load(afterPress = false) {
    const { status, body, isCurrent } = await send("/api/admin/stats")
    if (!isCurrent()) return
    request = null
    if (body) {
      stats = body as Stats
      show({ stats, loadError: null, starting: false, ...(!afterPress && { startError: null }) })
    } else {
      show({ loadError: `The numbers couldn't be loaded (${reason(status)}).`, starting: false })
    }
    schedule()
  }

  function schedule() {
    clearTimeout(timer)
    const run = stats?.current_run
    if (!run || document.hidden) return
    timer = setTimeout(() => void load(), run.status === "queued" ? QUEUED_POLL_MS : POLL_MS)
  }

  async function startRun() {
    show({ starting: true, startError: null })
    const { status, body, isCurrent } = await send("/api/admin/run", { method: "POST" })
    if (!isCurrent()) return
    if (body && stats) {
      // Shown and polled for from here on, even if the request below fails.
      const run = body as Run
      stats = { ...stats, current_run: run, runs: [run, ...stats.runs].slice(0, 10) }
      show({ stats })
    } else if (status === 409) {
      show({ startError: "A run was already in progress, so no new one was started." })
    } else {
      show({ startError: `The run couldn't be started (${reason(status)}).` })
    }
    await load(true)
  }

  function refresh() {
    if (!request) void load()
  }

  function onVisibilityChange() {
    if (document.hidden) clearTimeout(timer)
    else refresh()
  }

  document.addEventListener("visibilitychange", onVisibilityChange)
  refresh()
  return {
    refresh,
    startRun: () => void startRun(),
    close() {
      document.removeEventListener("visibilitychange", onVisibilityChange)
      cancel()
    },
  }
}

function reason(status: number | null): string {
  if (status === null) return "no usable answer from the server"
  return `HTTP ${status}`
}
