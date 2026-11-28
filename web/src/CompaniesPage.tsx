import { useEffect, useMemo, useState } from "react";
import type { AgentEvent } from "./GhostLayer";
import { openResume } from "./Questions";

const API_URL = "http://127.0.0.1:8000";

type Section = "dream" | "target" | "local" | "remote";
type Summary = { key: string; name: string; names: string[]; roles: number; moved: boolean; analyzed: boolean; new_roles: number };
type Sections = { sections: Record<Section, Summary[]>; busy: Summary[] };
type Way = { field: string; roles: number; match: number };
type Ask = { category: string; name: string; jobs: number; have: number };
type Role = { key: string; title: string; url: string; job_type: string; match: number | null; missing: string[] };
type Fact = { fact: string; source_url: string };
type Analysis = {
  summary: string;
  bar: { item: string; why: string; source: string }[];
  fields: { field: string; add: string[]; stand_out: string }[];
  roles: { role: string; stand_out: string }[];
  projects: { skill: string; title: string; steps: string[]; done_when: string }[];
  generic: { your_line: string; what_they_want: string }[];
};
type Detail = {
  key: string; name: string; names: string[]; section: Section; moved: boolean;
  roles: Role[]; best_way_in: Way[]; asks: Ask[];
  analysis: { analysis: Analysis; sources: Fact[] } | null; analyzed_at: string | null; new_roles: number;
};

const SECTIONS: { value: Section; label: string; empty: string }[] = [
  { value: "dream", label: "Dream", empty: "No dream companies yet. Add them in Settings, or move one here." },
  { value: "target", label: "Target", empty: "No target companies yet. Add them in Settings, or move one here." },
  { value: "local", label: "Local", empty: "No companies with roles in your cities yet." },
  { value: "remote", label: "Remote & elsewhere", empty: "Nothing here yet." },
];
const LABEL: Record<Section, string> = { dream: "Dream", target: "Target", local: "Local", remote: "Remote & elsewhere" };
const SHOWN = 8;

async function post(path: string, body: unknown): Promise<string | null> {
  const response = await fetch(API_URL + path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }).catch(() => null);
  if (!response) return "The Remui server didn't answer. Check that it's running.";
  return response.ok ? null : "That didn't save. Reload and try again.";
}

function SectionList({ section, items, selected, searching, onPick }: {
  section: (typeof SECTIONS)[number]; items: Summary[]; selected: string | null; searching: boolean;
  onPick: (key: string) => void;
}) {
  const [open, setOpen] = useState(section.value !== "remote");
  const [all, setAll] = useState(false);
  const isOpen = open || (searching && items.length > 0);  // a search opens every section it matches in
  const shown = all || searching ? items : items.slice(0, SHOWN);
  const id = `co-section-${section.value}`;
  return (
    <section className={`co-section${isOpen ? " open" : ""}`}>
      <button type="button" className="co-section-head" aria-expanded={isOpen} aria-controls={id} onClick={() => setOpen(!open)}>
        <span className="co-chevron" aria-hidden="true">▸</span>
        <span className="co-section-name">{section.label}</span>
        <span className="co-section-count num">{items.length}</span>
      </button>
      {isOpen ? (
        <div id={id} className="co-section-body">
          {items.length === 0 ? <p className="co-empty">{searching ? "No match here." : section.empty}</p> : null}
          <ul className={`co-list${all || searching ? " scroll" : ""}`}>
            {shown.map((c) => (
              <li key={c.key}>
                <button type="button" className={`co-row${selected === c.key ? " active" : ""}`} onClick={() => onPick(c.key)}>
                  <span className="co-name">
                    {c.analyzed ? <span className="co-dot" title="Analysed" /> : null}
                    {c.name}
                  </span>
                  {c.new_roles ? <span className="co-new">{c.new_roles} new</span> : null}
                  <span className="co-roles num">{c.roles}</span>
                </button>
              </li>
            ))}
          </ul>
          {items.length > SHOWN && !searching ? (
            <button type="button" className="q-link co-more" onClick={() => setAll(!all)}>
              {all ? "Show top 8" : `See all ${items.length}`}
            </button>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

function MoveMenu({ detail, onMoved }: { detail: Detail; onMoved: (message: string | null) => void }) {
  async function move(value: string) {
    const section = value === "auto" ? null : value;
    onMoved(await post(`/companies/${encodeURIComponent(detail.key)}/move`, { section }));
  }
  return (
    <label className="demand-filter">
      <span className="visually-hidden">Move {detail.name} to a section</span>
      <select value={detail.moved ? detail.section : "auto"} onChange={(e) => move(e.target.value)}>
        <option value="auto">{detail.moved ? "Back to automatic" : `Move from ${LABEL[detail.section]}`}</option>
        {SECTIONS.filter((s) => s.value !== detail.section || detail.moved).map((s) => (
          <option key={s.value} value={s.value}>Move to {s.label}</option>
        ))}
      </select>
      <span className="demand-caret" aria-hidden="true">▼</span>
    </label>
  );
}

function MergeMenu({ detail, others, onMerged }: {
  detail: Detail; others: Summary[]; onMerged: (message: string | null) => void;
}) {
  async function merge(into: string) {
    if (!into) return;
    onMerged(await post(`/companies/${encodeURIComponent(into)}/merge`, { into: detail.key }));
  }
  return (
    <label className="demand-filter">
      <span className="visually-hidden">Merge another company into {detail.name}</span>
      <select value="" onChange={(e) => merge(e.target.value)}>
        <option value="">Merge another name in...</option>
        {others.map((c) => <option key={c.key} value={c.key}>{c.name} ({c.roles})</option>)}
      </select>
      <span className="demand-caret" aria-hidden="true">▼</span>
    </label>
  );
}

function day(value: string): string {
  return new Date(value.replace(" ", "T") + "Z").toLocaleDateString([], { month: "short", day: "numeric" });
}

function SourceChip({ source, sources }: { source: string; sources: Fact[] }) {
  if (source.startsWith("http")) {
    let host = source;
    try { host = new URL(source).hostname.replace(/^www\./, ""); } catch { /* keep the raw text */ }
    const fact = sources.find((f) => f.source_url.replace(/\/+$/, "") === source.replace(/\/+$/, ""));
    return <a className="src-chip" href={source} target="_blank" rel="noreferrer" title={fact?.fact}>{host} ↗</a>;
  }
  return <span className="src-chip quote" title={source}>From a posting: "{source.length > 60 ? source.slice(0, 60) + "..." : source}"</span>;
}

function DeepAnalysis({ detail, onDone }: { detail: Detail; onDone: (fresh: Detail | null, error: string | null) => void }) {
  const [running, setRunning] = useState(false);
  const [steps, setSteps] = useState<string[]>([]);

  useEffect(() => {
    if (!running) return;
    const onEvent = (raw: Event) => {
      const event = (raw as CustomEvent<AgentEvent>).detail;
      if (event.target === `company-${detail.key}`) setSteps((previous) => [...previous, event.message].slice(-8));
    };
    window.addEventListener("agent-event", onEvent);
    return () => window.removeEventListener("agent-event", onEvent);
  }, [running, detail.key]);

  async function run() {
    setRunning(true);
    setSteps(["Starting"]);
    const response = await fetch(`${API_URL}/companies/${encodeURIComponent(detail.key)}/analysis`, { method: "POST" })
      .catch(() => null);
    setRunning(false);
    if (response?.ok) onDone(await response.json(), null);
    else onDone(null, response?.status === 409 ? "This company is already being analysed." :
      "The analysis didn't finish. Check that the Remui server is running, then try again.");
  }

  const titles = Object.fromEntries(detail.roles.map((r) => [r.key, r.title]));
  const found = detail.analysis?.analysis;
  return (
    <article className={`co-analysis${found ? " done" : ""}`}>
      <header className="co-analysis-head">
        <div>
          <h3 className="serif">Deep analysis</h3>
          <p className="muted">
            {found && detail.analyzed_at
              ? `From ${detail.name}'s tech hiring, these ${detail.roles.length} roles and your master file. Analysed ${day(detail.analyzed_at)}.`
              : `Research on ${detail.name}'s tech hiring plus these ${detail.roles.length} roles and your master file. Paid: the research is kept for 30 days, the analysis is one model call.`}
          </p>
        </div>
        <div className="co-analysis-actions">
          {detail.new_roles ? <span className="co-new big">{detail.new_roles} new role{detail.new_roles === 1 ? "" : "s"} since</span> : null}
          <button type="button" className="co-analyse" onClick={run} disabled={running}>
            {running ? "Working" : found ? "Update analysis" : "Get analysis"}
          </button>
        </div>
      </header>

      {running ? (
        <ol className="co-steps" aria-live="polite">
          {steps.map((step, i) => <li key={i} className={i === steps.length - 1 ? "now" : ""}>{step}</li>)}
        </ol>
      ) : null}

      {found ? (
        <div className="co-result">
          <p className="co-summary">{found.summary}</p>

          {found.bar.length ? (
            <section>
              <h4 className="ins-label">The bar for tech roles here</h4>
              <ul className="bar-list">
                {found.bar.map((b) => (
                  <li key={b.item}>
                    <span className="bar-check" aria-hidden="true" />
                    <div><strong>{b.item}</strong><p className="muted">{b.why}</p><SourceChip source={b.source} sources={detail.analysis?.sources ?? []} /></div>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {found.fields.length ? (
            <section>
              <h4 className="ins-label">By field, best way in first</h4>
              <div className="field-plans">
                {found.fields.map((f) => (
                  <div key={f.field} className="field-plan">
                    <strong>{f.field}</strong>
                    {f.add.length ? <p><span className="muted">Add:</span> {f.add.join(", ")}</p> : null}
                    <p className="muted">{f.stand_out}</p>
                  </div>
                ))}
              </div>
            </section>
          ) : null}

          {found.projects.length ? (
            <section>
              <h4 className="ins-label">Project ideas for what you're missing</h4>
              <div className="project-grid">
                {found.projects.map((p) => (
                  <div key={p.title} className="project-card">
                    <span className="cat-pill">{p.skill}</span>
                    <strong>{p.title}</strong>
                    <ol>{p.steps.map((step) => <li key={step}>{step}</li>)}</ol>
                    <p className="done-when"><span className="muted">Done when you can write:</span> "{p.done_when}"</p>
                  </div>
                ))}
              </div>
            </section>
          ) : null}

          {found.roles.length ? (
            <section>
              <h4 className="ins-label">How to stand out, per role</h4>
              <ul className="role-plans">
                {found.roles.map((r) => <li key={r.role}><strong>{titles[r.role] ?? r.role}</strong><span className="muted">{r.stand_out}</span></li>)}
              </ul>
            </section>
          ) : null}

          {found.generic.length ? (
            <section>
              <h4 className="ins-label">Why a generic resume gets passed over here</h4>
              <ul className="generic-list">
                {found.generic.map((g) => (
                  <li key={g.your_line}><blockquote>{g.your_line}</blockquote><p>{g.what_they_want}</p></li>
                ))}
              </ul>
            </section>
          ) : null}

          {detail.analysis?.sources.length ? (
            <section>
              <h4 className="ins-label">Sources</h4>
              <ul className="source-list">
                {detail.analysis.sources.map((f) => (
                  <li key={f.source_url + f.fact}><a href={f.source_url} target="_blank" rel="noreferrer">{f.fact}</a></li>
                ))}
              </ul>
            </section>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}

function CompanyView({ detail, others, onChanged, onAnalysed }: {
  detail: Detail; others: Summary[]; onChanged: (message: string | null) => void;
  onAnalysed: (fresh: Detail | null, error: string | null) => void;
}) {
  // a field needs 2+ roles to count as the way in
  const ways = [...detail.best_way_in].sort((a, b) => Number(b.roles >= 2) - Number(a.roles >= 2) || b.match - a.match);
  const best = ways[0];
  const most = Math.max(1, ...detail.asks.map((a) => a.jobs));
  return (
    <div className="co-main">
      <header className="ins-card co-head">
        <div className="co-title">
          <div className="co-tags">
            <span className={`sec-pill sec-${detail.section}`}>{LABEL[detail.section]}{detail.moved ? " · moved by you" : ""}</span>
            <span className="muted">{detail.roles.length} role{detail.roles.length === 1 ? "" : "s"} in your fields</span>
          </div>
          <h2>{detail.name}</h2>
          {detail.names.length > 1 ? (
            <span className="muted small">Also posts as {detail.names.slice(1).join(", ")}. Counted as one company.</span>
          ) : null}
        </div>
        <div className="co-actions">
          <MoveMenu detail={detail} onMoved={onChanged} />
          <MergeMenu detail={detail} others={others} onMerged={onChanged} />
        </div>
      </header>

      <div className="co-grid">
        <article className="ins-card co-card">
          <header className="ins-head">
            <h3 className="ins-label">Best way in</h3>
            <span className="muted small">your average match, by field</span>
          </header>
          {ways.map((way, i) => (
            <div key={way.field} className="way">
              <div className="way-head">
                <span className={i === 0 ? "strong" : ""}>{way.field} <span className="muted">· {way.roles} role{way.roles === 1 ? "" : "s"}</span></span>
                <span className="num strong">{way.match}%</span>
              </div>
              <span className="readiness-track"><span className={i === 0 ? "readiness-strong" : "way-other"} style={{ width: `${way.match}%` }} /></span>
            </div>
          ))}
          {best ? (
            <p className="way-note">
              {best.field} is your best way in here: {best.roles} of {detail.roles.length} roles, and your highest average match.
            </p>
          ) : <p className="muted">No match scores for these roles yet.</p>}
        </article>

        <article className="ins-card co-card">
          <header className="ins-head">
            <h3 className="ins-label">What their roles ask for</h3>
            <span className="muted small">you meet it in</span>
          </header>
          {detail.asks.length === 0 ? <p className="muted">These roles haven't been sorted yet.</p> : null}
          {detail.asks.map((ask) => (
            <div key={`${ask.category}|${ask.name}`} className="ask">
              <span className="ask-name" title={`${ask.name} (${ask.category})`}>{ask.name}</span>
              <span className="ask-bar" style={{ width: `${(100 * ask.jobs) / most}%` }}>
                <span className="split-have" style={{ flexGrow: ask.have }} />
                <span className="split-missing" style={{ flexGrow: ask.jobs - ask.have }} />
              </span>
              <span className="num ask-count">{ask.have}/{ask.jobs}</span>
            </div>
          ))}
        </article>
      </div>

      <article className="ins-card co-card">
        <header className="ins-head">
          <h3 className="ins-label">Roles found</h3>
          <span className="muted small">best match first</span>
        </header>
        <div className="heat-scroll">
          <table className="co-roles-table">
            <thead>
              <tr><th scope="col">Role</th><th scope="col">Type</th><th scope="col">Match</th><th scope="col">Must-haves you're missing</th><th scope="col"><span className="visually-hidden">Links</span></th></tr>
            </thead>
            <tbody>
              {detail.roles.map((role) => (
                <tr key={role.key}>
                  <td>{role.title}</td>
                  <td className="muted co-type">{role.job_type}</td>
                  <td className={`num strong match-${role.match === null ? "none" : role.match >= 70 ? "high" : role.match >= 50 ? "mid" : "low"}`}>
                    {role.match === null ? "n/a" : `${role.match}%`}
                  </td>
                  <td className="muted">{role.missing.length ? role.missing.join(", ") : "None"}</td>
                  <td className="co-links">
                    <a className="apps-link" href={role.url} target="_blank" rel="noreferrer">Posting</a>
                    <button type="button" className="q-link" onClick={() => openResume(role.key)}>Resume</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </article>

      <DeepAnalysis detail={detail} onDone={onAnalysed} />
    </div>
  );
}

export function CompaniesPage() {
  const [data, setData] = useState<Sections | null>(null);
  const [failed, setFailed] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [search, setSearch] = useState("");
  const [tip, setTip] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    fetch(API_URL + "/companies")
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((found: Sections) => {
        setData(found);
        const all = SECTIONS.flatMap((s) => found.sections[s.value]);
        setSelected((current) => (current && all.some((c) => c.key === current) ? current : all[0]?.key ?? null));
      })
      .catch(() => setFailed(true));
  }, [version]);

  useEffect(() => {
    if (!selected) return;
    setDetail(null);
    fetch(`${API_URL}/companies/${encodeURIComponent(selected)}`)
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setDetail)
      .catch(() => setDetail(null));
  }, [selected, version]);

  const words = search.trim().toLowerCase();
  const filtered = useMemo(() => {
    if (!data) return null;
    const match = (c: Summary) => !words || c.names.some((n) => n.toLowerCase().includes(words));
    return Object.fromEntries(SECTIONS.map((s) => [s.value, data.sections[s.value].filter(match)])) as Record<Section, Summary[]>;
  }, [data, words]);
  const others = useMemo(
    () => (data ? SECTIONS.flatMap((s) => data.sections[s.value]).filter((c) => c.key !== selected).sort((a, b) => a.name.localeCompare(b.name)) : []),
    [data, selected],
  );

  function pick(key: string) {
    setSelected(key);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function analysed(fresh: Detail | null, error: string | null) {
    setTip(error);
    if (fresh) {
      setDetail(fresh);
      setVersion((v) => v + 1);  // refresh the list's badges
    }
  }

  function changed(error: string | null) {
    setTip(error);
    setVersion((v) => v + 1);
  }

  if (failed) {
    return <p className="watch-sub">The app backend is not running. Start the API, then reload.</p>;
  }
  return (
    <div className="co-page">
      <nav className="co-side" aria-label="Companies by section">
        <h1 className="serif ins-title">Companies</h1>
        <input className="demand-search" type="search" placeholder="Find a company" value={search}
               onChange={(e) => setSearch(e.target.value)} aria-label="Find a company" />
        {data && data.busy.length ? (
          <div className="co-hint">
            <strong>Busy companies not in your goals</strong>
            <span>
              {data.busy.map((c, i) => (
                <span key={c.key}>
                  {i ? " and " : ""}
                  <button type="button" className="q-link" onClick={() => pick(c.key)}>{c.name}</button> ({c.roles} roles)
                </span>
              ))}
              {" "}post often. Move one to Dream or Target?
            </span>
          </div>
        ) : null}
        {filtered ? SECTIONS.map((s) => (
          <SectionList key={s.value} section={s} items={filtered[s.value]} selected={selected} searching={Boolean(words)}
                       onPick={pick} />
        )) : null}
      </nav>
      <div className="co-content">
        {tip ? <p className="ws-tip">{tip}</p> : null}
        {detail ? <CompanyView detail={detail} others={others} onChanged={changed} onAnalysed={analysed} /> : (
          <p className="watch-sub">{data ? "Loading the company" : "Loading companies"}</p>
        )}
      </div>
    </div>
  );
}
