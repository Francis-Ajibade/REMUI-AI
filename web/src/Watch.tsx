import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { AGENT_LOOKS, type AgentEvent } from "./GhostLayer";
import { AGENTS, EMPTY, advance, type AgentCard, type Graph, type Packet } from "./flow";
import { BriefcaseIcon, PenIcon, SearchIcon, ShieldIcon, TargetIcon, UserIcon } from "./icons";

const API_URL = "http://127.0.0.1:8000";

/** Fixed places on the canvas (viewBox 1000 x 600). The map never grows; nodes change state in place. */
const SPOT: Record<string, { x: number; y: number }> = {
  manager: { x: 500, y: 78 },
  researcher: { x: 170, y: 232 },
  writer: { x: 500, y: 268 },
  verifier: { x: 830, y: 232 },
  reviewer: { x: 730, y: 446 },
  you: { x: 270, y: 446 },
};

const ROLE: Record<string, string> = {
  manager: "Plans, hands off, keeps the best round",
  researcher: "Searches and reads the company",
  writer: "Writes the resume from your facts",
  verifier: "Checks every line against your facts",
  reviewer: "Judges it like a hiring manager",
  you: "Answers questions beside the resume",
};

const ICON: Record<string, ReactNode> = {
  manager: <BriefcaseIcon size={22} />,
  researcher: <SearchIcon size={22} />,
  writer: <PenIcon size={22} />,
  verifier: <ShieldIcon size={22} />,
  reviewer: <TargetIcon size={22} />,
  you: <UserIcon size={22} />,
};

/** The routes data can take. Drawn faintly always; lit when a packet runs along them. */
const EDGES: [string, string][] = [
  ["manager", "researcher"], ["manager", "writer"], ["researcher", "writer"], ["writer", "verifier"],
  ["verifier", "reviewer"], ["reviewer", "manager"], ["manager", "you"], ["you", "writer"],
];

function curve(from: string, to: string): string {
  const a = SPOT[from];
  const b = SPOT[to];
  const mx = (a.x + b.x) / 2;
  const my = (a.y + b.y) / 2;
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const length = Math.hypot(dx, dy) || 1;
  const bend = 0.18 * length;
  return `M ${a.x} ${a.y} Q ${mx - (dy / length) * bend} ${my + (dx / length) * bend} ${b.x} ${b.y}`;
}

const STEPS: [string, string][] = [["research", "Research"], ["write", "Write"], ["check", "Check"],
  ["review", "Review"], ["questions", "Your answers"], ["patch", "Patch"], ["done", "Done"]];

function host(url: string): string {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; }
}

function clock(at: string): string {
  return new Date(at.replace(" ", "T") + "Z").toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

type Note = { kind: string; note: string };

/** The hover card: what this agent received and produced, read from real event details. */
function Details({ agent, card }: { agent: string; card: AgentCard }) {
  const d = (card.result?.detail ?? {}) as Record<string, unknown>;
  const steps = card.steps.filter((s) => !s.detail?.live);
  const lines = card.steps.filter((s) => s.detail?.live).length;
  const rows: ReactNode[] = [];
  if (steps.length) {
    rows.push(<div key="steps" className="cr-card-block"><span className="cr-card-label">Live steps</span>
      <ul>{steps.slice(-6).map((s) => <li key={s.id}>{s.detail?.url ? <>Reading {host(String(s.detail.url))}</> : s.message}</li>)}</ul></div>);
  }
  if (lines && card.phase === "working") rows.push(<p key="lines" className="cr-card-stat">{lines} lines written so far</p>);
  if (Array.isArray(d.facts)) {
    rows.push(<div key="facts" className="cr-card-block"><span className="cr-card-label">{(d.facts as unknown[]).length} facts found</span>
      <ul>{(d.facts as { fact: string; source_url: string }[]).map((f) => <li key={f.fact}>{f.fact} <em>{host(f.source_url)}</em></li>)}</ul></div>);
  }
  if (agent === "writer" && typeof d.lines === "number") {
    rows.push(<p key="w" className="cr-card-stat">Draft {String(d.round)}: {d.lines} lines, {(d.entries as unknown[]).length} entries</p>);
    if (d.summary) rows.push(<p key="ws" className="cr-card-quote">{String(d.summary)}</p>);
  }
  if (Array.isArray(d.problems)) {
    const problems = d.problems as Note[];
    rows.push(problems.length ? <div key="p" className="cr-card-block"><span className="cr-card-label">{problems.length} problems</span>
      <ul>{problems.map((p, i) => <li key={i}><b>{p.kind.replace(/_/g, " ")}</b> {p.note}</li>)}</ul></div>
      : <p key="p" className="cr-card-stat">No problems{d.trimmed ? `, ${d.trimmed} lines trimmed to fit` : ""}</p>);
  }
  if (Array.isArray(d.notes)) {
    const pct = Number(d.keyword_total) ? Math.round((100 * Number(d.keyword_hits)) / Number(d.keyword_total)) : null;
    rows.push(<p key="r" className="cr-card-stat">Gemini {String(d.score)}/10{pct !== null ? ` · ${pct}% keywords` : ""}</p>);
    rows.push(<ul key="rn">{(d.notes as Note[]).map((n, i) => <li key={i}><b>{n.kind.replace(/_/g, " ")}</b> {n.note}</li>)}</ul>);
  }
  if (Array.isArray(d.questions)) {
    rows.push(<div key="q" className="cr-card-block"><span className="cr-card-label">Questions for you</span>
      <ul>{(d.questions as string[]).map((q) => <li key={q}>{q}</li>)}</ul></div>);
  }
  if (Array.isArray(d.answers)) {
    const answers = d.answers as { ask: string; reply: string }[];
    rows.push(answers.length ? <ul key="a">{answers.map((a) => <li key={a.ask}>{a.ask} <b>{a.reply}</b></li>)}</ul>
      : <p key="a" className="cr-card-stat">Skipped the questions</p>);
  }
  return (
    <div className="cr-agent-card" onClick={(e) => e.stopPropagation()}>
      <div className="cr-agent-card-head">
        <b>{AGENT_LOOKS[agent].name}</b>
        <span>{ROLE[agent]}</span>
      </div>
      <p className="cr-card-now">{card.now || "Not started yet"}</p>
      {rows}
      {card.tasks > 1 ? <p className="cr-card-foot">Handed work {card.tasks} times this run</p> : null}
    </div>
  );
}

export function Watch() {
  const [graph, setGraph] = useState<Graph>(EMPTY);
  const [log, setLog] = useState<AgentEvent[]>([]);
  const [pinned, setPinned] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [playing, setPlaying] = useState<Packet[]>([]);
  const [, tick] = useState(0);
  const seen = useRef(new Set<number>());

  useEffect(() => {
    fetch(API_URL + "/runs/latest")
      .then((r) => (r.ok ? r.json() : null))
      .then((latest) => {
        if (!latest?.run) return;
        let g = EMPTY;
        for (const event of latest.events as AgentEvent[]) g = advance(g, event);
        for (const p of g.packets) seen.current.add(p.id); // packets already delivered don't replay on join
        setGraph({ ...g, packets: [] });
        setLog((latest.events as AgentEvent[]).slice(-40).reverse());
      })
      .catch((error) => console.error("watch snapshot failed:", error));
    const onEvent = (raw: Event) => {
      const event = (raw as CustomEvent<AgentEvent>).detail;
      setGraph((old) => advance(old, event));
      setLog((old) => [event, ...old].slice(0, 60));
    };
    window.addEventListener("agent-event", onEvent);
    const timer = window.setInterval(() => tick((n) => n + 1), 1000);
    return () => {
      window.removeEventListener("agent-event", onEvent);
      window.clearInterval(timer);
    };
  }, []);

  useEffect(() => {  // play each new packet once
    const fresh = graph.packets.filter((p) => !seen.current.has(p.id));
    if (!fresh.length) return;
    fresh.forEach((p) => seen.current.add(p.id));
    setPlaying((old) => [...old, ...fresh]);
    const ids = new Set(fresh.map((p) => p.id));
    window.setTimeout(() => setPlaying((old) => old.filter((p) => !ids.has(p.id))), 2400);
  }, [graph.packets]);

  const open = pinned ?? hover;
  const stageIndex = STEPS.findIndex(([id]) => id === graph.stage);
  const lit = new Set(playing.map((p) => `${p.from}>${p.to}`));

  return (
    <div className="watch watch-graph-page">
      <header className="watch-head">
        <h1>Watch</h1>
        <p className="watch-sub">{graph.root ? graph.root.message : "Nothing has run yet. Tap Tailor on a job, or send /run."}</p>
      </header>

      <div className="cr-steps-bar">
        {STEPS.map(([id, label], i) => (
          <span key={id} className={`cr-step${i < stageIndex ? " past" : i === stageIndex ? " now" : ""}`}>
            <span className="cr-step-dot" />{label}
          </span>
        ))}
      </div>

      <div className="cr-control-room">
        <section className="cr-graph" onClick={() => setPinned(null)}>
          <svg className="cr-graph-edges" viewBox="0 0 1000 600" preserveAspectRatio="none">
            <defs>
              <filter id="glow" x="-50%" y="-50%" width="200%" height="200%">
                <feGaussianBlur stdDeviation="4" result="blur" />
                <feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>
              </filter>
            </defs>
            {EDGES.map(([a, b]) => (
              <path key={`${a}-${b}`} d={curve(a, b)}
                    className={`cr-edge${lit.has(`${a}>${b}`) ? " lit" : ""}`}
                    style={{ ["--edge" as string]: AGENT_LOOKS[b].color }} />
            ))}
            {playing.map((p) => (
              <g key={p.id} filter="url(#glow)">
                <circle r="7" fill={AGENT_LOOKS[p.to]?.color ?? "#fff"}>
                  <animateMotion dur="1.4s" fill="freeze" path={curve(p.from, p.to)} keyPoints="0;1" keyTimes="0;1"
                                 calcMode="spline" keySplines="0.22 1 0.36 1" />
                </circle>
              </g>
            ))}
          </svg>

          {playing.map((p) => {
            const a = SPOT[p.from];
            const b = SPOT[p.to];
            return (
              <span key={`l${p.id}`} className="cr-packet-label"
                    style={{ left: `${(a.x + b.x) / 20}%`, top: `${(a.y + b.y) / 12}%`,
                             ["--edge" as string]: AGENT_LOOKS[p.to]?.color }}>
                {p.label}
              </span>
            );
          })}

          {AGENTS.map((agent) => {
            const card = graph.agents[agent];
            const look = AGENT_LOOKS[agent];
            const timed = card.phase === "working" && card.since && agent !== "manager"; // the Manager works all run
            const seconds = timed ? Math.max(0, Math.floor((Date.now() - card.since) / 1000)) : 0;
            const spot = SPOT[agent];
            return (
              <div key={agent} className={`cr-agent-node phase-${card.phase}${open === agent ? " open" : ""}`}
                   style={{ left: `${spot.x / 10}%`, top: `${spot.y / 6}%`, ["--ghost" as string]: look.color }}
                   onMouseEnter={() => setHover(agent)} onMouseLeave={() => setHover(null)}
                   onClick={(e) => { e.stopPropagation(); setPinned(pinned === agent ? null : agent); }}>
                <div className="cr-orb" data-agent-home={agent}>
                  <span className="cr-orb-ring" />
                  <span className="cr-orb-icon">{ICON[agent]}</span>
                  {card.phase === "done" ? <span className="cr-orb-badge">✓</span> : null}
                  {card.phase === "waiting" ? <span className="cr-orb-badge wait">⏳</span> : null}
                </div>
                <span className="cr-agent-name">{look.name}</span>
                <span className="cr-agent-now">
                  {card.phase === "idle" ? ROLE[agent] : card.now}
                  {seconds >= 3 ? ` · ${seconds}s` : ""}
                </span>
                {open === agent ? <Details agent={agent} card={card} /> : null}
              </div>
            );
          })}

          {graph.finished?.key ? (
            <a className="cr-graph-done" href={`/resume?job=${graph.finished.key}`}>Resume ready · open it</a>
          ) : null}
        </section>

        <aside className="cr-terminal" aria-label="Live log">
          <div className="cr-terminal-bar"><span className="dot r" /><span className="dot y" /><span className="dot g" />
            <span className="cr-terminal-title">Live stream</span>
            {graph.root && !graph.finished ? <span className="cr-terminal-live">● live</span> : null}
          </div>
          <ul>
            {log.map((event) => (
              <li key={event.id}>
                <span className="cr-t-time">{clock(event.at)}</span>
                <span className="cr-t-agent" style={{ color: AGENT_LOOKS[event.agent]?.color }}>
                  {AGENT_LOOKS[event.agent]?.name ?? event.agent}
                </span>
                <span className="cr-t-msg">{event.message}</span>
              </li>
            ))}
            {log.length === 0 ? <li className="cr-t-empty">Events stream here as agents act.</li> : null}
          </ul>
        </aside>
      </div>
      <p className="cr-graph-hint">Hover an agent to see what it received and produced. Click to pin.</p>
    </div>
  );
}
