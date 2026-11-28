import { useEffect, useState } from "react";

const API_URL = "http://127.0.0.1:8000";

type ApplicationRow = {
  key: string;
  company: string;
  title: string;
  url: string;
  stage: string;
  applied_at: string | null;
};

type Applications = {
  applied_today: number;
  daily_goal: number | null;
  items: ApplicationRow[];
};

const STAGES = [
  { value: "applied", label: "Applied" },
  { value: "interviewing", label: "Interviewing" },
  { value: "offer", label: "Offer 🎉" },
  { value: "rejected", label: "Rejected" },
  { value: "withdrawn", label: "Withdrawn" },
  { value: "archived", label: "Archived" },
];

function day(value: string | null): string {
  if (!value) return "";
  return new Date(value.replace(" ", "T") + "Z").toLocaleDateString([], {
    month: "short",
    day: "numeric",
  });
}

function StatusPill({ row, onStage }: { row: ApplicationRow; onStage: (stage: string) => Promise<boolean> }) {
  const [saved, setSaved] = useState(false);

  async function change(stage: string) {
    if (await onStage(stage)) {
      setSaved(true);
      window.setTimeout(() => setSaved(false), 1200);
    }
  }

  return (
    <label className={`stage-select st-${row.stage}${saved ? " saved" : ""}`}>
      <span className="visually-hidden">Status for {row.title} at {row.company}</span>
      <select value={row.stage} onChange={(e) => change(e.target.value)}>
        {STAGES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
      </select>
      <span className="stage-caret" aria-hidden="true">▼</span>
    </label>
  );
}

export function ApplicationsPage() {
  const [data, setData] = useState<Applications | null>(null);
  const [failed, setFailed] = useState(false);
  const [tip, setTip] = useState<string | null>(null);

  useEffect(() => {
    fetch(API_URL + "/applications")
      .then((response) => (response.ok ? response.json() : Promise.reject()))
      .then(setData)
      .catch(() => setFailed(true));
  }, []);

  async function setStage(key: string, stage: string): Promise<boolean> {
    if (!data) return false;
    const before = data;
    setData({ ...data, items: data.items.map((row) => (row.key === key ? { ...row, stage } : row)) });
    const response = await fetch(`${API_URL}/applications/${key}/stage`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ stage }),
    }).catch(() => null);
    if (response?.ok) { setTip(null); return true; }
    setData(before);  // revert: the change didn't save
    setTip("That change didn't save. Check that the Remui server is running, then try again.");
    return false;
  }

  if (failed) {
    return <p className="watch-sub">The app backend is not running. Start the API, then reload.</p>;
  }
  if (!data) {
    return null;
  }

  return (
    <div className="apps-page">
      <header className="watch-head">
        <h1>Applications</h1>
        <p className="watch-sub">
          {data.items.length === 0
            ? "Nothing here yet. Tap I applied on a job card in Telegram and it lands in this table."
            : `${data.items.length} application${data.items.length === 1 ? "" : "s"} tracked · ` +
              `${data.applied_today} of ${data.daily_goal ?? "?"} applied today`}
        </p>
      </header>
      {tip ? <p className="ws-tip">{tip}</p> : null}
      {data.items.length > 0 ? (
        <section className="card apps-card">
          <table className="apps-table">
            <thead>
              <tr>
                <th>Company</th>
                <th>Role</th>
                <th className="apps-status-head">Status</th>
                <th>Applied</th>
                <th>Resume</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((row) => (
                <tr key={row.key} data-agent-target={`job-${row.key}`}>
                  <td className="apps-company">{row.company}</td>
                  <td>
                    <a className="apps-link" href={row.url} target="_blank" rel="noreferrer">
                      {row.title}
                    </a>
                  </td>
                  <td className="apps-status">
                    <StatusPill row={row} onStage={(stage) => setStage(row.key, stage)} />
                  </td>
                  <td className="apps-date">{day(row.applied_at)}</td>
                  <td>
                    <a className="apps-link" href={`${API_URL}/resume/${row.key}/pdf`} target="_blank" rel="noreferrer">
                      PDF
                    </a>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ) : null}
    </div>
  );
}
