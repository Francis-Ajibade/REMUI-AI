import { useEffect, useState } from "react";
import type { AgentEvent } from "./GhostLayer";

const API_URL = "http://127.0.0.1:8000";

export type Choice = { label: string; value: string };
export type QuestionItem = {
  idx: number;
  kind: string;
  about: string;
  entry_id: string | null;
  line: string | null;
  ask: string;
  choices: Choice[];
  reply: string | null;
};
export type WaitingJob = { key: string; company: string; title: string; since: string; questions: QuestionItem[] };

const KIND_NAMES: Record<string, string> = {
  gap: "Skill gap", tool: "Tool", metric: "Number", stretch: "Can you defend it", disagreement: "Writer vs Reviewer",
};

/** Every run paused for answers. Refreshes on any agent event, since an answer or a pause changes it. */
export function useWaiting(): [WaitingJob[], () => void] {
  const [waiting, setWaiting] = useState<WaitingJob[]>([]);
  const load = () => {
    fetch(API_URL + "/questions")
      .then((r) => (r.ok ? r.json() : null))
      .then((rows: WaitingJob[] | null) => rows && setWaiting(rows))
      .catch(() => undefined);
  };
  useEffect(() => {
    load();
    const onEvent = (raw: Event) => {
      const event = (raw as CustomEvent<AgentEvent>).detail;
      if (event.type === "waiting" || event.type === "resumed" || event.agent === "you") load();
    };
    window.addEventListener("agent-event", onEvent);
    return () => window.removeEventListener("agent-event", onEvent);
  }, []);
  return [waiting, load];
}

export function openResume(key: string) {
  window.history.pushState(null, "", `/resume?job=${key}`);
  window.dispatchEvent(new PopStateEvent("popstate")); // the app routes on popstate
}

function labelFor(question: QuestionItem): string {
  const choice = question.choices.find((c) => c.value === question.reply);
  return choice ? choice.label : question.reply ?? "";
}

export function QuestionCard({ jobKey, question, total, focused, onFocus, onSaved }: {
  jobKey: string; question: QuestionItem; total: number; focused: boolean;
  onFocus: () => void; onSaved: () => void;
}) {
  const [text, setText] = useState("");
  const [editing, setEditing] = useState(question.reply === null);
  const [saving, setSaving] = useState(false);
  useEffect(() => setEditing(question.reply === null), [question.reply]);

  async function send(reply: string) {
    if (!reply.trim() || saving) return;
    setSaving(true);
    const response = await fetch(`${API_URL}/jobs/${jobKey}/answers`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ idx: question.idx, reply: reply.trim() }),
    }).catch(() => null);
    setSaving(false);
    if (response?.ok) {
      setText("");
      setEditing(false);
      onSaved();
    }
  }

  return (
    <article className={`q-card${focused ? " focused" : ""}${question.reply !== null ? " answered" : ""}`}
             data-agent-target={`question-${question.idx}`} onMouseEnter={onFocus} onFocus={onFocus}>
      <header className="q-head">
        <span className="q-num">{question.idx + 1} of {total}</span>
        <span className="q-kind">{KIND_NAMES[question.kind] ?? question.kind}</span>
        <span className="q-about">{question.about}</span>
      </header>
      <p className="q-ask">{question.ask}</p>
      {question.line ? <blockquote className="q-line">{question.line}</blockquote> : null}
      {!editing && question.reply !== null ? (
        <div className="q-saved">
          <span>Saved: <strong>{labelFor(question)}</strong></span>
          <button type="button" className="q-link" onClick={() => setEditing(true)}>Change</button>
        </div>
      ) : (
        <>
          {question.choices.length ? (
            <div className="q-choices">
              {question.choices.map((choice) => (
                <button key={choice.value} type="button" className="q-choice" disabled={saving}
                        onClick={() => send(choice.value)}>{choice.label}</button>
              ))}
            </div>
          ) : null}
          <textarea className="q-input" rows={2} value={text} placeholder="Or answer in your own words"
                    onChange={(e) => setText(e.target.value)}
                    onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) send(text); }} />
          <div className="q-actions">
            <span className="q-hint">⌘ Enter to send</span>
            <button type="button" className="q-send" disabled={!text.trim() || saving} onClick={() => send(text)}>
              {saving ? "Saving" : "Send"}
            </button>
          </div>
        </>
      )}
    </article>
  );
}

/** The side panel on the Resume page: answer beside the draft, then Continue starts round 2. */
export function QuestionsPanel({ job, onFocusLine, onChanged }: {
  job: WaitingJob; onFocusLine: (line: string | null) => void; onChanged: () => void;
}) {
  const [focused, setFocused] = useState<number | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const answered = job.questions.filter((q) => q.reply !== null).length;

  async function carryOn() {
    setStatus("Starting the rewrite");
    const response = await fetch(`${API_URL}/jobs/${job.key}/continue`, { method: "POST" }).catch(() => null);
    const result = response?.ok ? await response.json() : { message: "The Remui server didn't answer." };
    setStatus(result.message);
    onChanged();
  }

  return (
    <aside className="q-panel" aria-label="Questions">
      <div className="pane-bar">
        <span className="pane-title">Questions</span>
        <span className="waiting-pill" data-agent-target="waiting-badge">{answered} of {job.questions.length} answered</span>
      </div>
      <p className="q-intro">Round 1 is done. Your answers go to the Writer for round 2. Skip any you don't want to answer.</p>
      <div className="q-list">
        {job.questions.map((question) => (
          <QuestionCard key={`${job.key}-${question.idx}`} jobKey={job.key} question={question}
                        total={job.questions.length} focused={focused === question.idx}
                        onFocus={() => { setFocused(question.idx); onFocusLine(question.line); }}
                        onSaved={onChanged} />
        ))}
      </div>
      <footer className="q-foot">
        {status ? <span className="q-status">{status}</span> : null}
        <button type="button" className="q-continue" onClick={carryOn} disabled={status !== null}>
          Continue with {answered} answer{answered === 1 ? "" : "s"}
        </button>
      </footer>
    </aside>
  );
}

/** Overview: one card per job waiting on you. Clicking opens its resume with the questions beside it. */
export function WaitingCards() {
  const [waiting] = useWaiting();
  if (!waiting.length) return null;
  return (
    <section className="pane waiting-pane" aria-label="Waiting for you">
      <h2 className="pane-title">Waiting for you</h2>
      <div className="waiting-cards">
        {waiting.map((job) => {
          const answered = job.questions.filter((q) => q.reply !== null).length;
          return (
            <button key={job.key} type="button" className="waiting-card" data-agent-target={`job-${job.key}`}
                    onClick={() => openResume(job.key)}>
              <span className="waiting-card-company">{job.company}</span>
              <span className="waiting-card-role">{job.title}</span>
              <span className="waiting-card-count">
                {job.questions.length - answered} of {job.questions.length} questions left
              </span>
              <span className="waiting-card-go">Answer →</span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
