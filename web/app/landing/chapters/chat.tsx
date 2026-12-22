import { MESSAGE } from "@/landing/scenes/message"

/** When a part of the reply appears, and the label that points at it. */
type Label = readonly [at: number, text: string]

interface Job {
  /** When the job appears, as a share of the chapter's progress. */
  at: number
  title: string
  company: string
  meta: string
  why: string
  labels?: { title: Label; why: Label; link: Label }
}

const JOBS: Job[] = [
  {
    at: 0.28,
    title: "9/10 · Backend Engineer, Payments",
    company: "Acme Pay",
    meta: "Berlin, DE · Hybrid · Full-time · Posted 2 days ago",
    why: "5 years of Python, and this team builds payment APIs in Python.",
    labels: {
      title: [0.36, "fit out of 10"],
      why: [0.42, "why it fits"],
      link: [0.48, "employer's own page"],
    },
  },
  {
    at: 0.56,
    title: "8/10 · Senior Python Developer",
    company: "Nordlicht Labs",
    meta: "Remote, open to Germany · Full-time · Posted 5 days ago",
    why: "Python data services, and the team works in English and German.",
  },
  {
    at: 0.66,
    title: "8/10 · Platform Engineer",
    company: "Fernweh Freight",
    meta: "Hamburg, DE · On-site · Full-time · Posted 1 week ago",
    why: "backend work with Python tooling, in a country where you can work.",
  },
  {
    at: 0.76,
    title: "7/10 · Backend Developer",
    company: "Kiezbank",
    meta: "Munich, DE · Hybrid · Posted 3 days ago",
    why: "Python and Go. Go is a stretch; the rest is a close match.",
  },
]

function LabelTag({ label }: { label?: Label }) {
  if (!label) return null
  const [at, text] = label
  return (
    <em className="tg" data-at={at}>
      {text}
    </em>
  )
}

/** An example reply. `createChatScene` shows each `data-at` element once the progress reaches it. */
export function ChatChapter({ headingId }: { headingId: string }) {
  return (
    <div className="pin std alt">
      <div className="hd">
        <h2 id={headingId}>Up to 20 jobs. Best first.</h2>
        <p className="note">Example reply. The companies are made up.</p>
      </div>
      <div className="vis">
        <div className="chat" role="figure" aria-label="Example chat reply">
          <div className="cin">
            <p className="you" data-at={0.1}>
              {MESSAGE}
            </p>
            <p data-at={0.2}>I found 4 jobs that scored 7/10 or more for you, best first.</p>
            {JOBS.map(({ at, title, company, meta, why, labels }) => (
              <div key={company} className="job" data-at={at}>
                <p className="t">
                  {title} <span className="co">— {company}</span>
                  <LabelTag label={labels?.title} />
                </p>
                <p className="meta">{meta}</p>
                <p>
                  Why: {why}
                  <LabelTag label={labels?.why} />
                </p>
                <p className="vp">
                  View posting{" "}
                  <svg
                    width="14"
                    height="14"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    aria-hidden="true"
                  >
                    <path d="M7 17 17 7M8 7h9v9" />
                  </svg>
                  <LabelTag label={labels?.link} />
                </p>
              </div>
            ))}
            <p data-at={0.86}>You apply on each employer's own site. Want me to try more job titles?</p>
          </div>
        </div>
      </div>
    </div>
  )
}
