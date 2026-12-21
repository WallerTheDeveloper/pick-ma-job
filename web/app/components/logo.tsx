import { useEffect, useRef } from "react"

import { mountLogo, type MountedLogo } from "@/lib/logo/pickmajob-logo.js"
import wordmark from "@/lib/logo/pickmajob-logo-primary.svg?raw"

// The same object on every render: React then never writes the static SVG over the animated one.
const STATIC_WORDMARK = { __html: wordmark }

export function Logo() {
  const hostRef = useRef<HTMLSpanElement>(null)
  const logoRef = useRef<MountedLogo | null>(null)

  useEffect(() => {
    const logo = mountLogo(hostRef.current!, { tone: "dark" })
    logoRef.current = logo
    return () => {
      logo.destroy()
      logoRef.current = null
    }
  }, [])

  return (
    // mountLogo replays when its host gets focus, but the host is inside the link that takes it.
    <a href="#story" aria-label="Pick Ma Job home" className="block" onFocus={() => logoRef.current?.play()}>
      <span
        ref={hostRef}
        className="block w-[169px] [@media(max-width:600px)]:hidden [&>svg]:h-auto [&>svg]:w-full wordmark"
        dangerouslySetInnerHTML={STATIC_WORDMARK}
      />
      <img
        src="/pickmajob-favicon.svg"
        alt=""
        // Hidden on wide screens, where lazy loading also skips the download.
        loading="lazy"
        width={30}
        height={30}
        className="hidden size-[30px] max-w-none [@media(max-width:600px)]:block"
      />
    </a>
  )
}
