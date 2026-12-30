import { useEffect, useRef, useState, type ReactNode } from "react"

import {
  capitalized,
  formatDate,
  formatDuration,
  formatNumber,
  labelOf,
  languageName,
  reportCounts,
} from "@/admin/format"
import { connect, type Connection, type Run, type Stats, type View } from "@/admin/stats"
import { Button } from "@/components/ui/button"

export function meta() {
  return [{ title: "Admin: Pick Ma Job" }, { name: "robots", content: "noindex" }]
}

export default function Admin() {
  const [view, setView] = useState<View>({ stats: null, loadError: null, startError: null, starting: false })
  const connectionRef = useRef<Connection | null>(null)

  // Not a clientLoader: a failed one would replace the page with the error boundary.
  useEffect(() => {
    const connection = connect((change) => setView((old) => ({ ...old, ...change })))
    connectionRef.current = connection
    return () => connection.close()
  }, [])

  const { stats, loadError, startError, starting } = view
  const active = !!stats?.current_run
  return (
    <div className="mx-auto max-w-5xl px-4 pb-16 sm:px-6">
      <header className="flex items-center gap-3 py-5">
        <a href="/" aria-label="Pick Ma Job home">
          <img src="/pickmajob-favicon.svg" alt="" width={30} height={30} />
        </a>
        <h1 className="text-2xl font-semibold tracking-tight">Admin</h1>
      </header>
      <main id="main" tabIndex={-1} className="grid grid-cols-1 gap-8">
        <div className="grid gap-3">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
            <Button disabled={!stats || active || starting} onClick={() => connectionRef.current?.startRun()}>
              {active ? "Run in progress" : starting ? "Starting…" : "Run pipeline"}
            </Button>
            <p role="status" className="text-muted-foreground">
              {stats ? runState(stats) : loadError ? "" : "Loading…"}
            </p>
          </div>
          {startError && <ErrorMessage>{startError}</ErrorMessage>}
          {loadError && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <ErrorMessage>
                {loadError}
                {stats && " The page shows the last ones that arrived."}
              </ErrorMessage>
              <Button variant="outline" onClick={() => connectionRef.current?.refresh()}>
                Try again
              </Button>
            </div>
          )}
        </div>
        {stats && (
          <>
            <Corpus stats={stats} />
            <Runs runs={stats.runs} />
          </>
        )}
      </main>
    </div>
  )
}

/** What the active manual run does, or how the last one ended. */
function runState({ current_run, runs }: Stats): string {
  if (current_run) return `Run ${current_run.id} is ${current_run.status}.`
  const last = runs.find((run) => run.kind === "manual")
  if (last?.status === "done") return `Run ${last.id} is done.`
  if (last?.status === "failed") return `Run ${last.id} failed.`
  return "No run is in progress."
}

function ErrorMessage({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="text-destructive">
      {children}
    </p>
  )
}

function Corpus({ stats: { corpus, boards } }: { stats: Stats }) {
  return (
    <section aria-labelledby="corpus-title" className="grid gap-4">
      <div>
        <h2 id="corpus-title" className="text-xl font-semibold">
          Active jobs
        </h2>
        <p className="text-muted-foreground">
          <strong className="text-3xl font-semibold text-foreground">{formatNumber(corpus.total)}</strong> of at most{" "}
          {formatNumber(corpus.cap)}
        </p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <CountCard title="By language (top 15)" counts={corpus.by_language} label={languageName} empty="No jobs yet" />
        <div className="grid content-start gap-4">
          <CountCard title="By work mode" counts={corpus.by_work_mode} />
          <CountCard title="By ATS" counts={corpus.by_ats} />
          <CountCard title="Boards" counts={boards} />
        </div>
      </div>
    </section>
  )
}

interface CountCardProps {
  title: string
  counts: Record<string, number>
  label?: (key: string) => string
  empty?: string
}

function CountCard({ title, counts, label = labelOf, empty }: CountCardProps) {
  const entries = Object.entries(counts)
  return (
    <div className="rounded-xl border bg-card p-4">
      <h3 className="mb-2 font-semibold">{title}</h3>
      {entries.length ? (
        <dl className="grid gap-1">
          {entries.map(([key, count]) => (
            <div key={key} className="flex justify-between gap-4">
              <dt className="min-w-0 wrap-anywhere text-muted-foreground">{label(key)}</dt>
              <dd className="font-mono tabular-nums">{formatNumber(count)}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="text-muted-foreground">{empty}</p>
      )}
    </div>
  )
}

function Runs({ runs }: { runs: Run[] }) {
  return (
    <section aria-labelledby="runs-title" className="grid gap-4">
      <h2 id="runs-title" className="text-xl font-semibold">
        Last runs
      </h2>
      {runs.length ? (
        <ol className="grid gap-4">
          {runs.map((run) => (
            <li key={run.id} className="min-w-0 rounded-xl border bg-card p-4">
              <RunDetails run={run} />
            </li>
          ))}
        </ol>
      ) : (
        <p className="text-muted-foreground">No runs yet</p>
      )}
    </section>
  )
}

const STATUS_COLORS: Record<string, string> = {
  running: "text-primary",
  failed: "text-destructive",
}

function RunDetails({ run }: { run: Run }) {
  const counts = reportCounts(run.counts)
  return (
    <>
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h3 className="font-semibold">
          Run {run.id}: {run.kind}
        </h3>
        <span className={STATUS_COLORS[run.status]}>{capitalized(run.status)}</span>
        <span className="text-muted-foreground">
          {run.started_at ? <time dateTime={run.started_at}>{formatDate(run.started_at)}</time> : "Not started"}
        </span>
        {run.duration_seconds !== null && (
          <span className="text-muted-foreground">{formatDuration(run.duration_seconds)}</span>
        )}
      </div>
      {run.error && <p className="mt-2 wrap-anywhere text-destructive">{run.error}</p>}
      {counts.length > 0 && (
        <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-2 text-sm sm:grid-cols-3 lg:grid-cols-5">
          {counts.map(({ key, label, value, parts }) => (
            <div key={key} className="min-w-0 wrap-anywhere">
              <dt className="text-muted-foreground">{label}</dt>
              <dd>
                <span className="font-mono tabular-nums">{value}</span>
                {parts && <span className="block text-[13px] text-muted-foreground">{parts}</span>}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </>
  )
}
