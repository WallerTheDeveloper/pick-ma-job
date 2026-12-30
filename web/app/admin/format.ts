const NUMBER = new Intl.NumberFormat("en", { maximumFractionDigits: 1 })
const DATE = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" })
const LANGUAGE = new Intl.DisplayNames("en", { type: "language" })

/** In the order in which a report shows them; keys that are missing here come last. */
const LABELS = new Map([
  ["boards_ok", "Boards fetched"],
  ["boards_failed", "Boards failed"],
  ["fetched", "Jobs fetched"],
  ["added", "Added"],
  ["updated", "Updated"],
  ["unchanged", "Unchanged"],
  ["skipped", "Skipped"],
  ["rejected", "Rejected"],
  ["removed", "Removed"],
  ["embedded", "Embedded"],
  ["seconds", "Time"],
  ["greenhouse", "Greenhouse"],
  ["ashby", "Ashby"],
  ["onsite", "On-site"],
])
const ORDER = [...LABELS.keys()]

export interface Count {
  key: string
  label: string
  value: string
  /** What a sum is made of. */
  parts: string | null
}

export function formatNumber(value: number): string {
  return NUMBER.format(value)
}

export function formatDate(iso: string): string {
  return DATE.format(new Date(iso))
}

export function formatDuration(seconds: number): string {
  if (seconds < 59.95) return `${formatNumber(seconds)} s`
  const whole = Math.round(seconds)
  const minutes = Math.floor(whole / 60)
  if (minutes < 60) return `${minutes} min ${whole % 60} s`
  return `${formatNumber(Math.floor(minutes / 60))} h ${minutes % 60} min`
}

export function languageName(code: string): string {
  try {
    return LANGUAGE.of(code) ?? code
  } catch {
    return code // not a valid code
  }
}

export function labelOf(key: string): string {
  return LABELS.get(key) ?? capitalized(words(key))
}

export function capitalized(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** Makes a run's report readable without knowing its keys, so a new one shows up as well. */
export function reportCounts(counts: Record<string, unknown>): Count[] {
  return Object.entries(counts)
    .sort(([a], [b]) => rank(a) - rank(b))
    .map(([key, value]) => {
      const format = key === "seconds" ? formatDuration : formatNumber
      if (!isRecord(value)) return { key, label: labelOf(key), value: formatValue(value, format), parts: null }
      const entries = Object.entries(value)
      const sum = entries.reduce((total, [, part]) => total + (typeof part === "number" ? part : 0), 0)
      const parts = entries.map(([name, part]) => `${words(name)} ${formatValue(part, format)}`).join(", ")
      return { key, label: labelOf(key), value: format(sum), parts: parts || null }
    })
}

function rank(key: string): number {
  const position = ORDER.indexOf(key)
  return position < 0 ? ORDER.length : position
}

function words(key: string): string {
  return key.replaceAll("_", " ")
}

function formatValue(value: unknown, format: (value: number) => string): string {
  if (typeof value === "number") return format(value)
  return typeof value === "string" ? value : JSON.stringify(value)
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}
