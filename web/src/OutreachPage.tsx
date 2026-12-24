import { useEffect, useState } from "react";
import { API_URL } from "./config";

const POLL_MS = 5000;

export type Draft = {
  id: number;
  channel: "linkedin_note" | "email_draft";
  subject: string;
  body: string;
  status: "draft" | "sent" | "replied" | "skipped";
};

export type Lead = {
  id: number;
  company: string;
  name: string;
  role: string;
  lead_type: string;
  source_url: string;
  why: string;
  linkedin_url: string | null;
  public_email: string | null;
  email_source_url: string | null;
  email_verified_on: string | null;
  drafts: Draft[];
};

type OutreachJob = {
  key: string;
  company: string;
  title: string;
  url: string;
  job: boolean;
  searching: boolean;
  leads: Lead[];
};

const STATUSES = [
  { value: "draft", label: "Draft" },
  { value: "sent", label: "Sent" },
  { value: "replied", label: "Responded" },
  { value: "skipped", label: "Skipped" },
];

type Filter = "all" | Draft["status"];

const FILTERS: { name: Filter; label: string; empty: string }[] = [
  { name: "all", label: "All", empty: "" },
  { name: "draft", label: "To send", empty: "Nobody waiting. Every draft is sent or skipped." },
  { name: "sent", label: "Sent", empty: "Nobody marked Sent yet. Send a note yourself, then mark it Sent." },
  { name: "replied", label: "Responded", empty: "No responses yet. Mark a person Responded when they write back." },
  { name: "skipped", label: "Skipped", empty: "Nobody skipped." },
];

// get a person's furthest status
function leadStatus(lead: Lead): Draft["status"] {
  const statuses = lead.drafts.map((d) => d.status);
  for (const status of ["replied", "sent", "draft"] as const) {
    if (statuses.includes(status)) return status;
  }
  return statuses.length ? "skipped" : "draft";
}

const LEAD_TYPES: Record<string, string> = {
  founder_or_cto: "Founder or CTO",
  engineering_manager: "Engineering manager",
  hiring_manager: "Hiring manager",
  engineer: "Engineer on the team",
  alumni: "Alumni",
};

export function host(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

// build a LinkedIn people search link
export function linkedinSearch(lead: Lead): string {
  return "https://www.linkedin.com/search/results/people/?keywords=" + encodeURIComponent(`${lead.name} ${lead.company}`);
}

function DraftBox({ draft, email, onStatus }: {
  draft: Draft;
  email: string | null;
  onStatus: (status: Draft["status"]) => void;
}) {
  const [copied, setCopied] = useState(false);
  const isNote = draft.channel === "linkedin_note";
  const text = isNote ? draft.body : `Subject: ${draft.subject}\n\n${draft.body}`;

  async function copy() {
    await navigator.clipboard.writeText(text).catch(() => null);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1400);
  }

  return (
    <div className={`out-draft st-out-${draft.status}`}>
      <div className="out-draft-head">
        <span className="out-draft-label">
          {isNote ? `LinkedIn note · ${draft.body.length} characters` : `Email to ${email}`}
        </span>
        <button type="button" className="out-copy" onClick={copy}>{copied ? "Copied" : "Copy"}</button>
        <label className={`stage-select out-status st-out-${draft.status}`}>
          <span className="visually-hidden">Status</span>
          <select value={draft.status} onChange={(e) => onStatus(e.target.value as Draft["status"])}>
            {STATUSES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
          <span className="stage-caret" aria-hidden="true">▼</span>
        </label>
      </div>
      {!isNote && <p className="out-subject">{draft.subject}</p>}
      <p className="out-body">{draft.body}</p>
    </div>
  );
}

export function LeadCard({ lead, onStatus }: { lead: Lead; onStatus: (draftId: number, status: Draft["status"]) => void }) {
  return (
    <div className="out-lead">
      <div className="out-lead-head">
        <div>
          <p className="out-name">{lead.name}</p>
          <p className="out-role">
            {lead.lead_type === "founder_or_cto" && /founder|ceo|cto/i.test(lead.role)
              ? lead.role : `${lead.role} · ${LEAD_TYPES[lead.lead_type] ?? lead.lead_type}`}
          </p>
        </div>
        <div className="out-links">
          {lead.linkedin_url ? (
            <a className="apps-link" href={lead.linkedin_url} target="_blank" rel="noreferrer">LinkedIn profile</a>
          ) : (
            <a className="out-find" href={linkedinSearch(lead)} target="_blank" rel="noreferrer">Find on LinkedIn</a>
          )}
          <a className="apps-link" href={lead.source_url} target="_blank" rel="noreferrer">
            Seen on {host(lead.source_url)}
          </a>
        </div>
      </div>
      <p className="out-why">{lead.why}</p>
      {lead.public_email && lead.email_source_url && (
        <p className="out-email">
          Public email published on{" "}
          <a className="apps-link" href={lead.email_source_url} target="_blank" rel="noreferrer">
            {host(lead.email_source_url)}
          </a>
          {lead.email_verified_on ? `, checked ${lead.email_verified_on}` : ""}
        </p>
      )}
      {lead.drafts.length === 0 ? (
        <p className="out-empty">No draft passed the checks for this person. Write your own note.</p>
      ) : (
        lead.drafts.map((draft) => (
          <DraftBox key={draft.id} draft={draft} email={lead.public_email}
                    onStatus={(status) => onStatus(draft.id, status)} />
        ))
      )}
    </div>
  );
}

export function OutreachPage({ onOpenJob }: { onOpenJob: (key: string) => void }) {
  const [data, setData] = useState<OutreachJob[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [tip, setTip] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [notes, setNotes] = useState<{ left: number; budget: number } | null>(null);

  function loadNotes() {
    fetch(API_URL + "/outreach/notes")
      .then((response) => (response.ok ? response.json() : Promise.reject()))
      .then(setNotes)
      .catch(() => setNotes(null));
  }

  function load() {
    return fetch(API_URL + "/outreach")
      .then((response) => (response.ok ? response.json() : Promise.reject()))
      .then((jobs: OutreachJob[]) => { setData(jobs); setFailed(false); return jobs; })
      .catch(() => { setFailed(true); return null; });
  }

  useEffect(() => { load(); loadNotes(); }, []);

  const searching = data?.some((job) => job.searching) ?? false;
  useEffect(() => {
    if (!searching) return;
    const timer = window.setInterval(load, POLL_MS);
    return () => window.clearInterval(timer);
  }, [searching]);

  async function setStatus(draftId: number, status: Draft["status"]) {
    if (!data) return;
    const before = data;
    setData(data.map((job) => ({
      ...job,
      leads: job.leads.map((lead) => ({
        ...lead,
        drafts: lead.drafts.map((d) => (d.id === draftId ? { ...d, status } : d)),
      })),
    })));
    const response = await fetch(`${API_URL}/outreach/drafts/${draftId}/status`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status }),
    }).catch(() => null);
    if (response?.ok) { setTip(null); loadNotes(); return; }
    setData(before);
    setTip("That change didn't save. Check that the Remui server is running, then try again.");
  }

  if (failed && !data) {
    return <p className="watch-sub">The app backend is not running. Start the API, then reload.</p>;
  }
  if (!data) {
    return null;
  }

  const people = data.reduce((sum, job) => sum + job.leads.length, 0);
  const counts = Object.fromEntries(FILTERS.map((f) => [f.name, 0])) as Record<Filter, number>;
  for (const job of data) {
    for (const lead of job.leads) {
      counts.all += 1;
      counts[leadStatus(lead)] += 1;
    }
  }
  const shown = data
    .map((job) => ({ ...job, leads: job.leads.filter((lead) => filter === "all" || leadStatus(lead) === filter) }))
    .filter((job) => job.leads.length > 0 || (filter === "all" && job.searching));
  const current = FILTERS.find((f) => f.name === filter)!;

  return (
    <div className="apps-page">
      <header className="watch-head">
        <h1>Outreach</h1>
        <p className="watch-sub">
          {people === 0 && !searching
            ? "Nobody yet. Open a job and tap Find leads to see who you could message there."
            : `${people} ${people === 1 ? "person" : "people"} found. Nothing is sent from here: copy a draft, ` +
              "send it yourself, then mark it."}
          {notes && ` ${notes.left} of ${notes.budget} LinkedIn notes left this month; past that, send the invite ` +
            "without a note."}
        </p>
      </header>
      {people > 0 && (
        <div className="list-tabs" role="tablist" aria-label="Outreach status">
          {FILTERS.map((f) => (
            <button key={f.name} type="button" role="tab" aria-selected={filter === f.name}
                    className={`list-tab${filter === f.name ? " active" : ""}`} onClick={() => setFilter(f.name)}>
              {f.label}
              <span className="list-count">{counts[f.name]}</span>
            </button>
          ))}
        </div>
      )}
      {tip ? <p className="ws-tip">{tip}</p> : null}
      {people > 0 && shown.length === 0 && <p className="out-filter-empty">{current.empty}</p>}
      {shown.map((job) => (
        <section key={job.key} className="card out-job" data-agent-target={`job-${job.key}`}>
          <header className="out-job-head">
            <h2>{job.company}</h2>
            {job.job ? (
              <button type="button" className="out-job-link" onClick={() => onOpenJob(job.key)}>{job.title}</button>
            ) : <span>{job.title}</span>}
            {job.url && (
              <a className="apps-link" href={job.url} target="_blank" rel="noreferrer">
                {job.job ? "Open posting" : "Open website"}
              </a>
            )}
            {job.searching && <span className="out-searching">Searching…</span>}
          </header>
          {job.leads.map((lead) => <LeadCard key={lead.id} lead={lead} onStatus={setStatus} />)}
        </section>
      ))}
    </div>
  );
}
