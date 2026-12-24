import { useEffect, useRef, useState } from "react";
import type { JobDetail } from "./types";
import type { AgentEvent } from "./GhostLayer";
import { QuestionCard, useWaiting } from "./Questions";
import { API_URL } from "./config";

const POLL_MS = 700;
const NEW = "new";
const MIN_DESCRIPTION = 300;

type Line = { text: string; evidence_ids?: string[] };
type Entry = { entry_id?: string; heading?: string; lines?: Line[] };
type PartialResume = { summary?: string; experience?: Entry[]; projects?: Entry[]; skills?: string[] };
type Change = { line_id?: string; text?: string };
type Live = {
  kind: "writing" | "patching";
  round: number;
  text: string;
  partial: { resume?: PartialResume; changes?: Change[]; summary?: string; keywords?: { term?: string }[] };
};
type Preview = {
  status: string;
  summary: string;
  entries: { entry_id: string; heading: string; lines: Line[] }[];
  skills: string[];
  has_pdf: boolean;
  source?: string;
};
type Session = { key: string; company: string; title: string; status: string; active: string | null };

type Step = { id: number; icon: string; text: string; failed: boolean };
type Item =
  | { kind: "steps"; id: number; steps: Step[] }
  | { kind: "asked"; id: number; questions: string[] }
  | { kind: "answers"; id: number; replies: { about: string; reply: string }[] }
  | { kind: "note"; id: number; text: string };

const tex = (text: string) => text.replace(/([&%$#_{}])/g, "\\$1");

/** The resume as LaTeX: the compiled resume.tex once there is one, the Writer's output in the same macros while it types. */
function sourceLines(live: Live | null, preview: Preview | null): string[] {
  if (!live && preview?.source) return preview.source.trimEnd().split("\n");
  if (live?.kind === "patching") {
    const out = [`% round ${live.round}: only the lines that change`];
    for (const change of live.partial.changes ?? []) {
      if (!change.line_id) continue;
      out.push(change.text ? `\\item ${tex(change.text)}   % ${change.line_id}` : `% ${change.line_id} removed`);
    }
    if (live.partial.summary) out.push("\\section*{Summary}", tex(live.partial.summary));
    return out;
  }
  const resume: PartialResume | undefined = live?.partial.resume ??
    (preview && preview.status !== "none"
      ? { summary: preview.summary, experience: preview.entries.map((e) => ({ entry_id: e.entry_id, lines: e.lines })),
          skills: preview.skills }
      : undefined);
  if (!resume) return [];
  const out: string[] = [];
  const keywords = live?.partial.keywords?.map((k) => k.term).filter(Boolean);
  if (keywords?.length) out.push(`% keywords: ${keywords.join(", ")}`, "");
  if (resume.summary !== undefined) out.push("\\section*{Summary}", tex(resume.summary), "");
  for (const section of ["projects", "experience"] as const) {
    const entries = resume[section] ?? [];
    if (!entries.length) continue;
    out.push(`\\section*{${section === "projects" ? "Projects" : "Experience"}}`);
    for (const entry of entries) {
      if (!entry.entry_id) continue;
      out.push(`\\entry{${entry.entry_id}}{}`, "\\begin{itemize}");
      for (const line of entry.lines ?? []) {
        if (line.text === undefined) continue;
        const ids = line.evidence_ids?.length ? `   % ${line.evidence_ids.join(", ")}` : "";
        out.push(`  \\item ${tex(line.text)}${ids}`);
      }
      out.push("\\end{itemize}");
    }
    out.push("");
  }
  if (resume.skills?.length) out.push("\\section*{Technical Skills}", `% ${resume.skills.join(", ")}`);
  return out;
}

function pageFrom(live: Live | null, preview: Preview | null, headings: Record<string, string>): Preview | null {
  const resume = live?.kind === "writing" ? live.partial.resume : undefined;
  if (!resume) return preview;
  const entries = [...(resume.experience ?? []), ...(resume.projects ?? [])]
    .filter((e) => e.entry_id)
    .map((e) => ({ entry_id: e.entry_id!, heading: headings[e.entry_id!] ?? e.entry_id!,
                   lines: (e.lines ?? []).filter((l) => l.text) }));
  return { status: "building", summary: resume.summary ?? "", entries, skills: resume.skills ?? [], has_pdf: false };
}

const AGENT_ICON: Record<string, string> = {
  analyzer: "read", researcher: "globe", writer: "pen", verifier: "check", reviewer: "star", manager: "dot",
  you: "dot",
};

function stepOf(event: AgentEvent): Step {
  const m = event.message;
  if (m.startsWith("Searching: ")) return { id: event.id, icon: "globe", text: `Searched the web · ${m.slice(11)}`, failed: false };
  if (m.startsWith("Reading ")) return { id: event.id, icon: "page", text: `Read ${m.slice(8)}`, failed: false };
  return { id: event.id, icon: event.type === "failed" ? "cross" : AGENT_ICON[event.agent] ?? "dot", text: m,
           failed: event.type === "failed" };
}

/** A job's events as a chat: agent steps grouped into rounds, the questions it asked, your answers between them. */
function chatItems(events: AgentEvent[]): Item[] {
  const items: Item[] = [];
  const last = () => items[items.length - 1];
  for (const event of events) {
    if (event.type === "handoff" || event.type === "resumed" || (event.detail as { live?: boolean })?.live) continue;
    if (event.type === "waiting") {
      items.push({ kind: "asked", id: event.id, questions: ((event.detail as { questions?: string[] }).questions ?? []) });
      continue;
    }
    if (event.agent === "you") {
      const answered = (event.detail as { answered?: { about: string; reply: string }[] }).answered;
      if (answered) {
        const prev = last();
        if (prev?.kind === "answers") prev.replies.push(...answered);
        else items.push({ kind: "answers", id: event.id, replies: [...answered] });
      } else {
        items.push({ kind: "note", id: event.id, text: event.message });
      }
      continue;
    }
    if (event.message.startsWith("Search returned")) {
      const prev = last();
      const step = prev?.kind === "steps" ? prev.steps[prev.steps.length - 1] : undefined;
      if (step) step.text += ` · ${event.message.replace("Search returned ", "")}`;
      continue;
    }
    if (event.agent === "manager" && event.type === "started") {
      items.push({ kind: "steps", id: event.id, steps: [] });
      continue;
    }
    const prev = last();
    if (prev?.kind === "steps") prev.steps.push(stepOf(event));
    else items.push({ kind: "steps", id: event.id, steps: [stepOf(event)] });
  }
  return items;
}

function groupTitle(steps: Step[]): string {
  const draft = [...steps].reverse().map((s) => s.text.match(/draft (\d+)/i)).find(Boolean);
  const label = draft ? `Draft ${draft[1]}` : steps.some((s) => s.icon === "globe" || s.icon === "page") ? "Research"
    : steps[0]?.text ?? "Steps";
  return `${label} · ${steps.length} step${steps.length === 1 ? "" : "s"}`;
}

/** What the spinner says, from the latest real event. */
function liveLabel(event: AgentEvent, company: string): string | null {
  const detail = event.detail as { to?: string; round?: number; live?: boolean };
  if (event.type === "handoff") {
    const round = detail.round ?? 1;
    return ({ researcher: `Researching ${company}`, writer: `Writing draft ${round}`, verifier: `Checking draft ${round}`,
              reviewer: `Reviewing draft ${round}`, you: "Sending you the questions" } as Record<string, string>)[
      detail.to ?? ""] ?? null;
  }
  if (event.type === "resumed") return "Reading your answers";
  if (event.agent === "writer" && detail.live) return `Writing draft ${detail.round ?? 1} · ${event.message}`;
  if (event.agent === "researcher") return event.message.startsWith("Searching") ? "Searching the web"
    : event.message.startsWith("Reading") ? `Reading ${event.message.slice(8)}` : `Researching ${company}`;
  if (event.type === "started") return "Getting started";
  return null;
}

function Icon({ name }: { name: string }) {
  const paths: Record<string, string> = {
    globe: "M8 1.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13Zm-6.5 6.5h13M8 1.5c1.8 1.8 2.6 4 2.6 6.5S9.8 12.7 8 14.5M8 1.5C6.2 3.3 5.4 5.5 5.4 8s.8 4.7 2.6 6.5",
    page: "M4 1.5h5.5L12.5 4.5v10H4zM9.5 1.5v3h3M6 8h4.5M6 10.5h4.5",
    read: "M2 3.5c2-.8 4-.8 6 .5 2-1.3 4-1.3 6-.5v9c-2-.8-4-.8-6 .5-2-1.3-4-1.3-6-.5zM8 4v9",
    pen: "M10.5 2.5l3 3L6 13H3v-3zM9 4l3 3",
    check: "M3 8.5l3 3 7-7",
    star: "M8 2l1.8 3.8 4.2.5-3.1 2.9.8 4.1L8 11.3l-3.7 2 .8-4.1L2 6.3l4.2-.5z",
    cross: "M4 4l8 8M12 4l-8 8",
    dot: "M8 6.5a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3z",
  };
  return (
    <svg className="ws-icon" width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor"
         strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={paths[name] ?? paths.dot} />
    </svg>
  );
}

function Spinner() {
  return (
    <span className="ws-spinner" aria-hidden="true">
      {Array.from({ length: 8 }, (_, n) => <i key={n} style={{ ["--n" as string]: n }} />)}
    </span>
  );
}

function NewJob({ onCreated }: { onCreated: (key: string) => void }) {
  const [description, setDescription] = useState("");
  const [url, setUrl] = useState("");
  const [phase, setPhase] = useState<"form" | "reading">("form");
  const [tip, setTip] = useState<string | null>(null);
  const short = description.trim().length < MIN_DESCRIPTION;

  async function send() {
    if (short) { setTip("Paste the full posting: the description, requirements and responsibilities."); return; }
    setPhase("reading");
    setTip(null);
    const response = await fetch(API_URL + "/jobs/paste", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ description, url }),
    }).catch(() => null);
    const result = response?.ok ? await response.json() : { ok: false, message: "The Remui server didn't answer." };
    if (result.key) { onCreated(result.key); return; }
    setPhase("form");
    setTip(result.message);
  }

  return (
    <div className="ws-new">
      <h2 className="ws-new-title">New job</h2>
      <p className="ws-new-lede">Paste a posting and Remui tailors your resume to it. Questions show up here as it works.</p>
      <label className="ws-label" htmlFor="ws-description">Job description</label>
      <textarea id="ws-description" className="ws-textarea" rows={12} value={description} disabled={phase === "reading"}
                placeholder="Paste the full posting here..." onChange={(e) => setDescription(e.target.value)} />
      <span className={`ws-count${short && description ? " short" : ""}`}>
        {description.trim().length.toLocaleString()} characters{short ? ` (at least ${MIN_DESCRIPTION})` : ""}
      </span>
      <label className="ws-label" htmlFor="ws-url">Posting link <span>(optional)</span></label>
      <input id="ws-url" className="ws-input" value={url} disabled={phase === "reading"} placeholder="https://..."
             onChange={(e) => setUrl(e.target.value)} />
      {tip ? <p className="ws-tip">{tip}</p> : null}
      {phase === "reading" ? (
        <div className="ws-thinking"><Spinner /><span className="ws-shimmer">Reading the posting</span></div>
      ) : (
        <button type="button" className="ws-primary" onClick={send}>Tailor it</button>
      )}
    </div>
  );
}

export function ResumePage() {
  const [sessions, setSessions] = useState<Session[]>([]);
  const [key, setKey] = useState<string | null>(() => new URLSearchParams(window.location.search).get("job"));
  const [job, setJob] = useState<JobDetail | null>(null);
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [label, setLabel] = useState<string | null>(null);
  const [live, setLive] = useState<Live | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [pdfStamp, setPdfStamp] = useState(0);
  const [open, setOpen] = useState<Set<number>>(new Set());
  const [focus, setFocus] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [continuing, setContinuing] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const [waitingJobs, reloadWaiting] = useWaiting();
  const headings = useRef<Record<string, string>>({});
  const chat = useRef<HTMLDivElement>(null);
  const code = useRef<HTMLDivElement>(null);
  const keyRef = useRef(key);
  keyRef.current = key;
  const jobRef = useRef(job);
  jobRef.current = job;

  async function fetchSessions() {
    const response = await fetch(API_URL + "/resumes").catch(() => null);
    if (!response?.ok) return;
    const rows: Session[] = await response.json();
    setSessions(rows);
    if (!keyRef.current) setKey(rows[0]?.key ?? NEW);
  }

  async function fetchPreview(which: string) {
    const response = await fetch(`${API_URL}/resume/${which}`).catch(() => null);
    if (!response?.ok) return;
    const next: Preview = await response.json();
    for (const entry of next.entries) headings.current[entry.entry_id] = entry.heading;
    setPreview(next);
  }

  async function fetchLive(which: string) {
    const response = await fetch(`${API_URL}/resume/${which}/live`).catch(() => null);
    if (response?.ok) setLive(await response.json());
  }

  useEffect(() => {
    document.body.classList.add("hide-ghosts"); // this page shows the agents as steps, not cursors
    fetchSessions();
    const onEvent = (raw: Event) => {
      const event = (raw as CustomEvent<AgentEvent>).detail;
      if (["started", "waiting", "resumed", "failed"].includes(event.type) || event.type === "completed") fetchSessions();
      if (event.key !== keyRef.current) return;
      const next = liveLabel(event, jobRef.current?.company ?? "the company");
      if (next) setLabel(next);
      if (!(event.detail as { live?: boolean })?.live) setEvents((previous) => [...previous, event]);
      if (event.agent === "verifier" || event.type === "completed") {
        setPdfStamp(Date.now()); // the check step just compiled a fresh PDF
        fetchPreview(event.key!);
      }
    };
    window.addEventListener("agent-event", onEvent);
    return () => {
      document.body.classList.remove("hide-ghosts");
      window.removeEventListener("agent-event", onEvent);
    };
  }, []);

  useEffect(() => {
    if (!key) return;
    window.history.replaceState(null, "", `/resume?job=${key}`);
    setJob(null); setEvents([]); setLive(null); setPreview(null); setNotice(null); setLabel(null);
    setOpen(new Set()); setContinuing(false);
    if (key === NEW) return;
    fetch(`${API_URL}/jobs/${key}`).then((r) => (r.ok ? r.json() : null)).then(setJob).catch(() => undefined);
    fetch(`${API_URL}/jobs/${key}/log`).then((r) => (r.ok ? r.json() : [])).then((rows: AgentEvent[]) => {
      setEvents(rows);
      const company = rows.find((e) => e.message.includes(" at "))?.message.split(" at ").pop() ?? "the company";
      const latest = [...rows].reverse().map((e) => liveLabel(e, company)).find(Boolean);
      if (latest) setLabel(latest);
    }).catch(() => undefined);
    fetchPreview(key);
    fetchLive(key);
  }, [key]);

  const session = sessions.find((s) => s.key === key);
  const running = session?.active === "running";
  const asking = waitingJobs.find((j) => j.key === key);

  useEffect(() => {
    if (!key || key === NEW || !running) return;
    const timer = window.setInterval(() => fetchLive(key), POLL_MS); // only while the loop is at work
    return () => window.clearInterval(timer);
  }, [key, running]);

  useEffect(() => {
    chat.current?.scrollTo({ top: chat.current.scrollHeight, behavior: "smooth" });
  }, [events.length, asking?.questions.length, running]);

  useEffect(() => {
    code.current?.scrollTo({ top: code.current.scrollHeight });
  }, [live?.text.length, focus]);

  useEffect(() => {
    if (!focus) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setFocus(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [focus]);

  async function act(path: "approve" | "tailor") {
    if (!key) return;
    const response = await fetch(`${API_URL}/jobs/${key}/${path}`, { method: "POST" }).catch(() => null);
    const result = response?.ok ? await response.json() : { message: "The Remui server didn't answer." };
    setNotice(result.message);
    if (path === "tailor" && result.ok) { setLive(null); setLabel("Getting started"); fetchSessions(); }
  }

  async function decide(path: "skip" | "applied") {
    if (!key || key === NEW) return;
    const response = await fetch(`${API_URL}/jobs/${key}/${path}`, { method: "POST" }).catch(() => null);
    const result = response?.ok ? await response.json() : { ok: false, message: "The Remui server didn't answer." };
    setNotice(result.message);
    if (!result.ok) return;
    setJob((current) => (current ? { ...current, status: path === "skip" ? "skipped" : "applied" } : current));
    reloadWaiting();
    if (path === "skip") {
      const next = sessions.find((s) => s.key !== key);
      setKey(next?.key ?? NEW);
    }
    fetchSessions();
  }

  async function upload(file: File | undefined) {
    if (!file || !key || key === NEW) return;
    if (file.type !== "application/pdf" && !file.name.toLowerCase().endsWith(".pdf")) {
      setNotice("Drop a PDF to replace the resume.");
      return;
    }
    setUploading(true);
    const form = new FormData();
    form.append("file", file);
    const response = await fetch(`${API_URL}/jobs/${key}/resume`, { method: "POST", body: form }).catch(() => null);
    const result = response?.ok ? await response.json() : { ok: false, message: "The Remui server didn't answer." };
    setUploading(false);
    if (!result.ok) { setNotice(result.message); return; }
    setNotice(null);
    setPdfStamp(Date.now());
    fetchPreview(key);
  }

  async function carryOn() {
    if (!asking) return;
    setContinuing(true);
    const response = await fetch(`${API_URL}/jobs/${asking.key}/continue`, { method: "POST" }).catch(() => null);
    const result = response?.ok ? await response.json() : { message: "The Remui server didn't answer." };
    setNotice(result.message);
    reloadWaiting();
    fetchSessions();
  }

  const items = chatItems(events);
  const lastSteps = [...items].reverse().find((i) => i.kind === "steps");
  const writing = running && (live !== null) && (label?.startsWith("Writing") ?? false);
  const lines = sourceLines(writing ? live : null, preview);
  const page = pageFrom(writing ? live : null, preview, headings.current);
  const answered = asking ? asking.questions.filter((q) => q.reply !== null).length : 0;
  const lastAsked = [...items].reverse().find((i) => i.kind === "asked");

  return (
    <div className="ws">
      <aside className="ws-sessions" aria-label="Resumes">
        <button type="button" className={`ws-new-button${key === NEW ? " active" : ""}`} onClick={() => setKey(NEW)}>
          <span aria-hidden="true">+</span> New job
        </button>
        <h2 className="ws-sessions-title">Resumes</h2>
        {sessions.length === 0 ? <p className="ws-empty">Tailor a job and it appears here.</p> : null}
        {sessions.map((s) => {
          const state = s.active === "running" ? "writing" : s.active === "waiting" ? "your turn"
            : s.status === "applied" ? "applied" : "ready";
          return (
            <button key={s.key} type="button" className={`ws-session${s.key === key ? " active" : ""}`}
                    onClick={() => setKey(s.key)}>
              <span className={`ws-dot ${state.replace(" ", "-")}`} aria-hidden="true" />
              <span className="ws-session-company">{s.company}</span>
              <span className="ws-session-title">{s.title}</span>
              <span className="ws-session-state">{state}</span>
            </button>
          );
        })}
      </aside>

      <section className="ws-chat-pane" aria-label="Session">
        {key === NEW ? (
          <NewJob onCreated={(created) => { fetchSessions(); setKey(created); }} />
        ) : (
          <>
            <header className="ws-job">
              <div>
                <h1 className="ws-job-title">{job?.title ?? session?.title ?? ""}</h1>
                <p className="ws-job-meta">
                  {[job?.company ?? session?.company, job?.term, job?.match != null ? `match ${job.match}%` : null]
                    .filter(Boolean).join(" · ")}
                </p>
              </div>
              <div className="ws-job-actions">
                {job?.url ? <a className="ws-job-link" href={job.url} target="_blank" rel="noreferrer">Open posting ↗</a> : null}
                {job && !running && !["applied", "skipped"].includes(job.status) ? (
                  <>
                    <button type="button" className="ws-ghost-button" onClick={() => decide("skip")}>Skip</button>
                    <button type="button" className="ws-solid-button" onClick={() => decide("applied")}>I applied</button>
                  </>
                ) : null}
                {job?.status === "applied" ? <span className="ws-job-done">✓ Applied</span> : null}
              </div>
            </header>

            <div className="ws-chat" ref={chat}>
              {items.map((item) => {
                if (item.kind === "steps") {
                  const isLive = running && item === lastSteps && !asking;
                  const expanded = isLive || open.has(item.id);
                  if (!item.steps.length && !isLive) return null;
                  return (
                    <div key={item.id} className="ws-group">
                      {isLive ? (
                        <div className="ws-thinking"><Spinner /><span className="ws-shimmer">{label ?? "Working through it"}</span></div>
                      ) : (
                        <button type="button" className="ws-group-head" aria-expanded={expanded}
                                onClick={() => setOpen((prev) => {
                                  const next = new Set(prev);
                                  if (next.has(item.id)) next.delete(item.id); else next.add(item.id);
                                  return next;
                                })}>
                          {groupTitle(item.steps)} <span className="ws-caret">{expanded ? "▾" : "▸"}</span>
                        </button>
                      )}
                      {expanded ? (
                        <ul className="ws-steps">
                          {item.steps.map((step) => (
                            <li key={step.id} className={`ws-step${step.failed ? " failed" : ""}`}>
                              <Icon name={step.icon} /><span>{step.text}</span>
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </div>
                  );
                }
                if (item.kind === "asked") {
                  if (asking && item === lastAsked) return null; // answered below, live
                  return (
                    <div key={item.id} className="ws-msg remui">
                      <span className="ws-who">Remui</span>
                      <p>{item.questions.length} question{item.questions.length === 1 ? "" : "s"} before the next draft:</p>
                      <ol>{item.questions.map((q) => <li key={q}>{q}</li>)}</ol>
                    </div>
                  );
                }
                if (item.kind === "answers") {
                  return (
                    <div key={item.id} className="ws-msg you">
                      {item.replies.map((r, n) => (
                        <p key={n}><span className="ws-about">{r.about}</span>{r.reply}</p>
                      ))}
                    </div>
                  );
                }
                return <p key={item.id} className="ws-note">{item.text}</p>;
              })}

              {running && (!lastSteps || items[items.length - 1] !== lastSteps) ? (
                <div className="ws-group">
                  <div className="ws-thinking"><Spinner /><span className="ws-shimmer">{label ?? "Working through it"}</span></div>
                </div>
              ) : null}

              {writing && lines.length ? (
                <button type="button" className="ws-writing" onClick={() => setFocus(true)} aria-label="Open the live source">
                  <span className="ws-writing-head">
                    <span className="ws-writing-dot" />resume.tex · round {live?.round}
                    <span className="ws-expand" aria-hidden="true">⤢</span>
                  </span>
                  <code className="ws-writing-lines">
                    {lines.slice(-4).map((text, n) => <span key={n}>{text}</span>)}
                  </code>
                </button>
              ) : null}

              {asking ? (
                <div className="ws-msg remui asking">
                  <span className="ws-who">Remui</span>
                  <p>Draft {lastSteps ? groupTitle((lastSteps as { steps: Step[] }).steps).match(/\d+/)?.[0] ?? 1 : 1} is
                    done. Answer what you can; skip the rest.</p>
                  <div className="ws-questions">
                    {asking.questions.map((question) => (
                      <QuestionCard key={`${asking.key}-${question.idx}`} jobKey={asking.key} question={question}
                                    total={asking.questions.length} focused={false} onFocus={() => undefined}
                                    onSaved={reloadWaiting} />
                    ))}
                  </div>
                  <button type="button" className="ws-primary" onClick={carryOn} disabled={continuing}>
                    {continuing ? "Starting the rewrite" : `Continue with ${answered} answer${answered === 1 ? "" : "s"}`}
                  </button>
                </div>
              ) : null}
              {notice ? <p className="ws-note">{notice}</p> : null}
            </div>
          </>
        )}
      </section>

      <section className={`ws-artifact${dragging ? " dragging" : ""}`} aria-label="Resume"
               onDragOver={(e) => { if (key && key !== NEW) { e.preventDefault(); setDragging(true); } }}
               onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragging(false); }}
               onDrop={(e) => { e.preventDefault(); setDragging(false); upload(e.dataTransfer.files[0]); }}>
        <div className="ws-artifact-bar">
          <span className="ws-artifact-name">{job ? `${job.company} · resume.pdf` : "resume.pdf"}</span>
          <span className="ws-artifact-actions">
            {preview?.status === "tailored" && !running && !asking ? (
              <>
                <button type="button" className="ws-ghost-button" onClick={() => act("tailor")}>Rewrite</button>
                <button type="button" className="ws-solid-button" onClick={() => act("approve")}>Approve</button>
              </>
            ) : null}
            {key && key !== NEW && !running ? (
              <>
                <input ref={picker} type="file" accept="application/pdf,.pdf" hidden
                       onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ""; }} />
                <button type="button" className="ws-ghost-button" disabled={uploading}
                        onClick={() => picker.current?.click()}>{uploading ? "Uploading" : "Replace PDF"}</button>
              </>
            ) : null}
            {preview?.has_pdf && key && key !== NEW ? (
              <a className="ws-ghost-button" href={`${API_URL}/resume/${key}/pdf`} target="_blank" rel="noreferrer">Download</a>
            ) : null}
          </span>
        </div>
        {dragging ? <div className="ws-drop">Drop your PDF to make it the current resume</div> : null}
        {preview?.has_pdf && key && key !== NEW ? (
          <iframe className="ws-pdf" title="Compiled resume" src={`${API_URL}/resume/${key}/draft.pdf?t=${pdfStamp}`} />
        ) : (
          <div className="ws-artifact-empty">
            <Icon name="page" />
            <p>{running ? "The PDF appears here when the draft compiles." : "No resume yet for this job."}</p>
            {!running && key !== NEW ? <p className="ws-drop-hint">Or drop your own PDF here.</p> : null}
          </div>
        )}
      </section>

      {focus ? (
        <div className="ws-focus" role="dialog" aria-label="Live source" onClick={() => setFocus(false)}>
          <div className="ws-focus-card" onClick={(e) => e.stopPropagation()}>
            <div className="ws-focus-bar">
              <span>{job?.company} · resume.tex{writing ? ` · writing round ${live?.round}` : ""}</span>
              <button type="button" className="ws-ghost-button" onClick={() => setFocus(false)}>Close (Esc)</button>
            </div>
            <div className="ws-focus-body">
              <div className="ws-code" ref={code}>
                {lines.map((text, n) => (
                  <div key={n} className={`ws-code-line${writing && n === lines.length - 1 ? " typing" : ""}`}>
                    <span className="ws-gutter">{n + 1}</span><span>{text}</span>
                  </div>
                ))}
              </div>
              <div className="ws-sheet">
                {page?.summary ? <p className="sheet-summary">{page.summary}</p> : null}
                {page?.entries.map((entry) => (
                  <div key={entry.entry_id} className="sheet-entry">
                    <h3>{entry.heading}</h3>
                    <ul>{entry.lines.map((line) => <li key={line.text} className="sheet-line">{line.text}</li>)}</ul>
                  </div>
                ))}
                {page?.skills.length ? <p className="sheet-skills">Skills: {page.skills.join(", ")}</p> : null}
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
