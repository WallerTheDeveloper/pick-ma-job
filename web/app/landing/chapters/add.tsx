import type { CSSProperties } from "react"

import { CopyField } from "@/components/copy-field"
import { CONNECTOR_URL } from "@/lib/config"

const HELP_URL =
  "https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp"

/** Rows that stand for connectors the user already has. */
const OTHER_CONNECTORS = (
  <>
    <div className="mrow">
      <i />
    </div>
    <div className="mrow">
      <i className="short" />
    </div>
  </>
)

const NAME_FIELD = (
  <div className="fld">
    <small>Name</small>
    <div className="inp">Pick Ma Job</div>
  </div>
)

/**
 * How to add the connector, beside a mock-up of the settings. `createSetupScene` shows one screen
 * (`data-s`) at a time and moves the cursor between the targets (`data-t`).
 */
export function AddChapter({ headingId }: { headingId: string }) {
  return (
    <div className="pin std">
      <div className="hd">
        <h2 id={headingId}>Add it to Claude once.</h2>
        <CopyField label="Connector URL" value={CONNECTOR_URL} />
        <p className="note">
          Free plan: one custom connector.{" "}
          <a className="lnk" href={HELP_URL}>
            Claude's help
          </a>
        </p>
      </div>
      <div className="vis">
        <div className="mock" aria-hidden="true">
          <div className="mtop">
            <i />
            <i />
            <i />
          </div>
          <div className="mbody">
            <div className="mside">
              <span>New chat</span>
              <span>Chats</span>
              <span className="hl">Customize</span>
              <span className="hl sb" data-t="connectors">
                Connectors
              </span>
            </div>
            <div className="mmain">
              <div className="scr" data-s="start">
                <div className="mh">
                  Connectors<span className="mb">+ Add</span>
                </div>
                {OTHER_CONNECTORS}
              </div>
              <div className="scr" data-s="add-menu">
                <div className="mh">
                  Connectors
                  <span className="mb" data-t="add">
                    + Add
                  </span>
                </div>
                {OTHER_CONNECTORS}
                <div className="menu a1">
                  <span data-t="custom">Add custom connector</span>
                  <span>
                    <i className="ph" />
                  </span>
                </div>
              </div>
              <div className="scr" data-s="url">
                <div className="dlg">
                  <div className="mh">Add custom connector</div>
                  <div className="fld">
                    <small>URL</small>
                    <div className="inp" data-t="url">
                      <span className="url">{CONNECTOR_URL}</span>
                    </div>
                  </div>
                  <div className="dr">
                    <span className="mb pri" data-t="continue">
                      Continue
                    </span>
                  </div>
                </div>
              </div>
              <div className="scr" data-s="sign-in">
                <div className="dlg">
                  <div className="mh">Add custom connector</div>
                  {NAME_FIELD}
                  <div className="fld">
                    <small>Sign-in method</small>
                    <div className="inp" data-t="sign-in">
                      No sign-in<span className="ck">✓</span>
                    </div>
                  </div>
                </div>
              </div>
              <div className="scr" data-s="confirm">
                <div className="dlg">
                  <div className="mh">Add custom connector</div>
                  {NAME_FIELD}
                  <div className="fld">
                    <small>Sign-in method</small>
                    <div className="inp">
                      No sign-in<span className="ck">✓</span>
                    </div>
                  </div>
                  <div className="dr">
                    <span className="mb pri" data-t="confirm">
                      Add
                    </span>
                  </div>
                </div>
              </div>
              <div className="scr" data-s="added">
                <div className="mh">
                  Connectors<span className="mb">+ Add</span>
                </div>
                <div className="mrow new">
                  <b>Pick Ma Job</b>
                  <span className="ok">Added</span>
                </div>
                {OTHER_CONNECTORS}
              </div>
              <div className="scr" data-s="chat">
                <div className="mh">New chat</div>
                <div className="menu a2">
                  <span data-t="chat-connectors">Connectors ›</span>
                  <span>
                    <i className="ph" />
                  </span>
                </div>
                <div className="menu a3">
                  <span>
                    Pick Ma Job
                    <i className="tog" data-t="switch" />
                  </span>
                </div>
                <div className="comp">
                  <span className="plus" data-t="plus">
                    +
                  </span>
                  Find me jobs…
                </div>
              </div>
            </div>
          </div>
          <span className="cur" />
        </div>
      </div>
      <ol className="steps" style={{ "--n": 6 } as CSSProperties}>
        {/* Phones show only the active step, so one has to be active before the script runs. */}
        <li className="on">
          <b>Step 1</b>Customize → Connectors
        </li>
        <li>
          <b>Step 2</b>+ Add → Add custom connector
        </li>
        <li>
          <b>Step 3</b>Paste the URL → Continue
        </li>
        <li>
          <b>Step 4</b>Sign-in method: No sign-in
        </li>
        <li>
          <b>Step 5</b>Click Add
        </li>
        <li>
          <b>Step 6</b>In a chat: + → Connectors → turn on Pick Ma Job
        </li>
      </ol>
    </div>
  )
}
