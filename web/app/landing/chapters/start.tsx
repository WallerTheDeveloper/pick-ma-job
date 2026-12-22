import { CopyField } from "@/components/copy-field"
import { buttonVariants } from "@/components/ui/button"
import { CONNECTOR_URL } from "@/lib/config"

/** The last call to action. It has no scene, and the page's footer closes it. */
export function StartChapter({ headingId }: { headingId: string }) {
  return (
    <div className="end">
      <h2 id={headingId}>Only the jobs you'd actually take.</h2>
      <CopyField wide label="Connector URL" value={CONNECTOR_URL} />
      <div className="go">
        <a href="#add" className={buttonVariants({ size: "xl" })}>
          See the six steps
        </a>
        <p>No account. Nothing stored. Free while it's a prototype.</p>
      </div>
    </div>
  )
}
