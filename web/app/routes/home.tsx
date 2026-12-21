import { SiteFooter } from "@/components/site-footer"
import { SiteHeader } from "@/components/site-header"

export default function Home() {
  return (
    <>
      <SiteHeader />
      <main id="main" tabIndex={-1}>
        <h1 className="px-4 pt-24">Pick Ma Job</h1>
      </main>
      <SiteFooter />
    </>
  )
}
