import { readFileSync } from "node:fs"
import { join } from "node:path"

import { act, fireEvent, render, screen } from "@testing-library/react"

import { CopyField } from "@/components/copy-field"

const URL_VALUE = "https://example.com/mcp"
const COPIED = "Copied to your clipboard."
const FAILED = "Couldn't copy. Select the text and press Ctrl+C or ⌘C."

const writeText = vi.fn<(text: string) => Promise<void>>()

function setClipboard(clipboard: unknown) {
  Object.defineProperty(navigator, "clipboard", { value: clipboard, configurable: true })
}

async function clickCopy() {
  await act(async () => {
    fireEvent.click(screen.getByRole("button"))
  })
}

function advance(ms: number) {
  act(() => {
    vi.advanceTimersByTime(ms)
  })
}

beforeEach(() => {
  vi.useFakeTimers()
  writeText.mockReset().mockResolvedValue(undefined)
  setClipboard({ writeText })
  getSelection()?.removeAllRanges()
})

afterEach(() => {
  vi.useRealTimers()
  Reflect.deleteProperty(navigator, "clipboard")
})

test("labels the group and copies the value", async () => {
  render(<CopyField label="Connector URL" value={URL_VALUE} />)
  expect(screen.getByRole("group", { name: "Connector URL" })).toBeInTheDocument()
  expect(screen.getByRole("status")).toBeEmptyDOMElement()

  await clickCopy()

  expect(writeText).toHaveBeenCalledExactlyOnceWith(URL_VALUE)
  expect(screen.getByRole("button")).toHaveTextContent("Copied")
  expect(screen.getByRole("status")).toHaveTextContent(COPIED)
})

test("reverts the button and the status after 2 seconds", async () => {
  render(<CopyField value={URL_VALUE} />)
  await clickCopy()

  advance(1999)
  expect(screen.getByRole("button")).toHaveTextContent("Copied")
  advance(1)
  expect(screen.getByRole("button")).toHaveTextContent(/^Copy$/)
  expect(screen.getByRole("status")).toBeEmptyDOMElement()
})

test.each([
  ["the browser refuses", { writeText: () => Promise.reject(new Error("denied")) }],
  ["there is no clipboard", undefined],
])("selects the value and explains when %s", async (_, clipboard) => {
  setClipboard(clipboard)
  render(<CopyField value={URL_VALUE} />)
  await clickCopy()

  expect(getSelection()?.toString()).toBe(URL_VALUE)
  expect(screen.getByRole("button")).toHaveTextContent(/^Copy$/)
  expect(screen.getByRole("status")).toHaveTextContent(FAILED)
  advance(60_000)
  expect(screen.getByRole("status")).toHaveTextContent(FAILED)

  setClipboard({ writeText })
  await clickCopy()
  expect(screen.getByRole("status")).toHaveTextContent(COPIED)
})

test("a second click restarts the 2 seconds", async () => {
  render(<CopyField value={URL_VALUE} />)
  await clickCopy()
  advance(1500)
  await clickCopy()

  advance(1999)
  expect(screen.getByRole("button")).toHaveTextContent("Copied")
  advance(1)
  expect(screen.getByRole("button")).toHaveTextContent(/^Copy$/)
})

test("leaves no timer behind when it unmounts", async () => {
  const { unmount } = render(<CopyField value={URL_VALUE} />)
  await clickCopy()
  expect(vi.getTimerCount()).toBe(1)
  unmount()
  expect(vi.getTimerCount()).toBe(0)
})

test("starts no timer when the copy finishes after it unmounts", async () => {
  let finish = () => {}
  writeText.mockReturnValue(new Promise((resolve) => (finish = resolve)))
  const { unmount } = render(<CopyField value={URL_VALUE} />)
  await clickCopy()
  unmount()
  await act(async () => finish())
  expect(vi.getTimerCount()).toBe(0)
})

test("copies `text` instead of the visible value", async () => {
  render(<CopyField value={URL_VALUE} text="something else" />)
  await clickCopy()
  expect(writeText).toHaveBeenCalledExactlyOnceWith("something else")
})

test("without a value, shows only the button and the status", async () => {
  const { container } = render(<CopyField text="Find me jobs." buttonLabel="Copy message" />)
  expect(screen.queryByRole("group")).not.toBeInTheDocument()
  expect(container).toHaveTextContent(/^Copy message$/)

  await clickCopy()
  expect(writeText).toHaveBeenCalledExactlyOnceWith("Find me jobs.")
  expect(screen.getByRole("status")).toHaveTextContent(COPIED)
})

describe("with its stylesheet", () => {
  const style = document.createElement("style")
  style.textContent = readFileSync(join(import.meta.dirname, "copy-field.css"), "utf8")

  beforeEach(() => {
    document.head.append(style)
  })

  afterEach(() => {
    style.remove()
    document.documentElement.classList.remove("js")
  })

  test("without JavaScript, hides the button and lets one click select the value", () => {
    render(<CopyField value={URL_VALUE} />)
    expect(screen.getByText("Copy")).not.toBeVisible()
    expect(screen.getByText(URL_VALUE)).toBeVisible()
    expect(getComputedStyle(screen.getByText(URL_VALUE)).getPropertyValue("user-select")).toBe("all")
  })

  test("with JavaScript, shows the button", () => {
    document.documentElement.classList.add("js")
    render(<CopyField value={URL_VALUE} />)
    expect(screen.getByRole("button", { name: "Copy" })).toBeVisible()
  })
})
