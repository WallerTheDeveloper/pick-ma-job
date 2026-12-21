import type { ReactNode } from "react"
import { Links, Meta, Outlet, Scripts, ScrollRestoration } from "react-router"

import { buttonVariants } from "@/components/ui/button"

import "./app.css"

const SITE_URL = "https://pickmajob.cc"
const TITLE = "Pick Ma Job: only the jobs you'd actually take"
const DESCRIPTION =
  "Add Pick Ma Job to Claude as a connector. Claude searches jobs in languages you speak and countries where you may work, and shows only the good fits."
const IMAGE_URL = `${SITE_URL}/og-image-1200x630.png`
const IMAGE_ALT = "Pick Ma Job, a job search connector for Claude. See only the jobs you can actually take."

// Runs before the first paint, so the page never shows the state without JavaScript first.
const MODE_SCRIPT = {
  __html: `document.documentElement.classList.add("js", matchMedia("(prefers-reduced-motion: reduce)").matches ? "still" : "motion")`,
}

export function meta() {
  return [
    { title: TITLE },
    { name: "description", content: DESCRIPTION },
    { tagName: "link", rel: "canonical", href: `${SITE_URL}/` },
    { property: "og:type", content: "website" },
    { property: "og:site_name", content: "Pick Ma Job" },
    { property: "og:url", content: `${SITE_URL}/` },
    { property: "og:title", content: TITLE },
    { property: "og:description", content: DESCRIPTION },
    { property: "og:image", content: IMAGE_URL },
    { property: "og:image:width", content: "1200" },
    { property: "og:image:height", content: "630" },
    { property: "og:image:alt", content: IMAGE_ALT },
    { name: "twitter:card", content: "summary_large_image" },
    { name: "twitter:title", content: TITLE },
    { name: "twitter:description", content: DESCRIPTION },
    { name: "twitter:image", content: IMAGE_URL },
    { name: "twitter:image:alt", content: IMAGE_ALT },
  ]
}

export function Layout({ children }: { children: ReactNode }) {
  return (
    // The mode script adds classes to <html> before React hydrates it.
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={MODE_SCRIPT} />
        <meta charSet="utf-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <meta name="theme-color" content="#0B0C0F" />
        <link rel="icon" href="/favicon.ico" sizes="48x48" />
        <link rel="icon" href="/favicon.svg" type="image/svg+xml" />
        <link rel="apple-touch-icon" href="/apple-touch-icon.png" />
        <link rel="manifest" href="/site.webmanifest" />
        <Meta />
        <Links />
      </head>
      <body>
        <a
          href="#main"
          className={buttonVariants({ className: "fixed top-3 left-4 z-30 not-focus:sr-only" })}
        >
          Skip to content
        </a>
        {children}
        <ScrollRestoration />
        <Scripts />
      </body>
    </html>
  )
}

export default function App() {
  return <Outlet />
}
