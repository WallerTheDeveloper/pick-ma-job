/** What the search covers. `createCoverageScene` draws it and places its tags. */
export function LimitsChapter({ headingId }: { headingId: string }) {
  return (
    <div className="pin std alt">
      <div className="hd">
        <h2 id={headingId}>What it covers today.</h2>
        <ul className="lim">
          <li>Companies' public job boards only.</li>
          <li>Mostly tech and startup companies.</li>
          <li>More sources are coming.</li>
        </ul>
      </div>
      <div className="vis">
        <canvas className="scene" aria-hidden="true" />
        <div className="tags" aria-hidden="true">
          <span className="tag" data-k="tech">
            <i />
            Tech and startups
          </span>
          <span className="tag src" data-k="other">
            <i />
            <span>
              Other sectors<span className="more">: more coming</span>
            </span>
          </span>
        </div>
      </div>
    </div>
  )
}
