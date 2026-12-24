import { useEffect, useRef, useState } from "react";
import { API_URL } from "./config";
import { EFFECT_MS, StageEffect, type StageMoment } from "./StageEffect";

const MAX_PDF_MB = 5;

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

function StatusPill({ row, onStage }: {
  row: ApplicationRow;
  onStage: (stage: string, from: DOMRect) => Promise<boolean>;
}) {
  const [saved, setSaved] = useState(false);

  async function change(stage: string, from: DOMRect) {
    if (await onStage(stage, from)) {
      setSaved(true);
      window.setTimeout(() => setSaved(false), 1200);
    }
  }

  return (
    <label className={`stage-select st-${row.stage}${saved ? " saved" : ""}`}>
      <span className="visually-hidden">Status for {row.title} at {row.company}</span>
      <select value={row.stage} onChange={(e) => change(e.target.value, e.currentTarget.getBoundingClientRect())}>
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
  const [notice, setNotice] = useState<string | null>(null);
  const [replacing, setReplacing] = useState<string | null>(null);
  const [stamps, setStamps] = useState<Record<string, number>>({});
  const [moment, setMoment] = useState<StageMoment | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  const target = useRef<string | null>(null);

  function choose(key: string) {
    target.current = key;
    picker.current?.click();
  }

  async function replace(file: File | undefined) {
    const key = target.current;
    if (!file || !key) return;
    if (file.size > MAX_PDF_MB * 1_000_000 || !file.name.toLowerCase().endsWith(".pdf")) {
      setNotice(null);
      setTip(`Pick a PDF under ${MAX_PDF_MB} MB.`);
      return;
    }
    setReplacing(key);
    const form = new FormData();
    form.append("file", file);
    const response = await fetch(`${API_URL}/jobs/${key}/resume`, { method: "POST", body: form }).catch(() => null);
    const result = response?.ok ? await response.json() : { ok: false, message: "The Remui server didn't answer." };
    setReplacing(null);
    if (!result.ok) { setNotice(null); setTip(result.message); return; }
    setTip(null);
    setNotice(result.message);
    setStamps((current) => ({ ...current, [key]: Date.now() }));
  }

  useEffect(() => {
    fetch(API_URL + "/applications")
      .then((response) => (response.ok ? response.json() : Promise.reject()))
      .then(setData)
      .catch(() => setFailed(true));
  }, []);

  async function setStage(key: string, stage: string, from: DOMRect): Promise<boolean> {
    if (!data) return false;
    const before = data;
    const items = data.items.map((row) => (row.key === key ? { ...row, stage } : row));
    setData({ ...data, items });
    const response = await fetch(`${API_URL}/applications/${key}/stage`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ stage }),
    }).catch(() => null);
    if (response?.ok) {
      setTip(null);
      const row = before.items.find((item) => item.key === key);
      if (row && row.stage !== stage && stage in EFFECT_MS) {
        setMoment({
          id: Date.now(), stage, company: row.company,
          x: from.left + from.width / 2, y: from.top + from.height / 2,
          active: items.filter((item) => item.stage === "applied" || item.stage === "interviewing").length,
        });
      }
      return true;
    }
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
      {notice ? <p className="apps-notice">{notice}</p> : null}
      <input ref={picker} type="file" accept="application/pdf,.pdf" hidden
             onChange={(e) => { replace(e.target.files?.[0]); e.target.value = ""; }} />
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
                    <StatusPill row={row} onStage={(stage, from) => setStage(row.key, stage, from)} />
                  </td>
                  <td className="apps-date">{day(row.applied_at)}</td>
                  <td className="apps-resume">
                    <a className="apps-link" href={`${API_URL}/resume/${row.key}/pdf?t=${stamps[row.key] ?? 0}`}
                       target="_blank" rel="noreferrer">
                      PDF
                    </a>
                    <button type="button" className="apps-replace" disabled={replacing === row.key}
                            onClick={() => choose(row.key)}>
                      {replacing === row.key ? "Uploading" : "Replace"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ) : null}
      {moment && <StageEffect key={moment.id} moment={moment} onDone={() => setMoment(null)} />}
    </div>
  );
}
