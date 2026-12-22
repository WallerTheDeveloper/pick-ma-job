import { CopyField } from "@/components/copy-field"
import { CONNECTOR_URL } from "@/lib/config"

/** The first chapter's pinned block. `createFilterScene` draws it and updates its tags and steps. */
export function FilterChapter({ headingId }: { headingId: string }) {
  return (
    <div className="pin stage">
      <canvas className="scene" aria-hidden="true" />
      <div className="tags" aria-hidden="true">
        <span className="tag src" data-k="src">
          <i />
          Public job boards
        </span>
        <span className="tag" data-k="g0">
          <i />
          Languages you speak
        </span>
        <span className="tag" data-k="g1">
          <i />
          Where you may work
        </span>
        <span className="tag" data-k="g2">
          <i />
          Fit 7/10 or more
        </span>
        <span className="tag" data-k="out">
          <i />
          Your chat
        </span>
      </div>
      <div className="hero">
        <h1 id={headingId}>Only the jobs you'd actually take.</h1>
        <p className="lede">
          Add Pick Ma Job to Claude as a connector. Claude searches jobs written in languages you speak, in countries
          where you may work, scores each one out of 10 and shows only those at 7 or above.
        </p>
        <CopyField label="Connector URL" value={CONNECTOR_URL} />
        <p className="sub">
          <a className="lnk" href="#add">
            How to add it
          </a>
          <span>No account. Nothing stored.</span>
        </p>
      </div>
      <ol className="steps">
        {/* Phones show only the active step, so one has to be active before the script runs. */}
        <li className="on">
          <b>Job boards</b>Postings from companies' public job boards.
        </li>
        <li>
          <b>Language</b>Dropped if it isn't written in a language you speak.
        </li>
        <li>
          <b>Work rights</b>Dropped if you can't work there. Remote only if open to your country.
        </li>
        <li>
          <b>Fit</b>Your Claude scores each job out of 10. Below 7 is dropped.
        </li>
        <li>
          <b>Your chat</b>Up to 20 jobs, best first. You apply on the employer's site.
        </li>
      </ol>
      <p className="hint" aria-hidden="true">
        Scroll to follow one search ↓
      </p>
    </div>
  )
}
