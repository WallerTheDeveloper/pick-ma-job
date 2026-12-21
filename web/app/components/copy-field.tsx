import { useEffect, useId, useRef, useState } from "react"

const RESET_AFTER_MS = 2000

const STATUS = {
  idle: "",
  copied: "Copied to your clipboard.",
  failed: "Couldn't copy. Select the text and press Ctrl+C or ⌘C.",
}

type CopyFieldProps = {
  label?: string
  /** Fills the final chapter's column, with centred text. */
  wide?: boolean
  buttonLabel?: string
} & (
  | {
      /** The text on show. */
      value: string
      /** What the button copies, when that isn't `value`. */
      text?: string
    }
  // The text is on show elsewhere, so there is only the button and its status.
  | { value?: undefined; text: string }
)

export function CopyField({ label, value, text, wide = false, buttonLabel = "Copy" }: CopyFieldProps) {
  const [state, setState] = useState<keyof typeof STATUS>("idle")
  const labelId = useId()
  const valueRef = useRef<HTMLElement>(null)
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined)
  // Counts clicks and the unmount, so a clipboard write that settles late is ignored.
  const attempt = useRef(0)

  useEffect(
    () => () => {
      attempt.current++
      clearTimeout(timer.current)
    },
    [],
  )

  async function copy() {
    const current = ++attempt.current
    clearTimeout(timer.current)
    // Clears an old error, so a repeated one is announced again. "Copied" stays, so it doesn't flicker.
    setState((previous) => (previous === "failed" ? "idle" : previous))

    let copied = true
    try {
      // `navigator.clipboard` is missing on insecure origins: the throw lands in the same catch.
      await navigator.clipboard.writeText(text ?? value ?? "")
    } catch {
      copied = false
    }
    if (current !== attempt.current) return

    if (copied) {
      setState("copied")
      timer.current = setTimeout(() => setState("idle"), RESET_AFTER_MS)
    } else {
      setState("failed")
      if (valueRef.current) getSelection()?.selectAllChildren(valueRef.current)
    }
  }

  const button = (
    <button type="button" className="cbtn" onClick={copy}>
      {state === "copied" ? "Copied" : buttonLabel}
    </button>
  )
  // Always rendered: screen readers announce changes only in a live region that already exists.
  const status = (
    <span className="copy-s" role="status" aria-live="polite">
      {STATUS[state]}
    </span>
  )

  if (value === undefined) {
    return (
      <span className="copy-bare">
        {button}
        {status}
      </span>
    )
  }

  return (
    <div className={wide ? "copy copy-wide" : "copy"} role="group" aria-labelledby={label ? labelId : undefined}>
      {label && (
        <span className="copy-l" id={labelId}>
          {label}
        </span>
      )}
      <div className="copy-row">
        <code ref={valueRef}>{value}</code>
        {button}
      </div>
      {status}
    </div>
  )
}
