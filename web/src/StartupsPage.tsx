import { useEffect, useState } from "react";
import { API_URL } from "./config";
import { ArrowLeftIcon } from "./icons";
import { Avatar } from "./Jobs";
import { type Draft, type Lead, LeadCard, host } from "./OutreachPage";

const POLL_MS = 5000;

type Startup = {
  key: string;
  name: string;
  website: string;
  about: string;
  source: "yc" | "yours";
  tags: string[];
  yc_url: string | null;
  company_email: string | null;
  email_source_url: string | null;
  email_verified_on: string | null;
  searched_at: string;
  skills: string[];
  open_role: string | null;
  people: Lead[];
};

type StartupList = { searching: boolean; startups: Startup[] };

type Place = "all" | "canada" | "remote" | "us";

const PLACES: { name: Place; label: string; has: (s: Startup) => boolean; empty: string }[] = [
  { name: "all", label: "All", has: () => true, empty: "" },
  { name: "canada", label: "Canada", has: (s) => s.tags.includes("Canada"), empty: "No startups in Canada yet." },
  {
    name: "remote", label: "Remote",
    has: (s) => s.tags.includes("Fully remote") || s.tags.includes("Partly remote"),
    empty: "No remote startups yet.",
  },
  { name: "us", label: "US", has: (s) => s.tags.includes("US"), empty: "No US startups yet." },
];

const PLACE_TAGS = new Set(["Canada", "Fully remote", "Partly remote", "US"]);

function oneLiner(startup: Startup): string {
  return startup.about.split("\n")[0].trim();
}

function toSend(startup: Startup): number {
  return startup.people.filter((lead) => lead.drafts.some((d) => d.status === "draft")).length;
}

function Tags({ startup }: { startup: Startup }) {
  return (
    <>
      {startup.tags.map((tag) => (
        <span key={tag} className={`job-tag${PLACE_TAGS.has(tag) ? " place" : tag === "Your list" ? " mine" : ""}`}>
          {tag}
        </span>
      ))}
      {startup.open_role && <span className="job-tag urgent">Open role</span>}
    </>
  );
}

function StartupCard({ startup, selected, onSelect }: { startup: Startup; selected: boolean; onSelect: () => void }) {
  const waiting = toSend(startup);
  const people = startup.people.length;
  return (
    <button type="button" className={`job-card${selected ? " selected" : ""}`} onClick={onSelect}>
      <div className="job-card-head">
        <Avatar company={startup.name} />
        <div className="job-card-title">
          <strong>{startup.name}</strong>
          <span>{oneLiner(startup) || host(startup.website)}</span>
        </div>
      </div>
      {startup.skills.length > 0 && (
        <div className="skill-pills">
          {startup.skills.slice(0, 4).map((skill) => (
            <span key={skill} className="skill-pill have" title={skill}>{skill}</span>
          ))}
        </div>
      )}
      <div className="job-card-foot">
        <Tags startup={startup} />
        <span className="job-card-source">
          {people === 0 ? "No founders found" : `${people} ${people === 1 ? "founder" : "founders"}`}
          {waiting > 0 ? ` · ${waiting} to send` : ""}
        </span>
      </div>
    </button>
  );
}

function founderSearch(startup: Startup): string {
  return "https://www.linkedin.com/search/results/people/?keywords=" + encodeURIComponent(`${startup.name} founder`);
}

function StartupDetail({ startup, onClose, onOpenJob, onStatus }: {
  startup: Startup;
  onClose: () => void;
  onOpenJob: (key: string) => void;
  onStatus: (draftId: number, status: Draft["status"]) => void;
}) {
  return (
    <article className="job-detail" key={startup.key}>
      <button type="button" className="detail-back" onClick={onClose}>
        <ArrowLeftIcon size={16} /> Back to startups
      </button>

      <header className="detail-head">
        <Avatar company={startup.name} />
        <div>
          <h2>{startup.name}</h2>
          <p>{oneLiner(startup) || "No description"}</p>
        </div>
      </header>

      <div className="detail-meta">
        <Tags startup={startup} />
      </div>

      <div className="detail-actions">
        {startup.open_role && (
          <button type="button" className="primary-button" onClick={() => onOpenJob(startup.open_role!)}>
            See their open role
          </button>
        )}
        {startup.website && (
          <a className="secondary-button" href={startup.website} target="_blank" rel="noreferrer">Open website</a>
        )}
        {startup.yc_url && (
          <a className="secondary-button" href={startup.yc_url} target="_blank" rel="noreferrer">YC page</a>
        )}
      </div>

      <section className="detail-section">
        <h3>Company email</h3>
        {startup.company_email && startup.email_source_url ? (
          <p className="out-email">
            <strong>{startup.company_email}</strong>, published on{" "}
            <a className="apps-link" href={startup.email_source_url} target="_blank" rel="noreferrer">
              {host(startup.email_source_url)}
            </a>
            {startup.email_verified_on ? `, checked ${startup.email_verified_on}` : ""}
          </p>
        ) : (
          <p className="home-empty">No general inbox is published on their site, so there is no email draft.</p>
        )}
      </section>

      <section className="detail-section">
        <h3>Founders</h3>
        {startup.people.length === 0 ? (
          <p className="home-empty">
            No founders were listed where Remui looked.{" "}
            <a className="out-find" href={founderSearch(startup)} target="_blank" rel="noreferrer">
              Find founders on LinkedIn
            </a>
          </p>
        ) : (
          startup.people.map((lead) => <LeadCard key={lead.id} lead={lead} onStatus={onStatus} />)
        )}
      </section>

      {startup.skills.length > 0 && (
        <section className="detail-section">
          <h3>Your skills they mention</h3>
          <div className="skill-pills">
            {startup.skills.map((skill) => <span key={skill} className="skill-pill have">{skill}</span>)}
          </div>
        </section>
      )}

      {startup.about && (
        <section className="detail-section">
          <h3>About</h3>
          <div className="job-description">
            {startup.about.split("\n").filter(Boolean).map((line, index) => <p key={index}>{line}</p>)}
          </div>
        </section>
      )}
    </article>
  );
}

export function StartupsPage({ onOpenJob }: { onOpenJob: (key: string) => void }) {
  const [data, setData] = useState<StartupList | null>(null);
  const [failed, setFailed] = useState(false);
  const [place, setPlace] = useState<Place>("all");
  const [selected, setSelected] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  function load() {
    return fetch(API_URL + "/startups")
      .then((response) => (response.ok ? response.json() : Promise.reject()))
      .then((list: StartupList) => { setData(list); setFailed(false); })
      .catch(() => setFailed(true));
  }

  useEffect(() => { load(); }, []);

  const searching = data?.searching ?? false;
  useEffect(() => {
    if (!searching) return;
    const timer = window.setInterval(load, POLL_MS);
    return () => window.clearInterval(timer);
  }, [searching]);

  async function searchNow() {
    const response = await fetch(API_URL + "/startups/search", { method: "POST" }).catch(() => null);
    const result = response?.ok ? await response.json() : null;
    setNote(result?.message ?? "Couldn't start the search. Check that the Remui server is running.");
    load();
  }

  async function setStatus(draftId: number, status: Draft["status"]) {
    if (!data) return;
    const before = data;
    setData({
      ...data,
      startups: data.startups.map((s) => ({
        ...s,
        people: s.people.map((lead) => ({
          ...lead, drafts: lead.drafts.map((d) => (d.id === draftId ? { ...d, status } : d)),
        })),
      })),
    });
    const response = await fetch(`${API_URL}/outreach/drafts/${draftId}/status`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status }),
    }).catch(() => null);
    if (response?.ok) return;
    setData(before);
    setNote("That change didn't save. Check that the Remui server is running, then try again.");
  }

  if (failed && !data) {
    return <p className="watch-sub">The app backend is not running. Start the API, then reload.</p>;
  }
  if (!data) {
    return null;
  }

  const current = PLACES.find((p) => p.name === place)!;
  const shown = data.startups.filter(current.has);
  const detail = data.startups.find((s) => s.key === selected) ?? null;

  return (
    <div className={detail ? "jobs-page has-detail" : "jobs-page"}>
      <div className="jobs-column">
        <header className="jobs-head">
          <h1 className="page-title">Startups</h1>
          <p className="page-lede">
            Small startups to message even with no open role. Remui adds 5 a day. Nothing is sent from here: copy a
            draft, send it yourself, then mark it.
          </p>
        </header>

        <div className="list-tabs" role="tablist" aria-label="Where they hire">
          {PLACES.map((p) => (
            <button key={p.name} type="button" role="tab" aria-selected={place === p.name}
                    className={`list-tab${place === p.name ? " active" : ""}`} onClick={() => setPlace(p.name)}>
              {p.label}
              <span className="list-count">{data.startups.filter(p.has).length}</span>
            </button>
          ))}
        </div>

        <p className="jobs-result">
          {searching ? "Looking for founders now…" : `${shown.length} ${shown.length === 1 ? "startup" : "startups"}`}
          {!searching && (
            <button type="button" className="text-button" onClick={searchNow}>Find more now</button>
          )}
        </p>
        {note && <p className="detail-note">{note}</p>}

        <div className="job-cards">
          {shown.map((startup) => (
            <StartupCard key={startup.key} startup={startup} selected={selected === startup.key}
                         onSelect={() => setSelected(startup.key)} />
          ))}
          {shown.length === 0 && (
            <p className="home-empty">
              {data.startups.length === 0
                ? "No startups yet. Remui looks at 5 a day at 8:30, or tap Find more now."
                : current.empty}
            </p>
          )}
        </div>
      </div>

      <div className="detail-column">
        {detail ? (
          <StartupDetail startup={detail} onClose={() => setSelected(null)} onOpenJob={onOpenJob}
                         onStatus={setStatus} />
        ) : (
          <div className="detail-empty">
            <strong>Pick a startup</strong>
            <p>Its founders, their LinkedIn, the company email and your drafts open here.</p>
          </div>
        )}
      </div>
    </div>
  );
}
