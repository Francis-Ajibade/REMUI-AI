import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import CountUp from "./CountUp";
import type { JobDetail, JobRow } from "./types";
import { AlertIcon, ArrowLeftIcon, ArrowRightIcon, CheckIcon, SearchIcon } from "./icons";
import { API_URL } from "./config";

type Props = {
  loadJobs: () => Promise<JobRow[] | null>;
  loadJobDetail: (key: string) => Promise<JobDetail | null>;
  onViewResume: (key: string) => void;
};


type Action = "tailor" | "skip" | "applied" | "leads";

async function runAction(key: string, action: Action): Promise<{ ok: boolean; message: string }> {
  const response = await fetch(`${API_URL}/jobs/${key}/${action}`, { method: "POST" }).catch(() => null);
  if (!response?.ok) return { ok: false, message: "The app backend didn't answer. Is the API running?" };
  return response.json();
}

type ListName = "active" | "batch" | "waiting" | "tailored" | "applied" | "skipped" | "removed";
type BatchInfo = { number: number; done: number; total: number; goal_met: boolean };

async function loadBatch(next = false): Promise<BatchInfo | null> {
  const response = await fetch(`${API_URL}/batch${next ? "/next" : ""}`, { method: next ? "POST" : "GET" })
    .catch(() => null);
  return response?.ok ? response.json() : null;
}
type SortName = "match" | "closing" | "newest";

const LISTS: { name: ListName; label: string; statuses: JobRow["status"][] }[] = [
  { name: "batch", label: "Current batch", statuses: [] }, // the 10 shared with Telegram, done ones included
  { name: "active", label: "Active now", statuses: [] }, // jobs with a tailor in flight, whatever their status
  { name: "waiting", label: "Waiting to send", statuses: ["analyzed"] },
  { name: "tailored", label: "Tailored", statuses: ["tailored"] },
  { name: "applied", label: "Applied", statuses: ["applied"] },
  { name: "skipped", label: "Skipped", statuses: ["skipped"] },
  { name: "removed", label: "Removed", statuses: ["rejected"] },
];

const WORKPLACES = ["Remote", "Hybrid", "On-site"];
const CLOSING_SOON_DAYS = 7;
const AVATAR_TONES = ["tone-ink", "tone-sage", "tone-blue", "tone-amber", "tone-plum"];

function daysFromToday(value: string) {
  const [year, month, day] = value.slice(0, 10).split("-").map(Number);
  const then = new Date(year, month - 1, day);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((then.getTime() - today.getTime()) / 86_400_000);
}

function postedLabel(value: string | null) {
  if (!value) {
    return null;
  }
  const days = -daysFromToday(value);
  if (days <= 0) {
    return "Posted today";
  }
  return `Posted ${days} ${days === 1 ? "day" : "days"} ago`;
}

function closingLabel(value: string) {
  const days = daysFromToday(value);
  const [year, month, day] = value.split("-").map(Number);
  const date = new Date(year, month - 1, day).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  if (days === 0) {
    return "Closes today";
  }
  if (days > 0 && days <= CLOSING_SOON_DAYS) {
    return `Closes in ${days} ${days === 1 ? "day" : "days"} (${date})`;
  }
  return `Closes ${date}`;
}

const SOURCE_NAMES: Record<string, string> = {
  greenhouse: "Company board",
  lever: "Company board",
  ashby: "Company board",
  jsearch: "Google for Jobs",
  indeed: "Indeed",
  linkedin: "LinkedIn",
  glassdoor: "Glassdoor",
  github: "GitHub internship list",
  manual: "Sent by you",
};

export function Avatar({ company }: { company: string }) {
  let hash = 0;
  for (const letter of company) {
    hash = (hash * 31 + letter.charCodeAt(0)) >>> 0;
  }
  const initial = company.trim().charAt(0).toUpperCase() || "?";
  return <span className={`company-avatar ${AVATAR_TONES[hash % AVATAR_TONES.length]}`}>{initial}</span>;
}

function MatchBadge({ match, large = false }: { match: number | null; large?: boolean }) {
  const size = large ? " large" : "";
  if (match === null) {
    return <span className={`match-badge unknown${size}`}>Match unknown</span>;
  }
  const tone = match >= 50 ? " strong" : "";
  return (
    <span className={`match-badge${tone}${size}`}>
      <strong>{match}%</strong> match
    </span>
  );
}

function cleanMarkdown(text: string) {
  return text.replace(/\\([\\`*_{}[\]()#+\-.!&|>])/g, "$1");
}

function inline(text: string): ReactNode[] {
  return cleanMarkdown(text)
    .split(/(\*\*[^*]+\*\*)/g)
    .filter(Boolean)
    .map((part, index) =>
      part.startsWith("**") && part.endsWith("**") ? <strong key={index}>{part.slice(2, -2)}</strong> : part,
    );
}

function Description({ text }: { text: string }) {
  const lines = text.split("\n");
  const blocks: ReactNode[] = [];
  let bullets: string[] = [];
  let paragraph: string[] = [];

  const flush = () => {
    if (paragraph.length > 0) {
      blocks.push(<p key={blocks.length}>{inline(paragraph.join(" "))}</p>);
      paragraph = [];
    }
    if (bullets.length > 0) {
      blocks.push(
        <ul key={blocks.length}>
          {bullets.map((item, index) => (
            <li key={index}>{inline(item)}</li>
          ))}
        </ul>,
      );
      bullets = [];
    }
  };

  lines.forEach((raw, index) => {
    const line = raw.trim();
    const next = (lines[index + 1] ?? "").trim();
    if (/^[-=]{3,}$/.test(line)) {
      return;
    }
    if (!line) {
      flush();
      return;
    }
    if (/^[-=]{3,}$/.test(next) || /^#{1,6} /.test(line)) {
      flush();
      blocks.push(<h4 key={blocks.length}>{inline(line.replace(/^#{1,6} /, "").replace(/\*\*/g, ""))}</h4>);
      return;
    }
    const bullet = line.match(/^(?:[-*•]|\d+\.)\s+(.*)$/);
    if (bullet) {
      if (paragraph.length > 0) {
        const kept = bullets;
        bullets = [];
        flush();
        bullets = kept;
      }
      bullets.push(bullet[1]);
      return;
    }
    if (bullets.length > 0) {
      flush();
    }
    paragraph.push(line);
  });
  flush();
  return <div className="job-description">{blocks}</div>;
}

const isDone = (job: JobRow) => job.status === "skipped" || job.status === "applied";

function JobCard({ job, selected, onSelect, dimmed = false }: {
  job: JobRow; selected: boolean; onSelect: () => void; dimmed?: boolean;
}) {
  const tags = [job.workplace, job.employment].filter(Boolean) as string[];
  const posted = postedLabel(job.posted_at);
  return (
    <button type="button" className={`job-card${selected ? " selected" : ""}${dimmed ? " done" : ""}`} onClick={onSelect}
            data-agent-target={`job-${job.key}`}>
      <div className="job-card-head">
        <Avatar company={job.company} />
        <div className="job-card-title">
          <strong>{job.title}</strong>
          <span>
            {job.company}
            {job.location && ` · ${job.location}`}
          </span>
        </div>
        {job.status !== "rejected" && <MatchBadge match={job.match} />}
      </div>

      {job.status === "rejected" && job.rejected_reason ? (
        <p className="job-card-reason">{job.rejected_reason}</p>
      ) : (
        (job.matched.length > 0 || job.missing.length > 0) && (
          <div className="skill-pills">
            {job.matched.slice(0, 3).map((skill) => (
              <span key={"m" + skill} className="skill-pill have" title={skill}>
                {skill}
              </span>
            ))}
            {job.missing.slice(0, 2).map((skill) => (
              <span key={"x" + skill} className="skill-pill missing" title={`Missing: ${skill}`}>
                {skill}
              </span>
            ))}
          </div>
        )
      )}

      <div className="job-card-foot">
        {tags.map((tag) => (
          <span key={tag} className="job-tag">
            {tag}
          </span>
        ))}
        {job.term && <span className="job-tag term">{job.term}</span>}
        {job.closes_on && <span className="job-tag urgent">{closingLabel(job.closes_on)}</span>}
        {job.active === "running" && <span className="live-pill">tailoring</span>}
        {job.active === "waiting" && <span className="waiting-pill">questions waiting</span>}
        {job.status === "tailored" && !job.active && <span className="job-tag">Resume ready</span>}
        {job.batch !== null && job.status === "skipped" && <span className="job-tag done">✓ Skipped</span>}
        {job.batch !== null && job.status === "applied" && <span className="job-tag done">✓ Applied</span>}
        <span className="job-card-source">
          {[posted, SOURCE_NAMES[job.source] ?? job.source].filter(Boolean).join(" · ")}
        </span>
      </div>
    </button>
  );
}

const MARKS: Record<string, string> = { strong: "have", partial: "partial", missing: "missing" };

type PaneProps = {
  detail: JobDetail;
  active: JobRow["active"];
  onClose: () => void;
  onAction: (action: Action) => void;
  onViewResume: () => void;
  note: string | null;
};

function DetailPane({ detail, active, onClose, onAction, onViewResume, note }: PaneProps) {
  const musts = detail.requirements.filter((r) => r.importance === "must");
  const nices = detail.requirements.filter((r) => r.importance === "nice");
  const tags = [detail.workplace, detail.employment].filter(Boolean) as string[];

  const requirementList = (title: string, items: JobDetail["requirements"]) =>
    items.length > 0 && (
      <div className="requirement-group">
        <span className="requirement-group-title">{title}</span>
        <ul className="requirement-list">
          {items.map((r, index) => (
            <li key={index} className={`requirement ${MARKS[r.status] ?? "missing"}`}>
              <span className="requirement-mark">
                {r.status === "strong" ? <CheckIcon size={14} /> : r.status === "partial" ? "~" : "×"}
              </span>
              <div className="requirement-body">
                <div className="requirement-head">
                  <strong>{r.skill}</strong>
                  {r.status !== "missing" &&
                    r.evidence_ids.map((id) => (
                      <span key={id} className="evidence-chip">
                        {id}
                      </span>
                    ))}
                </div>
                <q className="requirement-quote">{r.quote}</q>
                <span className="requirement-reason">{r.reason}</span>
              </div>
            </li>
          ))}
        </ul>
      </div>
    );

  return (
    <article className="job-detail" key={detail.key}>
      <button type="button" className="detail-back" onClick={onClose}>
        <ArrowLeftIcon size={16} /> Back to jobs
      </button>

      <header className="detail-head">
        <Avatar company={detail.company} />
        <div>
          <h2>{detail.title}</h2>
          <p>
            {detail.company} · {detail.locations.join("; ") || "Location not stated"}
          </p>
        </div>
      </header>

      <div className="detail-meta">
        {detail.status !== "rejected" && <MatchBadge match={detail.match} large />}
        {tags.map((tag) => (
          <span key={tag} className="job-tag">
            {tag}
          </span>
        ))}
        {detail.sponsorship === "offered" && <span className="job-tag sponsor">Sponsors</span>}
        {detail.closes_on && <span className="job-tag urgent">{closingLabel(detail.closes_on)}</span>}
      </div>

      <div className="detail-actions">
        {active ? (
          <button type="button" className="primary-button" onClick={onViewResume}>
            {active === "running" ? "Watch it being built" : "Waiting for your answers"} <ArrowRightIcon size={18} />
          </button>
        ) : detail.status !== "rejected" && detail.status !== "applied" ? (
          <button type="button" className="primary-button" onClick={() => onAction("tailor")}>
            {detail.status === "tailored" ? "Rewrite resume" : "Tailor resume"}
          </button>
        ) : null}
        {detail.status === "tailored" && !active && (
          <button type="button" className="secondary-button" onClick={onViewResume}>View resume</button>
        )}
        {!["applied", "rejected", "skipped"].includes(detail.status) && (
          <button type="button" className="secondary-button" onClick={() => onAction("applied")}>I applied</button>
        )}
        {["analyzed", "shown", "tailored"].includes(detail.status) && !active && (
          <button type="button" className="secondary-button" onClick={() => onAction("skip")}>Skip</button>
        )}
        <span className="detail-break" aria-hidden="true" />
        <a className="secondary-button" href={detail.url} target="_blank" rel="noreferrer">
          Open posting <ArrowRightIcon size={16} />
        </a>
        {detail.status !== "rejected" && (
          <button type="button" className="secondary-button" onClick={() => onAction("leads")}>Find leads</button>
        )}
      </div>
      {note && <p className="detail-note">{note}</p>}

      {detail.status === "rejected" && detail.rejected_reason && (
        <p className="tip warning detail-tip">
          <span className="tip-icon">
            <AlertIcon size={18} />
          </span>
          <span>
            <strong>Removed.</strong> {detail.rejected_reason}
          </span>
        </p>
      )}

      {detail.notes.length > 0 && (
        <ul className="detail-notes">
          {detail.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}

      <section className="detail-section">
        <h3>Why this match</h3>
        <p className="detail-fit">{detail.field_fit_reason}</p>
        <dl className="detail-facts">
          <div>
            <dt>Seniority</dt>
            <dd className="capitalize">{detail.seniority === "unknown" ? "Not stated" : detail.seniority}</dd>
          </div>
          <div>
            <dt>Years required</dt>
            <dd>{detail.years_required ?? "Not stated"}</dd>
          </div>
          <div>
            <dt>Source</dt>
            <dd>{SOURCE_NAMES[detail.source] ?? detail.source}</dd>
          </div>
        </dl>
        {detail.requirements.length === 0 ? (
          <p className="home-empty">No requirements could be checked. Open the posting to read it.</p>
        ) : (
          <>
            {requirementList("Must have", musts)}
            {requirementList("Nice to have", nices)}
          </>
        )}
      </section>

      <section className="detail-section">
        <h3>Job description</h3>
        {detail.description ? (
          <Description text={detail.description} />
        ) : (
          <p className="home-empty">This source didn't include a description. Open the posting to read it.</p>
        )}
      </section>
    </article>
  );
}

export default function Jobs({ loadJobs, loadJobDetail, onViewResume }: Props) {
  const [jobs, setJobs] = useState<JobRow[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [list, setList] = useState<ListName>("batch");
  const [batch, setBatch] = useState<BatchInfo | null>(null);
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<SortName>("newest");
  const [workplaces, setWorkplaces] = useState<string[]>([]);
  const [employments, setEmployments] = useState<string[]>([]);
  const [closingSoon, setClosingSoon] = useState(false);
  const [juniorDev, setJuniorDev] = useState(false);
  const [summer, setSummer] = useState(false);
  const [selected, setSelected] = useState<string | null>(() => new URLSearchParams(window.location.search).get("job"));
  const [detail, setDetail] = useState<JobDetail | null>(null);
  const [detailFailed, setDetailFailed] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const detailBox = useRef<HTMLDivElement>(null);

  function reload(next = false) {  // the batch first: reading it may start the next one
    loadBatch(next).then((info) => {
      setBatch(info);
      loadJobs().then((loaded) => {
        setJobs(loaded ?? []);
        setFailed(loaded === null);
      });
    });
  }

  useEffect(() => {
    reload();
    let timer = 0;
    const onEvent = () => {  // refresh after any agent or user action
      window.clearTimeout(timer);
      timer = window.setTimeout(reload, 600);
    };
    window.addEventListener("agent-event", onEvent);
    return () => {
      window.removeEventListener("agent-event", onEvent);
      window.clearTimeout(timer);
    };
  }, []);

  async function act(action: Action) {
    if (!selected) return;
    setNote(null);
    const result = await runAction(selected, action);
    setNote(result.message);
    reload();
    if (result.ok && action !== "tailor" && action !== "leads") {
      loadJobDetail(selected).then((loaded) => loaded && setDetail(loaded));
    }
  }

  useEffect(() => {
    if (!selected) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    setDetailFailed(false);
    loadJobDetail(selected).then((loaded) => {
      if (!cancelled) {
        setDetail(loaded);
        setDetailFailed(loaded === null);
        detailBox.current?.scrollTo({ top: 0 });
      }
    });
    return () => {
      cancelled = true;
    };
  }, [selected]);

  const pool = useMemo(
    () => (jobs ?? []).filter((job) => (!juniorDev || job.junior_dev) && (!summer || job.term?.startsWith("Summer"))),
    [jobs, juniorDev, summer],
  );

  const inBatch = (job: JobRow) => batch !== null && batch.number > 0 && job.batch === batch.number;
  const counts = useMemo(() => {
    const result: Record<ListName, number> = {
      active: 0, batch: 0, waiting: 0, tailored: 0, applied: 0, skipped: 0, removed: 0,
    };
    for (const job of pool) {
      if (job.active) result.active += 1;
      if (inBatch(job)) result.batch += 1;
      const found = LISTS.find((entry) => entry.statuses.includes(job.status));
      if (found) {
        result[found.name] += 1;
      }
    }
    return result;
  }, [pool, batch]);

  const inList = pool.filter((job) =>
    list === "active" ? job.active !== null
      : list === "batch" ? inBatch(job)
      : LISTS.find((entry) => entry.name === list)!.statuses.includes(job.status),
  );
  const employmentOptions = Array.from(new Set(inList.map((job) => job.employment).filter(Boolean))) as string[];

  const words = search.trim().toLowerCase();
  const shown = inList
    .filter((job) => !words || `${job.title} ${job.company} ${job.location}`.toLowerCase().includes(words))
    .filter((job) => workplaces.length === 0 || (job.workplace !== null && workplaces.includes(job.workplace)))
    .filter((job) => employments.length === 0 || (job.employment !== null && employments.includes(job.employment)))
    .filter((job) => !closingSoon || (job.closes_on !== null && daysFromToday(job.closes_on) <= CLOSING_SOON_DAYS))
    .sort((first, second) => {
      if (list === "batch" && isDone(first) !== isDone(second)) return isDone(first) ? 1 : -1; // open ones on top
      if (sort === "closing") {
        return (first.closes_on ?? "9999").localeCompare(second.closes_on ?? "9999");
      }
      if (sort === "newest") {
        const newer = (second.posted_at ?? "").slice(0, 10).localeCompare((first.posted_at ?? "").slice(0, 10));
        if (newer !== 0) return newer;
      }
      return (second.match ?? -1) - (first.match ?? -1);
    });

  function toggle(values: string[], value: string, set: (next: string[]) => void) {
    set(values.includes(value) ? values.filter((item) => item !== value) : [...values, value]);
  }

  const filtersOn = workplaces.length > 0 || employments.length > 0 || closingSoon || juniorDev || summer || words.length > 0;

  return (
    <div className={selected ? "jobs-page has-detail" : "jobs-page"}>
      <div className="jobs-column">
        <header className="jobs-head">
          <h1 className="page-title">Jobs</h1>
          <p className="page-lede">Every job Remui has read for you, with why it matches.</p>
        </header>

        <div className="list-tabs" role="tablist" aria-label="Job lists">
          {LISTS.map((entry) => (
            <button
              key={entry.name}
              type="button"
              role="tab"
              aria-selected={list === entry.name}
              className={`list-tab${entry.name === "batch" ? " batch" : ""}${list === entry.name ? " active" : ""}`}
              onClick={() => {
                setList(entry.name);
                setEmployments([]);
              }}
            >
              {entry.label}
              <span className="list-count">
                {!jobs ? "-" : entry.name === "batch" && batch ? `${batch.done}/${batch.total}`
                  : <CountUp value={counts[entry.name]} />}
              </span>
            </button>
          ))}
        </div>

        <div className="jobs-tools">
          <label className="jobs-search">
            <SearchIcon size={16} />
            <input
              value={search}
              placeholder="Search title, company or city"
              aria-label="Search jobs"
              onChange={(event) => setSearch(event.target.value)}
            />
          </label>
          <select
            className="jobs-sort"
            value={sort}
            aria-label="Sort jobs"
            onChange={(event) => setSort(event.target.value as SortName)}
          >
            <option value="newest">Newest</option>
            <option value="match">Best match</option>
            <option value="closing">Closing soonest</option>
          </select>
        </div>

        <div className="filter-chips">
          {WORKPLACES.map((value) => (
            <button
              key={value}
              type="button"
              className={workplaces.includes(value) ? "filter-chip on" : "filter-chip"}
              aria-pressed={workplaces.includes(value)}
              onClick={() => toggle(workplaces, value, setWorkplaces)}
            >
              {value}
            </button>
          ))}
          {employmentOptions.map((value) => (
            <button
              key={value}
              type="button"
              className={employments.includes(value) ? "filter-chip on" : "filter-chip"}
              aria-pressed={employments.includes(value)}
              onClick={() => toggle(employments, value, setEmployments)}
            >
              {value}
            </button>
          ))}
          <button
            type="button"
            className={closingSoon ? "filter-chip on" : "filter-chip"}
            aria-pressed={closingSoon}
            onClick={() => setClosingSoon(!closingSoon)}
          >
            Closing soon
          </button>
          <button
            type="button"
            className={juniorDev ? "filter-chip on" : "filter-chip"}
            aria-pressed={juniorDev}
            onClick={() => setJuniorDev(!juniorDev)}
          >
            Jnr dev roles
          </button>
          <button
            type="button"
            className={summer ? "filter-chip on" : "filter-chip"}
            aria-pressed={summer}
            onClick={() => setSummer(!summer)}
          >
            Summer roles
          </button>
        </div>

        {failed && (
          <p className="tip warning">
            <span>Couldn't load your jobs. Make sure the Remui server is running, then reload the page.</span>
          </p>
        )}

        {jobs && (
          <p className="jobs-result">
            {shown.length} {shown.length === 1 ? "job" : "jobs"}
            {filtersOn && (
              <button
                type="button"
                className="text-button"
                onClick={() => {
                  setSearch("");
                  setWorkplaces([]);
                  setEmployments([]);
                  setClosingSoon(false);
                  setJuniorDev(false);
                  setSummer(false);
                }}
              >
                Clear filters
              </button>
            )}
          </p>
        )}

        {list === "batch" && batch && (
          <div className="batch-bar" data-agent-target="batch">
            {batch.number === 0 ? (
              <span>No batch yet. Send /run in Telegram, or wait for jobs to be checked.</span>
            ) : (
              <>
                <span>
                  <strong>Batch {batch.number}</strong> · {batch.done} of {batch.total} done
                  <span className="batch-hint"> · the same 10 go to Telegram one card at a time</span>
                </span>
                <span className="batch-meter" aria-hidden="true">
                  <span style={{ width: `${batch.total ? (100 * batch.done) / batch.total : 0}%` }} />
                </span>
              </>
            )}
            {batch.goal_met && batch.done === batch.total && (
              <button type="button" className="batch-next" onClick={() => reload(true)}>
                Goal reached. Show next 10 anyway
              </button>
            )}
          </div>
        )}

        <div className="job-cards">
          {shown.map((job) => (
            <JobCard key={job.key} job={job} selected={selected === job.key} onSelect={() => setSelected(job.key)}
                     dimmed={list === "batch" && isDone(job)} />
          ))}
          {jobs && shown.length === 0 && (
            <p className="home-empty">
              {inList.length === 0 ? "Nothing in this list yet." : "No jobs match these filters."}
            </p>
          )}
        </div>
      </div>

      <div className="detail-column" ref={detailBox}>
        {detail ? (
          <DetailPane
            detail={detail}
            active={jobs?.find((job) => job.key === detail.key)?.active ?? null}
            onClose={() => setSelected(null)}
            onAction={act}
            onViewResume={() => onViewResume(detail.key)}
            note={note}
          />
        ) : (
          <div className="detail-empty">
            {detailFailed ? (
              <p>Couldn't load this job. It may have been cleared after 30 days.</p>
            ) : selected ? (
              <p>Loading the job...</p>
            ) : (
              <>
                <strong>Pick a job</strong>
                <p>Its match, the evidence behind it and the full description open here.</p>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
