import type { ReactNode } from "react"

function Icon({ children }: { children: ReactNode }) {
  return (
    <svg
      width="22"
      height="22"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      aria-hidden="true"
    >
      {children}
    </svg>
  )
}

/** What the user told Claude, which `createPrivacyScene` turns to dust, and what that means for them. */
export function PrivacyChapter({ headingId }: { headingId: string }) {
  return (
    <div className="pin std">
      <div className="hd">
        <h2 id={headingId}>Used for one search. Then gone.</h2>
      </div>
      <div className="vis">
        <div className="pv">
          <canvas className="dust" aria-hidden="true" />
          <div className="prof">
            <div className="in">
              <span className="note">What you told Claude</span>
              <dl>
                <dt>Speaks</dt>
                <dd>English, German</dd>
                <dt>May work in</dt>
                <dd>Germany, EU</dd>
                <dt>Lives in</dt>
                <dd>Germany</dd>
                <dt>Role</dt>
                <dd>Backend engineer, 5 years of Python</dd>
              </dl>
            </div>
            <span className="gl" aria-hidden="true">
              Nothing kept
            </span>
          </div>
          <ul className="pvs">
            <li>
              <Icon>
                <circle cx="12" cy="8" r="4" />
                <path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6M3 3l18 18" />
              </Icon>
              No account
            </li>
            <li>
              <Icon>
                <ellipse cx="12" cy="5" rx="8" ry="3" />
                <path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M3 3l18 18" />
              </Icon>
              Nothing stored
            </li>
            <li>
              <Icon>
                <path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" />
              </Icon>
              You apply on the employer's site
            </li>
          </ul>
        </div>
      </div>
    </div>
  )
}
