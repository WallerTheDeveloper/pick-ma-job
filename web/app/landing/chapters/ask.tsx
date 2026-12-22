import { CopyField } from "@/components/copy-field"
import { MESSAGE, MESSAGE_PARTS } from "@/landing/scenes/message"

/** An example first message. `createMessageScene` types it, and lights each chip once its part is there. */
export function AskChapter({ headingId }: { headingId: string }) {
  return (
    <div className="pin std alt">
      <div className="hd">
        <h2 id={headingId}>Tell Claude three things.</h2>
        <p className="note">Then add your role and experience for sharper scores.</p>
      </div>
      <div className="vis">
        <div className="compose">
          <div className="box">
            <p className="typed">
              {MESSAGE_PARTS.map(({ text, key }) => (
                // The scene moves the text between the two spans. Both are laid out, so no line jumps.
                <span key={text} className="part" data-k={key}>
                  <span>{text}</span>
                  <span className="rest" />
                </span>
              ))}
            </p>
            <div className="brow">
              <CopyField text={MESSAGE} buttonLabel="Copy message" />
              <span className="send" aria-hidden="true">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4">
                  <path d="M12 19V5M5 12l7-7 7 7" />
                </svg>
              </span>
            </div>
          </div>
          <ul className="req" aria-label="What your message needs">
            <li data-k="lang">Languages you speak</li>
            <li data-k="work">Countries where you may work</li>
            <li data-k="live">Country you live in</li>
            <li data-k="opt">Optional: role and experience</li>
          </ul>
        </div>
      </div>
    </div>
  )
}
