import { useEffect, useState } from "react";
import {
  AlertIcon,
  ArrowRightIcon,
  BriefcaseIcon,
  BulbIcon,
  CheckIcon,
  CursorIcon,
  FileIcon,
  HandIcon,
  PenIcon,
  PlayIcon,
  SearchIcon,
  SendIcon,
  ShieldIcon,
  SparkleIcon,
  TargetIcon,
  UserIcon,
} from "./icons";

const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

const STAGE_COUNT = 6;
const STAGE_MS = 2600;

const CURSOR_STOPS = [
  { left: "30%", top: "14%", name: "Scout", you: false },
  { left: "34%", top: "45%", name: "Writer", you: false },
  { left: "74%", top: "40%", name: "Reviewer", you: false },
  { left: "78%", top: "76%", name: "Verifier", you: false },
  { left: "14%", top: "92%", name: "You", you: true },
  { left: "14%", top: "92%", name: "You", you: true },
];

function agentStatus(stage: number, runsAt: number) {
  if (stage > runsAt) return { label: "Done", className: "agent-status done" };
  if (stage === runsAt) return { label: "Working", className: "agent-status running" };
  return { label: "Waiting", className: "agent-status" };
}

function HeroStage() {
  const [tick, setTick] = useState(reduceMotion ? 4 : 0);

  useEffect(() => {
    if (reduceMotion) {
      return;
    }
    const timer = setInterval(() => setTick((value) => value + 1), STAGE_MS);
    return () => clearInterval(timer);
  }, []);

  const stage = tick % STAGE_COUNT;
  const loop = Math.floor(tick / STAGE_COUNT);
  const cursor = CURSOR_STOPS[stage];
  const writer = agentStatus(stage, 1);
  const reviewer = agentStatus(stage, 2);
  const verifier = agentStatus(stage, 3);

  return (
    <div className="stage" aria-label="Illustration of Remui preparing a resume">
      <div className="float-card card-telegram" key={`telegram-${loop}`}>
        <div className="telegram-head">
          <span className="telegram-dot">
            <SendIcon size={15} />
          </span>
          <div className="card-label" style={{ flex: 1 }}>
            Telegram <span style={{ fontWeight: 500, textTransform: "none" }}>now</span>
          </div>
        </div>
        <strong>New job match</strong>
        <div className="job-meta">Junior Developer · Acme Software</div>
        <div className="job-meta">Saint John, NB · Hybrid · 78% fit</div>
        <div className="mini-buttons">
          <span className={stage >= 1 ? "active" : ""}>Tailor</span>
          <span>Skip</span>
          <span>Details</span>
        </div>
      </div>

      <div className="float-card card-agents">
        <div className="card-label">
          Agents at work
          <span className={stage >= 4 ? "agent-status done" : "agent-status running"}>
            {stage >= 4 ? "Ready" : "Running"}
          </span>
        </div>
        <div className="agent-row">
          <span className="agent-name">
            <PenIcon size={16} /> Writer <small>Claude</small>
          </span>
          <span className={writer.className}>{writer.label}</span>
        </div>
        <div className="agent-row">
          <span className="agent-name">
            <SearchIcon size={16} /> Reviewer <small>Grok</small>
          </span>
          <span className={reviewer.className}>{reviewer.label}</span>
        </div>
        <div className="agent-row">
          <span className="agent-name">
            <ShieldIcon size={16} /> Verifier <small>code</small>
          </span>
          <span className={verifier.className}>{verifier.label}</span>
        </div>
      </div>

      <div className={`float-card card-resume ${stage >= 2 ? "lit" : ""} ${stage >= 3 ? "verified" : ""}`}>
        <div className="resume-name">Alex Rivera</div>
        <div className="resume-role">Junior Software Developer</div>
        <div className="resume-section">Experience</div>
        <div className="resume-line">
          <p>
            Built a <span className="keyword">React</span> dashboard used by 40 volunteers
          </p>
          <span className="evidence-id">ev·07</span>
        </div>
        <div className="resume-line">
          <p>
            Automated reports with <span className="keyword">Python</span> and{" "}
            <span className="keyword">SQL</span>
          </p>
          <span className="evidence-id">ev·12</span>
        </div>
        <div className="resume-section">Projects</div>
        <div className="resume-line">
          <p>
            Job tracker API with <span className="keyword">FastAPI</span>
          </p>
          <span className="evidence-id">ev·21</span>
        </div>
        <div className="resume-line">
          <p>Deployed with Docker on a home server</p>
          <span className="evidence-id">ev·24</span>
        </div>
      </div>

      <div className="float-card card-verify">
        <div className="card-label">Evidence check</div>
        <div className={stage >= 3 ? "check-row on" : "check-row"}>
          <span>
            <CheckIcon size={13} />
          </span>
          Every line has an evidence ID
        </div>
        <div className={stage >= 3 ? "check-row on" : "check-row"} style={{ transitionDelay: "300ms" }}>
          <span>
            <CheckIcon size={13} />
          </span>
          4 of 5 keywords matched
        </div>
        <div className={stage >= 3 ? "check-row on" : "check-row"} style={{ transitionDelay: "600ms" }}>
          <span>
            <CheckIcon size={13} />
          </span>
          No invented content
        </div>
      </div>

      <div className={stage >= 4 ? "float-card card-approve show" : "float-card card-approve"}>
        <div className="card-label">Waiting on you</div>
        <strong>Resume ready to review</strong>
        <div className="score-row">
          <span className="score-chip">Coverage 82%</span>
          <span className="score-chip">Grok 9/10</span>
        </div>
        <div className="mini-buttons">
          <span className={stage >= 5 ? "active" : ""}>Approve</span>
          <span>Rewrite</span>
        </div>
      </div>

      {!reduceMotion && (
        <div
          className={cursor.you ? "stage-cursor you" : "stage-cursor"}
          style={{ left: cursor.left, top: cursor.top }}
          aria-hidden="true"
        >
          <CursorIcon />
          <b>{cursor.name}</b>
        </div>
      )}

      <span className="illustrative">Illustrative example</span>
    </div>
  );
}

type Props = {
  onStart: () => void;
};

export default function Landing({ onStart }: Props) {
  return (
    <div className="landing">
      <header className="nav">
        <div className="container nav-inner">
          <a href="#top" className="wordmark">
            Remui <span>AI</span>
          </a>
          <nav className="nav-links" aria-label="Sections">
            <a href="#agents">Agents</a>
            <a href="#how">How it works</a>
            <a href="#telegram">Telegram</a>
            <a href="#trust">Trust</a>
          </nav>
          <button type="button" className="primary-button" onClick={onStart}>
            Get started
          </button>
        </div>
      </header>

      <main id="top">
        <section className="hero">
          <div className="container hero-grid">
            <div>
              <span className="eyebrow">
                <SparkleIcon size={15} /> Intelligent career automation
              </span>
              <h1>
                Your next opportunity, <em>without the endless work.</em>
              </h1>
              <p className="hero-lede">
                Remui finds jobs that fit you, coordinates AI agents to prepare evidence-backed
                resumes, and keeps every decision in your hands.
              </p>
              <div className="hero-actions">
                <button type="button" className="primary-button" onClick={onStart}>
                  Get started <ArrowRightIcon />
                </button>
                <a href="#how" className="secondary-button">
                  <PlayIcon /> See how it works
                </a>
              </div>
              <ul className="trust-cues">
                <li>
                  <ShieldIcon size={18} /> No invented experience
                </li>
                <li>
                  <SparkleIcon size={18} /> Multi-agent tailoring
                </li>
                <li>
                  <HandIcon size={18} /> You stay in control
                </li>
              </ul>
            </div>
            <HeroStage />
          </div>
        </section>

        <section className="section" id="agents">
          <div className="container">
            <div className="section-head">
              <span className="eyebrow">The agents</span>
              <h2>
                A small team, <em>one honest resume.</em>
              </h2>
              <p className="section-lede">
                Each agent has one job. Remui coordinates them, and nothing reaches you until the
                evidence checks out.
              </p>
            </div>

            <div className="agents-grid">
              <div className="orbit" aria-hidden="true">
                <svg className="links" viewBox="0 0 100 86">
                  <path className="link" d="M50 43 L50 11" />
                  <path className="link" d="M50 43 L17 67" />
                  <path className="link" d="M50 43 L83 67" />
                  <path className="link" d="M50 11 Q 18 22 17 67" />
                  <path className="link" d="M17 67 Q 50 92 83 67" />
                  <path className="link" d="M83 67 Q 82 22 50 11" />
                </svg>
                <div className="node node-center">
                  <span className="wordmark">Remui</span>
                </div>
                <div className="node node-agent writer">
                  <PenIcon size={22} />
                  Writer
                  <small>Claude</small>
                </div>
                <div className="node node-agent reviewer">
                  <SearchIcon size={22} />
                  Reviewer
                  <small>Grok</small>
                </div>
                <div className="node node-agent verifier">
                  <ShieldIcon size={22} />
                  Verifier
                  <small>code</small>
                </div>
              </div>

              <div className="agent-cards">
                <article className="agent-card">
                  <span className="icon-badge">
                    <PenIcon />
                  </span>
                  <div>
                    <h3>
                      Writer <small>Claude</small>
                    </h3>
                    <p>Drafts a tailored resume using only entries from your master file.</p>
                  </div>
                </article>
                <article className="agent-card">
                  <span className="icon-badge">
                    <SearchIcon />
                  </span>
                  <div>
                    <h3>
                      Reviewer <small>Grok</small>
                    </h3>
                    <p>Researches the company, scores the draft and sends back a critique.</p>
                  </div>
                </article>
                <article className="agent-card">
                  <span className="icon-badge">
                    <ShieldIcon />
                  </span>
                  <div>
                    <h3>
                      Verifier <small>plain code</small>
                    </h3>
                    <p>Deletes any line whose evidence ID is not in your master file. No exceptions.</p>
                  </div>
                </article>
              </div>
            </div>
          </div>
        </section>

        <section className="section journey" id="how">
          <div className="container">
            <div className="section-head centered">
              <span className="eyebrow">How it works</span>
              <h2>
                From job posting to <em>a resume you approve.</em>
              </h2>
            </div>
            <ol className="steps">
              <li className="step">
                <div className="step-number">01</div>
                <h3>Discover</h3>
                <p>Remui checks company boards and job search three times a day and filters by your setup.</p>
                <div className="step-sample">
                  <b>Junior Developer</b> · Acme Software
                  <br />
                  Saint John, NB · 78% fit
                </div>
              </li>
              <li className="step">
                <div className="step-number">02</div>
                <h3>Understand</h3>
                <p>Requirements are pulled out and matched against your verified experience.</p>
                <div className="step-sample">
                  <b>Matched:</b> Python, React, SQL
                  <br />
                  <b>Missing:</b> Docker
                </div>
              </li>
              <li className="step">
                <div className="step-number">03</div>
                <h3>Prepare</h3>
                <p>The Writer drafts, the Reviewer critiques, for up to three rounds.</p>
                <div className="step-sample">
                  <b>Round 2 of 3</b>
                  <br />
                  Grok 9/10 · Coverage 82%
                </div>
              </li>
              <li className="step">
                <div className="step-number">04</div>
                <h3>You decide</h3>
                <p>Approve, ask for a rewrite or skip. You submit the application yourself.</p>
                <div className="step-sample">
                  <b>Saved:</b> Acme_Junior_Developer.pdf
                </div>
              </li>
            </ol>
          </div>
        </section>

        <section className="section" id="telegram">
          <div className="container split">
            <div>
              <span className="eyebrow">Telegram and web</span>
              <h2>
                Jobs come to your phone. <em>Setup lives on the web.</em>
              </h2>
              <p className="section-lede">
                Configure Remui once in your browser. After that, everything you need to act on
                arrives in a Telegram chat.
              </p>
              <ul className="feature-list">
                <li>
                  <span className="icon-badge">
                    <BriefcaseIcon />
                  </span>
                  <div>
                    <strong>Cards in batches of 10</strong>
                    <span>Tap Tailor, Skip, Details or I applied. Best matches first, until you reach your daily goal.</span>
                  </div>
                </li>
                <li>
                  <span className="icon-badge">
                    <BulbIcon />
                  </span>
                  <div>
                    <strong>Gap questions, not guesses</strong>
                    <span>Missing a must-have? Remui asks you instead of making it up.</span>
                  </div>
                </li>
                <li>
                  <span className="icon-badge">
                    <FileIcon />
                  </span>
                  <div>
                    <strong>Approve the PDF in chat</strong>
                    <span>Open the finished resume on your phone and approve it in one tap.</span>
                  </div>
                </li>
              </ul>
            </div>

            <div className="phone" aria-hidden="true">
              <div className="phone-screen">
                <div className="phone-top">
                  <span className="telegram-dot">
                    <SendIcon size={15} />
                  </span>
                  <div>
                    Remui
                    <small>bot</small>
                  </div>
                </div>
                <div className="bubble">
                  <strong>Junior Developer · Acme Software</strong>
                  Saint John, NB · Hybrid · posted 3 h ago
                  <br />
                  Fit 78% · Python, React, SQL
                  <div className="mini-buttons">
                    <span className="active">Tailor</span>
                    <span>Skip</span>
                    <span>Details</span>
                  </div>
                </div>
                <div className="bubble">
                  The posting asks for <b>Docker</b>. Do you have it?
                  <div className="mini-buttons">
                    <span>Have it</span>
                    <span>Learning</span>
                    <span>No</span>
                  </div>
                </div>
                <div className="bubble mine">Learning</div>
                <div className="bubble">
                  <strong>Acme_Junior_Developer.pdf</strong>
                  Coverage 82% · Grok 9/10
                  <div className="mini-buttons">
                    <span className="active">Approve</span>
                    <span>Rewrite</span>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        <section className="section trust" id="trust">
          <div className="container">
            <div className="section-head">
              <span className="eyebrow">Trust and control</span>
              <h2>
                AI should make your experience clearer, <em>not invent it.</em>
              </h2>
              <p className="section-lede">
                Three rules are built into the code, not left to a prompt.
              </p>
            </div>
            <div className="trust-grid">
              <article className="trust-card">
                <span className="icon-badge">
                  <TargetIcon />
                </span>
                <h3>Evidence-backed writing</h3>
                <p>Every resume line carries an evidence ID from your master file.</p>
                <div className="trust-sample">
                  ev·12 Automated reports with Python
                  <br />
                  <span className="removed">Led a team of 12 engineers</span> removed
                </div>
              </article>
              <article className="trust-card">
                <span className="icon-badge">
                  <AlertIcon />
                </span>
                <h3>Honest gap questions</h3>
                <p>When a must-have is missing, Remui asks. It never fills the gap silently.</p>
                <div className="trust-sample">
                  Do you have Kubernetes experience?
                  <div className="mini-buttons">
                    <span>Have it</span>
                    <span>Learning</span>
                    <span>No</span>
                  </div>
                </div>
              </article>
              <article className="trust-card">
                <span className="icon-badge">
                  <UserIcon />
                </span>
                <h3>You approve, you apply</h3>
                <p>Remui prepares. It never submits an application or sends an email for you.</p>
                <div className="trust-sample">
                  Gmail access is read-only. Status changes wait for your tap.
                </div>
              </article>
            </div>
          </div>
        </section>

        <section className="section">
          <div className="container">
            <div className="cta-panel">
              <h2>Set up Remui in two minutes.</h2>
              <p>Tell it what you want once. Your first job cards arrive in Telegram at the next check.</p>
              <button type="button" className="primary-button" onClick={onStart}>
                Get started <ArrowRightIcon />
              </button>
            </div>
          </div>
        </section>
      </main>

      <footer className="footer">
        <div className="container footer-inner">
          <span className="wordmark" style={{ fontSize: 22 }}>
            Remui <span>AI</span>
          </span>
          <span>Version 0 · Runs on your own machine · Never submits applications for you</span>
        </div>
      </footer>
    </div>
  );
}
