import { useEffect, useMemo, useState } from "react";

const API_URL = "http://127.0.0.1:8000";

type Readiness = { field: string; jobs: number; strong: number; close: number };
type DemandRow = {
  category: string; name: string; jobs: number;
  have: number; partial: number; missing: number; gains: number;
};
type HeatRow = { name: string; cells: Record<string, number> };
type Demand = {
  jobs: number; unsorted: number; local_jobs: number; rows: DemandRow[];
  readiness: Readiness[]; heat: HeatRow[]; job_types: Record<string, number>;
  companies: string[]; cities: string[];
};
type Count = { name: string; jobs: number };
type Profile = DemandRow & { fields: Count[]; companies: Count[]; together: Count[]; by_type: Record<string, number> };
type Filters = { section: string; job_type: string; company: string; city: string };

const CATEGORIES = [
  { value: "technical", label: "Technical", color: "var(--blue)" },
  { value: "certification", label: "Certifications", color: "var(--teal)" },
  { value: "academic", label: "Academic", color: "var(--plum)" },
  { value: "experience", label: "Experience", color: "var(--rust)" },
  { value: "other", label: "Other requirements", color: "var(--muted)" },
];
const CLOSABLE = new Set(["technical", "certification"]);
const SECTIONS = [
  { value: "dream", label: "Dream" },
  { value: "target", label: "Target" },
  { value: "local", label: "Local" },
  { value: "remote", label: "Remote & elsewhere" },
];
const JOB_TYPES = ["Intern / co-op", "Junior", "Intermediate or senior", "Not stated"];
const NO_FILTERS: Filters = { section: "", job_type: "", company: "", city: "" };
const TOP = 5;

function query(values: Record<string, string>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) if (value) params.set(key, value);
  const text = params.toString();
  return text ? `?${text}` : "";
}

function pct(part: number, whole: number): number {
  return whole ? Math.round((100 * part) / whole) : 0;
}

function Select({ label, value, options, onChange }: {
  label: string; value: string; options: { value: string; label: string }[]; onChange: (value: string) => void;
}) {
  return (
    <label className={`demand-filter${value ? " set" : ""}`}>
      <span className="visually-hidden">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{label}</option>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      <span className="demand-caret" aria-hidden="true">▼</span>
    </label>
  );
}

/** One bar split into what you meet (green), partly meet (pale) and miss (red). */
function SplitBar({ row, width = 100 }: { row: DemandRow; width?: number }) {
  return (
    <span className="split-track" style={{ width: `${width}%` }}
          title={`You meet it in ${row.have}, partly in ${row.partial}, missing in ${row.missing}`}>
      <span className="split-have" style={{ flexGrow: row.have }} />
      <span className="split-partial" style={{ flexGrow: row.partial }} />
      <span className="split-missing" style={{ flexGrow: row.missing }} />
    </span>
  );
}

function Ring({ value, label, size = 84 }: { value: number; label: string; size?: number }) {
  const r = size / 2 - 8;
  const around = 2 * Math.PI * r;
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={label} className="ring">
      <circle cx={size / 2} cy={size / 2} r={r} className="ring-track" />
      <circle cx={size / 2} cy={size / 2} r={r} className="ring-fill"
              strokeDasharray={`${(around * value) / 100} ${around}`} transform={`rotate(-90 ${size / 2} ${size / 2})`} />
      <text x="50%" y="50%" dominantBaseline="central" textAnchor="middle" className="ring-text">{value}%</text>
    </svg>
  );
}

function ReadinessCard({ readiness }: { readiness: Readiness[] }) {
  const ordered = [...readiness].sort((a, b) => pct(b.strong, b.jobs) - pct(a.strong, a.jobs));
  const best = ordered[0];
  if (!best) return null;
  return (
    <section className="ins-card readiness" aria-label="Your readiness">
      <div className="readiness-lead">
        <span className="ins-label">Your readiness</span>
        <h2>You're closest to {best.field}</h2>
        <p>
          A strong match (70% or more) for {pct(best.strong, best.jobs)}% of its {best.jobs} jobs.
          100% would mean you're a strong match for every job in that field.
        </p>
        <ul className="readiness-key">
          <li><span className="key-strong" />Strong match</li>
          <li><span className="key-close" />Close, 50 to 69%</li>
          <li><span className="key-far" />Further</li>
        </ul>
      </div>
      <ol className="readiness-bars">
        {ordered.map((field) => (
          <li key={field.field}>
            <div className="readiness-row-head">
              <span className="readiness-field">{field.field} <span className="muted">· {field.jobs} jobs</span></span>
              <span className="num readiness-value">{pct(field.strong, field.jobs)}%</span>
            </div>
            <span className="readiness-track">
              <span className="readiness-strong" style={{ width: `${pct(field.strong, field.jobs)}%` }} />
              <span className="readiness-close" style={{ width: `${pct(field.close, field.jobs)}%` }} />
            </span>
          </li>
        ))}
      </ol>
    </section>
  );
}

function SkillsToClose({ rows, onOpen }: { rows: DemandRow[]; onOpen: (row: DemandRow) => void }) {
  const next = rows
    .filter((r) => CLOSABLE.has(r.category) && r.partial + r.missing > 0)
    .sort((a, b) => b.gains - a.gains || b.partial + b.missing - (a.partial + a.missing))
    .slice(0, 6);
  return (
    <section className="ins-card to-close" aria-label="Skills to close next">
      <header className="ins-head">
        <h2>Skills to close next</h2>
        <span className="muted">ranked by jobs that would become strong matches</span>
      </header>
      <ol className="to-close-list">
        {next.map((row) => (
          <li key={`${row.category}|${row.name}`}>
            <button type="button" className="to-close-row" onClick={() => onOpen(row)}>
              <span className="to-close-name">{row.name}</span>
              <span className="to-close-bar"><SplitBar row={row} /></span>
              <span className="to-close-note muted">you have it in {row.have} of {row.jobs}</span>
              <span className={`gain-pill${row.gains ? "" : " none"}`}>
                {row.gains ? `+${row.gains} strong match${row.gains === 1 ? "" : "es"}` : "no new strong matches"}
              </span>
            </button>
          </li>
        ))}
      </ol>
    </section>
  );
}

function CategoryCard({ category, rows, onOpen }: {
  category: (typeof CATEGORIES)[number]; rows: DemandRow[]; onOpen: (row: DemandRow) => void;
}) {
  const [all, setAll] = useState(false);
  const [search, setSearch] = useState("");
  const words = search.trim().toLowerCase();
  const shown = (all ? rows.filter((r) => !words || r.name.toLowerCase().includes(words)) : rows.slice(0, TOP));
  const most = Math.max(1, ...rows.map((r) => r.jobs));
  return (
    <article className={`ins-card cat-card${all ? " expanded" : ""}`}>
      <header className="ins-head">
        <h2>{category.label}</h2>
        {rows.length > TOP ? (
          <button type="button" className="q-link" onClick={() => setAll(!all)}>
            {all ? "Top 5" : `All ${rows.length} →`}
          </button>
        ) : null}
      </header>
      {all ? (
        <input className="demand-search" type="search" placeholder={`Find in ${category.label.toLowerCase()}`}
               value={search} onChange={(e) => setSearch(e.target.value)} aria-label={`Find in ${category.label}`} />
      ) : null}
      {rows.length === 0 ? <p className="muted">Nothing here for these filters.</p> : null}
      <ol className="cat-list">
        {shown.map((row) => (
          <li key={row.name}>
            <button type="button" className="cat-row" onClick={() => onOpen(row)}>
              <span className="cat-name">{row.name}</span>
              <span className="num cat-count">{row.jobs}</span>
              <span className="cat-bar"><SplitBar row={row} width={pct(row.jobs, most)} /></span>
            </button>
          </li>
        ))}
      </ol>
    </article>
  );
}

function Heatmap({ heat, types }: { heat: HeatRow[]; types: Record<string, number> }) {
  if (!heat.length) return null;
  let top = { name: "", type: "", value: -1 };
  for (const row of heat) {
    for (const type of JOB_TYPES) {
      if ((types[type] ?? 0) >= 30 && (row.cells[type] ?? 0) > top.value) top = { name: row.name, type, value: row.cells[type] };
    }
  }
  return (
    <section className="ins-card heat" aria-label="Where each skill matters">
      <header className="ins-head">
        <div>
          <h2 className="serif">{top.name} shows up in {top.value}% of {top.type.toLowerCase()} roles</h2>
          <p className="muted">Share of each job type asking for the skill. Darker is more often.</p>
        </div>
      </header>
      <div className="heat-scroll">
        <table className="heat-table">
          <thead>
            <tr>
              <th scope="col">Skill</th>
              {JOB_TYPES.map((t) => <th scope="col" key={t}>{t} <span className="muted num">{types[t] ?? 0}</span></th>)}
            </tr>
          </thead>
          <tbody>
            {heat.map((row) => (
              <tr key={row.name}>
                <th scope="row">{row.name}</th>
                {JOB_TYPES.map((t) => {
                  const value = row.cells[t] ?? 0;
                  return (
                    <td key={t} className="num" style={{
                      background: `rgba(2, 70, 241, ${(0.06 + (value / 50) * 0.8).toFixed(2)})`,
                      color: value >= 30 ? "#fff" : "var(--ink)",
                    }}>{value}%</td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted small">Job types with few jobs (under 30) give rough shares.</p>
    </section>
  );
}

function CountList({ title, items, color }: { title: string; items: Count[]; color: string }) {
  const most = Math.max(1, ...items.map((i) => i.jobs));
  return (
    <div className="profile-block">
      <h3 className="ins-label">{title}</h3>
      {items.length === 0 ? <p className="muted">None yet.</p> : null}
      {items.map((item) => (
        <div key={item.name} className="profile-count">
          <span className="profile-count-name">{item.name}</span>
          <span className="profile-count-bar"><span style={{ width: `${pct(item.jobs, most)}%`, background: color }} /></span>
          <span className="num">{item.jobs}</span>
        </div>
      ))}
    </div>
  );
}

function SkillProfile({ skill, filters, onClose, onOpen }: {
  skill: DemandRow; filters: Filters; onClose: () => void; onOpen: (name: string) => void;
}) {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setProfile(null);
    setFailed(false);
    fetch(`${API_URL}/demand/skill${query({ ...filters, category: skill.category, name: skill.name })}`)
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setProfile)
      .catch(() => setFailed(true));
  }, [skill, filters]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const row = profile ?? skill;
  return (
    <div className="profile-scrim" onClick={onClose}>
      <aside className="profile" aria-label={`${skill.name} profile`} onClick={(e) => e.stopPropagation()}>
        <header className="profile-head">
          <Ring value={pct(row.have, row.jobs)} size={96} label={`You meet ${skill.name} in ${row.have} of ${row.jobs} jobs`} />
          <div className="profile-title">
            <span className="cat-pill">{CATEGORIES.find((c) => c.value === skill.category)?.label ?? skill.category}</span>
            <h2>{skill.name}</h2>
            <p className="muted">Asked by {row.jobs} job{row.jobs === 1 ? "" : "s"}. You meet it in {row.have}.</p>
          </div>
          <button type="button" className="demand-close" onClick={onClose} aria-label="Close">×</button>
        </header>
        {failed ? <p className="muted">Couldn't load this skill. Check that the Remui server is running.</p> : null}

        <div className="profile-block">
          <h3 className="ins-label">You and {skill.name}</h3>
          <SplitBar row={row} />
          <ul className="profile-split">
            <li><span className="key-strong" />Meet it <strong className="num">{row.have}</strong></li>
            <li><span className="key-close" />Partly <strong className="num">{row.partial}</strong></li>
            <li><span className="key-missing" />Missing <strong className="num">{row.missing}</strong></li>
          </ul>
          <p className="profile-gain">
            {row.gains
              ? <>Closing it would make <strong>{row.gains} more job{row.gains === 1 ? "" : "s"}</strong> a strong match.</>
              : "Closing it alone wouldn't push any job past a strong match."}
          </p>
        </div>

        {profile ? (
          <>
            <CountList title="Where it matters" items={profile.fields} color="var(--sage)" />
            <CountList title="Companies asking most" items={profile.companies} color="var(--teal)" />
            <div className="profile-block">
              <h3 className="ins-label">Often asked together</h3>
              <div className="chips">
                {profile.together.map((t) => (
                  <button key={t.name} type="button" className="chip-btn" onClick={() => onOpen(t.name)}>
                    {t.name} <span className="muted num">{t.jobs}</span>
                  </button>
                ))}
              </div>
            </div>
            <div className="profile-block">
              <h3 className="ins-label">By job type</h3>
              {JOB_TYPES.map((t) => (
                <div key={t} className="profile-count">
                  <span className="profile-count-name">{t}</span>
                  <span className="profile-count-bar"><span style={{ width: `${profile.by_type[t] ?? 0}%`, background: "var(--blue)" }} /></span>
                  <span className="num">{profile.by_type[t] ?? 0}%</span>
                </div>
              ))}
            </div>
          </>
        ) : null}
        <div className="profile-block profile-later">
          <h3 className="ins-label">Project ideas</h3>
          <p className="muted">Come from a company's Get analysis: a project that ends in a resume line you can honestly write.</p>
        </div>
      </aside>
    </div>
  );
}

export function DemandPage() {
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [data, setData] = useState<Demand | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState<DemandRow | null>(null);

  useEffect(() => {
    setFailed(false);
    fetch(`${API_URL}/demand${query(filters)}`)
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setData)
      .catch(() => setFailed(true));
  }, [filters]);

  const byCategory = useMemo(() => {
    const found: Record<string, DemandRow[]> = {};
    for (const row of data?.rows ?? []) (found[row.category] ??= []).push(row);
    return found;
  }, [data]);

  function setFilter(key: keyof Filters, value: string) {
    setOpen(null);
    setFilters((previous) => ({ ...previous, [key]: value }));
  }

  function openByName(name: string) {
    const row = data?.rows.find((r) => r.name === name && r.category !== "soft");
    if (row) setOpen(row);
  }

  if (failed) {
    return <p className="watch-sub">The app backend is not running. Start the API, then reload.</p>;
  }
  if (data !== null && data.readiness === undefined) {
    return <p className="watch-sub">The new analytics need a backend update. It's waiting on your go.</p>;
  }

  const filtered = Object.values(filters).some(Boolean);
  const soft = byCategory.soft ?? [];
  return (
    <div className="demand-page">
      <header className="ins-top">
        <div>
          <h1 className="serif ins-title">Skill demand</h1>
          <p className="watch-sub">
            {data === null
              ? "Counting what jobs ask for"
              : `What ${data.jobs} job${data.jobs === 1 ? "" : "s"} ask for, counted once per job` +
                (data.unsorted ? ` · ${data.unsorted} not sorted yet` : "")}
          </p>
        </div>
        <div className="demand-filters">
          <Select label="All sections" value={filters.section} options={SECTIONS} onChange={(v) => setFilter("section", v)} />
          <Select label="Any job type" value={filters.job_type} options={JOB_TYPES.map((t) => ({ value: t, label: t }))}
                  onChange={(v) => setFilter("job_type", v)} />
          <Select label="Any company" value={filters.company}
                  options={(data?.companies ?? []).map((c) => ({ value: c, label: c }))} onChange={(v) => setFilter("company", v)} />
          <Select label="Any city" value={filters.city} options={(data?.cities ?? []).map((c) => ({ value: c, label: c }))}
                  onChange={(v) => setFilter("city", v)} />
          {filtered ? (
            <button type="button" className="q-link" onClick={() => { setOpen(null); setFilters(NO_FILTERS); }}>Clear</button>
          ) : null}
        </div>
      </header>

      {data ? (
        <>
          <ReadinessCard readiness={data.readiness} />

          <div className="ins-row">
            <SkillsToClose rows={data.rows} onOpen={setOpen} />
            <aside className="ins-card glance" aria-label="At a glance">
              <h2 className="ins-label">At a glance</h2>
              <div className="glance-ring">
                <Ring value={pct(data.local_jobs, data.jobs)} label={`${pct(data.local_jobs, data.jobs)}% of jobs are in your cities`} />
                <span>{data.local_jobs} of {data.jobs} jobs are in your cities</span>
              </div>
              <dl className="glance-list">
                <div><dt>Jobs counted</dt><dd className="num">{data.jobs}</dd></div>
                <div><dt>Different asks</dt><dd className="num">{data.rows.length}</dd></div>
                <div><dt>Intern or co-op roles</dt><dd className="num">{data.job_types["Intern / co-op"] ?? 0}</dd></div>
              </dl>
            </aside>
          </div>

          <header className="ins-section">
            <h2 className="serif">What jobs ask for</h2>
            <ul className="readiness-key">
              <li><span className="key-strong" />You meet it</li>
              <li><span className="key-close" />Partly</li>
              <li><span className="key-missing" />Missing</li>
            </ul>
          </header>
          <div className="cat-grid">
            {CATEGORIES.map((c) => (
              <CategoryCard key={c.value} category={c} rows={byCategory[c.value] ?? []} onOpen={setOpen} />
            ))}
            <article className="ins-card cat-card soft-card">
              <header className="ins-head">
                <h2 className="muted">Soft skills</h2>
                <span className="soft-pill">Not used for advice</span>
              </header>
              <div className="chips">
                {soft.slice(0, 10).map((s) => (
                  <span key={s.name} className="chip-static">{s.name} <span className="muted num">{s.jobs}</span></span>
                ))}
              </div>
              <p className="muted small">Shown for reference. A project or certificate can't prove these, so Remui never builds a plan around them.</p>
            </article>
          </div>

          <Heatmap heat={data.heat} types={data.job_types} />
        </>
      ) : null}

      {open ? <SkillProfile skill={open} filters={filters} onClose={() => setOpen(null)} onOpen={openByName} /> : null}
    </div>
  );
}
