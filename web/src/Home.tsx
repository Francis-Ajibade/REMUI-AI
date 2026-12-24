import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import CountUp from "./CountUp";
import { Columns, Meter, Pipeline, RankedBars } from "./Charts";
import type { BarRow, Bucket, PipelineStep } from "./Charts";
import type { Activity, Applications, JobRow, LastCheck } from "./types";
import { ArrowRightIcon, BriefcaseIcon, HomeIcon, SettingsIcon, UserIcon, PlayIcon, FileIcon, PenIcon, TargetIcon, BuildingIcon, SendIcon, RocketIcon } from "./icons";
import { WaitingCards } from "./Questions";

export type AppPage = "home" | "jobs" | "resume" | "applications" | "outreach" | "startups" | "demand" | "companies" | "watch" | "settings";

type ShellProps = {
  active: AppPage;
  onNavigate: (page: AppPage) => void;
  children: ReactNode;
};

function UserMenu({ onNavigate }: { onNavigate: (page: AppPage) => void }) {
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    function close(event: MouseEvent) {
      if (menu.current && !menu.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    function escape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  return (
    <div className="user-menu" ref={menu}>
      {open && (
        <div className="user-popover" role="menu">
          <div className="user-popover-head">
            <strong>Your profile</strong>
            <span>Preferences that guide your job search</span>
          </div>
          <button
            type="button"
            role="menuitem"
            className="user-popover-item"
            onClick={() => {
              setOpen(false);
              onNavigate("settings");
            }}
          >
            <SettingsIcon size={18} /> Settings
          </button>
        </div>
      )}
      <button
        type="button"
        className={open ? "user-button open" : "user-button"}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="Open your profile menu"
        onClick={() => setOpen(!open)}
      >
        <span className="user-avatar">
          <UserIcon size={18} />
        </span>
        <span className="user-button-text">Your profile</span>
      </button>
    </div>
  );
}

export function AppShell({ active, onNavigate, children }: ShellProps) {
  const item = (page: AppPage, label: string, icon: ReactNode) => (
    <button
      type="button"
      className={active === page ? "side-link active" : "side-link"}
      aria-current={active === page ? "page" : undefined}
      onClick={() => onNavigate(page)}
    >
      {icon}
      {label}
    </button>
  );

  return (
    <div className="app-layout">
      <aside className="sidebar">
        <button type="button" className="wordmark wordmark-button" onClick={() => onNavigate("home")}>
          Remui <span>AI</span>
        </button>
        <nav className="side-nav" aria-label="Main">
          {item("home", "Overview", <HomeIcon size={18} />)}
          {item("jobs", "Jobs", <BriefcaseIcon size={18} />)}
          {item("resume", "Resume", <PenIcon size={18} />)}
          {item("applications", "Applications", <FileIcon size={18} />)}
          {item("outreach", "Outreach", <SendIcon size={18} />)}
          {item("startups", "Startups", <RocketIcon size={18} />)}
          {item("demand", "Skill demand", <TargetIcon size={18} />)}
          {item("companies", "Companies", <BuildingIcon size={18} />)}
          {item("watch", "Watch", <PlayIcon size={18} />)}
        </nav>
        <UserMenu onNavigate={onNavigate} />
      </aside>
      <main className="app-main">{children}</main>
    </div>
  );
}

type HomeProps = {
  onNavigate: (page: AppPage) => void;
  loadJobs: () => Promise<JobRow[] | null>;
  loadApplications: () => Promise<Applications | null>;
  loadActivity: () => Promise<Activity | null>;
};

const AGENT_NAMES: Record<string, string> = {
  manager: "Manager",
  fetcher: "Fetcher",
  analyzer: "Analyzer",
  verifier: "Verifier",
  writer: "Writer",
  reviewer: "Reviewer",
  coach: "Coach",
  tracker: "Tracker",
  you: "You",
};

function fromUtc(value: string) {
  return new Date(value.replace(" ", "T") + "Z");
}

function timeLabel(value: string) {
  const when = fromUtc(value);
  const today = new Date();
  const sameDay = when.toDateString() === today.toDateString();
  const time = when.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  return sameDay ? time : `${when.toLocaleDateString(undefined, { month: "short", day: "numeric" })}, ${time}`;
}

function dateLabel(value: string) {
  return fromUtc(value).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

const SOURCE_GROUPS: Record<string, string> = {
  greenhouse: "Company boards",
  lever: "Company boards",
  ashby: "Company boards",
  jsearch: "Google for Jobs",
  indeed: "Indeed",
  linkedin: "LinkedIn",
  glassdoor: "Glassdoor",
  manual: "Sent by you",
};

const TOP_REASONS = 5;

function countBy(values: string[]): BarRow[] {
  const counts = new Map<string, number>();
  for (const value of values) {
    counts.set(value, (counts.get(value) ?? 0) + 1);
  }
  return [...counts.entries()].map(([label, value]) => ({ label, value })).sort((a, b) => b.value - a.value);
}

function reasonName(reason: string) {
  if (reason.startsWith("closed on")) {
    return "Closed";
  }
  return reason.split(":")[0];
}

function withOther(rows: BarRow[], keep: number): BarRow[] {
  if (rows.length <= keep + 1) {
    return rows;
  }
  const rest = rows.slice(keep).reduce((sum, row) => sum + row.value, 0);
  return [...rows.slice(0, keep), { label: "Other", value: rest }];
}

function checkLine(check: LastCheck): { text: string; tone: string } {
  if (check.status === "running") {
    return { text: `Check running since ${timeLabel(check.started_at)} · ${check.stage ?? "working"}`, tone: "running" };
  }
  if (check.status === "failed") {
    return { text: `Last check stopped ${timeLabel(check.finished_at ?? check.started_at)} · send /run to retry`, tone: "failed" };
  }
  return { text: `Last check ${timeLabel(check.finished_at ?? check.started_at)} · completed`, tone: "ok" };
}

export function HomePage({ onNavigate, loadJobs, loadApplications, loadActivity }: HomeProps) {
  const [jobs, setJobs] = useState<JobRow[] | null>(null);
  const [tracker, setTracker] = useState<Applications | null>(null);
  const [activity, setActivity] = useState<Activity | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    Promise.all([loadJobs(), loadApplications(), loadActivity()]).then(([loadedJobs, loadedTracker, loaded]) => {
      if (cancelled) {
        return;
      }
      setJobs(loadedJobs);
      setTracker(loadedTracker);
      setActivity(loaded);
      setFailed(loadedJobs === null || loadedTracker === null || loaded === null);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const all = jobs ?? [];
  const waitingJobs = all.filter((job) => job.status === "analyzed");
  const waiting = jobs ? waitingJobs.length : null;
  const sent = jobs ? all.filter((job) => job.status === "shown").length : null;
  const check = activity?.last_check ?? null;
  const line = check ? checkLine(check) : null;

  const steps: PipelineStep[] = check
    ? [
        { label: "Fetched", value: check.counts.fetched ?? 0 },
        { label: "Kept by filters", value: check.counts.kept ?? 0 },
        { label: "New", value: check.counts.new ?? 0 },
        { label: "Removed", value: check.counts.rejected ?? 0, tone: "removed" },
        { label: "Ranked", value: check.counts.ranked ?? 0 },
      ]
    : [];

  const buckets: Bucket[] = Array.from({ length: 10 }, (_, index) => ({
    label: index === 9 ? "90-100% match" : `${index * 10}-${index * 10 + 9}% match`,
    short: `${index * 10}%`,
    value: waitingJobs.filter((job) => job.match !== null && Math.min(9, Math.floor(job.match / 10)) === index).length,
    emphasis: index >= 5,
  }));
  const unknown = waitingJobs.filter((job) => job.match === null).length;
  const sources = countBy(all.map((job) => SOURCE_GROUPS[job.source] ?? job.source));
  const removed = all.filter((job) => job.status === "rejected" && job.rejected_reason);
  const reasons = withOther(countBy(removed.map((job) => reasonName(job.rejected_reason!))), TOP_REASONS);
  const goal = tracker?.daily_goal ?? 0;

  return (
    <div className="board">
      <header className="board-head">
        <div>
          <h1 className="board-title">Overview</h1>
          {line && (
            <span className={`check-line ${line.tone}`}>
              <span className="check-dot" /> {line.text}
            </span>
          )}
        </div>
        <div className="board-head-actions">
          <button type="button" className="profile-chip" onClick={() => onNavigate("settings")}>
            <span className="profile-chip-dot" /> Search profile active
          </button>
          <button type="button" className="secondary-button compact" onClick={() => onNavigate("jobs")}>
            Explore jobs <ArrowRightIcon size={16} />
          </button>
        </div>
      </header>

      {failed && (
        <p className="tip warning">
          <span>Couldn't load everything. Make sure the Remui server is running, then reload the page.</span>
        </p>
      )}

      <WaitingCards />

      <div className="board-row wide">
        <section className="pane pipeline-pane">
          <h2 className="pane-title">Last check</h2>
          {check && check.status !== "running" ? (
            <>
              <Pipeline steps={steps} />
              <p className="pipeline-foot">
                {(check.counts.fetched ?? 0) - (check.counts.kept ?? 0) > 0 && (
                  <span>
                    <strong>{((check.counts.fetched ?? 0) - (check.counts.kept ?? 0)).toLocaleString()}</strong> left out
                    by your filters
                  </span>
                )}
                {(check.counts.kept ?? 0) - (check.counts.unique ?? 0) > 0 && (
                  <span>
                    <strong>{((check.counts.kept ?? 0) - (check.counts.unique ?? 0)).toLocaleString()}</strong> duplicates
                    across sites
                  </span>
                )}
                {(check.counts.unique ?? 0) - (check.counts.new ?? 0) > 0 && (
                  <span>
                    <strong>{((check.counts.unique ?? 0) - (check.counts.new ?? 0)).toLocaleString()}</strong> already
                    seen before
                  </span>
                )}
                {(check.counts.failed ?? 0) > 0 && (
                  <span className="failed">
                    <strong>{check.counts.failed}</strong> couldn't be read, retried next check
                  </span>
                )}
              </p>
            </>
          ) : (
            <p className="home-empty">
              {check ? "A check is running. The pipeline fills in when it finishes." : "No checks yet. Send /run in Telegram."}
            </p>
          )}
        </section>

        <section className="pane today-pane">
          <h2 className="pane-title">Today</h2>
          <div className="today-main">
            <strong className="today-number">
              {tracker ? <CountUp value={tracker.applied_today} /> : "-"}
              <span> of {goal || "-"}</span>
            </strong>
            <span className="pane-note">applications toward your daily goal</span>
          </div>
          <Meter value={tracker?.applied_today ?? 0} limit={goal} />
          <dl className="today-facts">
            <div>
              <dt>Waiting to send</dt>
              <dd>{waiting === null ? "-" : <CountUp value={waiting} />}</dd>
            </div>
            <div>
              <dt>Sent to Telegram</dt>
              <dd>{sent === null ? "-" : <CountUp value={sent} />}</dd>
            </div>
          </dl>
        </section>
      </div>

      <div className="board-row thirds">
        <section className="pane">
          <h2 className="pane-title">Match spread</h2>
          <p className="pane-note">
            {waitingJobs.length} waiting jobs by match
            {unknown > 0 && `, ${unknown} unknown`}
          </p>
          <div className="chart-legend" aria-hidden="true">
            <span>
              <i className="key emphasis" /> Relevant, 50% and up
            </span>
            <span>
              <i className="key" /> Below 50%
            </span>
          </div>
          {jobs && <Columns buckets={buckets} unit="job" />}
        </section>

        <section className="pane">
          <h2 className="pane-title">Where jobs come from</h2>
          <p className="pane-note">All {all.length} jobs Remui has read</p>
          {jobs && <RankedBars rows={sources} total={all.length} />}
        </section>

        <section className="pane">
          <h2 className="pane-title">Why jobs were removed</h2>
          <p className="pane-note">{removed.length} removed, checked against the posting</p>
          {jobs && reasons.length > 0 ? (
            <RankedBars rows={reasons} total={removed.length} />
          ) : (
            <p className="home-empty">Nothing removed yet.</p>
          )}
        </section>
      </div>

      <div className="board-row wide">
        <section className="pane">
          <h2 className="pane-title">Recent activity</h2>
          {activity && activity.events.length > 0 ? (
            <ol className="activity-log">
              {activity.events.map((event, index) => (
                <li key={index} className={event.type === "failed" ? "activity failed" : "activity"}>
                  <span className={`agent-label agent-${event.agent}`}>{AGENT_NAMES[event.agent] ?? event.agent}</span>
                  <span className="activity-message">{event.message}</span>
                  <time className="activity-time">{timeLabel(event.at)}</time>
                </li>
              ))}
            </ol>
          ) : (
            <p className="home-empty">Nothing yet. Activity appears here as soon as a check runs.</p>
          )}
        </section>

        <section className="pane">
          <h2 className="pane-title">Applications</h2>
          {tracker && tracker.items.length > 0 ? (
            <ul className="job-list">
              {tracker.items.map((item) => (
                <li key={item.url + item.title} className="job-row">
                  <div className="job-row-main">
                    <a href={item.url} target="_blank" rel="noreferrer" className="job-row-title">
                      {item.title}
                    </a>
                    <span className="job-row-meta">
                      {item.company}
                      {item.applied_at && ` · Applied ${dateLabel(item.applied_at)}`}
                    </span>
                  </div>
                  <span className="stage-chip">{item.stage}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="home-empty">Tap I applied on a card in Telegram and the job shows up here.</p>
          )}
          <p className="pane-foot">
            Send <code>/run</code> to the Remui bot to check now.
          </p>
        </section>
      </div>
    </div>
  );
}
