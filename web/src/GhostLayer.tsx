import { useEffect, useRef, useState } from "react";
import { eventTime, kindOf, ownerOf } from "./flow";

const API_URL = "http://127.0.0.1:8000";

export type AgentEvent = {
  id: number;
  at: string;
  agent: string;
  type: string;
  target: string | null;
  message: string;
  fingerprint: string | null;
  detail: Record<string, unknown>;
  key: string | null;
};

export const AGENT_LOOKS: Record<string, { name: string; color: string }> = {
  manager: { name: "Manager", color: "#e0a73a" },
  fetcher: { name: "Fetcher", color: "#8b90a0" },
  analyzer: { name: "Analyzer", color: "#14b8a6" },
  researcher: { name: "Researcher", color: "#2dd4bf" },
  verifier: { name: "Verifier", color: "#4ade80" },
  writer: { name: "Writer", color: "#60a5fa" },
  reviewer: { name: "Reviewer", color: "#c084fc" },
  coach: { name: "Coach", color: "#8b90a0" },
  tracker: { name: "Tracker", color: "#8b90a0" },
  you: { name: "You", color: "#f5c451" },
};

const LEAVE_AFTER_MS = 2600;   // a finished agent lingers this long, then heads back to the dock
const TIMER_FROM_S = 3;        // the working timer shows once a task passes this many seconds

type Pt = { x: number; y: number };

/** One cursor's state, set only by real events. */
type Ghost = {
  agent: string;
  target: string | null;      // data-agent-target it heads for
  aim: string;                // whose element to prefer (on a handoff the Manager aims at the receiver's node)
  label: string;
  mood: "working" | "waiting" | "done" | "failed";
  workingSince: number | null;
  leaveAt: number | null;
  onStage: boolean;
  // flight
  pos: Pt;
  from: Pt;
  c1: Pt;
  c2: Pt;
  flightStart: number;
  flightMs: number;
  flying: boolean;
  lastEnd: Pt | null;
  snap: boolean;              // mid-run join: place without a flight on the next frame
  seed: number;
};

function hash(text: string): number {
  let h = 0;
  for (const c of text) h = (h * 31 + c.charCodeAt(0)) | 0;
  return Math.abs(h);
}

/** The element a cursor works on: the receiver's own element first, then any marked target, then its home node. */
function findTarget(target: string | null, aim: string): Element | null {
  if (target) {
    const own = document.querySelectorAll(`[data-agent-target="${target}"][data-agent="${aim}"]`);
    if (own.length) return own[own.length - 1];
    const shared = document.querySelector(`[data-agent-target="${target}"]:not([data-agent])`);
    if (shared) return shared;
  }
  return document.querySelector(`[data-agent-home="${aim}"]`);
}

/** Where on the element the hand rests: near its right edge, high up, so it never covers the text it works on. */
function anchor(element: Element, fan: number): Pt {
  const r = element.getBoundingClientRect();
  return {
    x: r.left + Math.min(r.width * 0.86, r.width - 14) - fan * 16,
    y: r.top + Math.min(r.height * 0.62, 46) + fan * 26,
  };
}

function dockPoint(index: number): Pt {
  return { x: window.innerWidth - 300 - index * 18, y: window.innerHeight - 40 }; // room for the label to the right
}

function bezier(a: Pt, c1: Pt, c2: Pt, b: Pt, t: number): Pt {
  const u = 1 - t;
  return {
    x: u * u * u * a.x + 3 * u * u * t * c1.x + 3 * u * t * t * c2.x + t * t * t * b.x,
    y: u * u * u * a.y + 3 * u * u * t * c1.y + 3 * u * t * t * c2.y + t * t * t * b.y,
  };
}

/** Ease-out with a small overshoot. */
function easeOutBack(t: number): number {
  const s = 1.15;
  const p = t - 1;
  return 1 + (s + 1) * p * p * p + s * p * p;
}

/** A curved path: control points pushed off the straight line, the bend side fixed per agent. */
function plan(ghost: Ghost, end: Pt, now: number) {
  const from = { ...ghost.pos };
  const dx = end.x - from.x;
  const dy = end.y - from.y;
  const distance = Math.hypot(dx, dy) || 1;
  const bend = (25 + (ghost.seed % 21)) * (ghost.seed % 2 ? 1 : -1) * Math.min(1, distance / 260);
  const nx = -dy / distance;
  const ny = dx / distance;
  ghost.from = from;
  ghost.c1 = { x: from.x + dx * 0.3 + nx * bend, y: from.y + dy * 0.3 + ny * bend };
  ghost.c2 = { x: from.x + dx * 0.72 + nx * bend * 0.6, y: from.y + dy * 0.72 + ny * bend * 0.6 };
  ghost.flightStart = now;
  ghost.flightMs = Math.max(420, Math.min(1500, 320 + distance * 0.75));  // longer trips take longer
  ghost.flying = true;
  ghost.lastEnd = end;
}

export function GhostLayer() {
  const ghosts = useRef<Map<string, Ghost>>(new Map());
  const nodes = useRef<Map<string, HTMLDivElement>>(new Map());
  const [cast, setCast] = useState<string[]>([]); // which cursors exist in the DOM

  useEffect(() => {
    let source: EventSource | null = null;
    let alive = true;
    let frame = 0;

    const ghostFor = (agent: string): Ghost => {
      let ghost = ghosts.current.get(agent);
      if (!ghost) {
        const start = dockPoint(ghosts.current.size);
        ghost = { agent, target: null, aim: agent, label: "", mood: "working", workingSince: null, leaveAt: null,
                  onStage: false, pos: start, from: start, c1: start, c2: start, flightStart: 0, flightMs: 0,
                  flying: false, lastEnd: null, snap: false, seed: hash(agent) };
        ghosts.current.set(agent, ghost);
        setCast((old) => (old.includes(agent) ? old : [...old, agent]));
      }
      return ghost;
    };

    const send = (agent: string, target: string | null, aim: string, label: string, mood: Ghost["mood"],
                  since: number | null, leave: boolean, live: boolean) => {
      if (!(agent in AGENT_LOOKS)) return;
      const ghost = ghostFor(agent);
      ghost.target = target;
      ghost.aim = aim;
      ghost.label = label.length > 26 ? label.slice(0, 24) + "…" : label;
      ghost.mood = mood;
      ghost.workingSince = since;
      ghost.onStage = live || !leave; // joining mid-run: only agents still at work appear
      ghost.leaveAt = leave ? Date.now() + LEAVE_AFTER_MS : null;
      ghost.lastEnd = null; // re-plan toward the new target on the next frame
      ghost.snap = !live;   // mid-run join: appear in place, no flight
    };

    const apply = (event: AgentEvent, live: boolean) => {
      const kind = kindOf(event);
      const owner = ownerOf(event);
      const at = eventTime(event);
      if (kind === "run") {
        for (const g of ghosts.current.values()) g.leaveAt = Date.now();
        send("manager", event.target, "manager", event.message, "working", at, false, live);
        if (live) press(event.target);
      } else if (kind === "handoff") {
        // The Manager carries the task to the receiver's spot, then the receiver arrives to work on it
        send("manager", event.target, owner, event.message, "working", null, true, live);
        if (owner !== "manager" && owner !== "you") send(owner, event.target, owner, "starting", "working", at, false, live);
      } else if (kind === "activity") {
        const g = ghosts.current.get(owner);
        send(owner, event.target, owner, event.message, "working", g?.workingSince ?? at, false, live);
      } else if (kind === "waiting") {
        send("manager", "waiting-badge", "you", "Waiting for your answers", "waiting", null, false, live);
      } else if (kind === "resumed") {
        send("manager", event.target, "you", event.message, "working", null, true, live);
        if (live) press(event.target);
      } else if (kind === "failed") {
        send(owner, event.target, owner, event.message, "failed", null, false, live);
      } else if (kind === "completed") {
        send("manager", event.target, "manager", event.message, "done", null, true, live);
        for (const g of ghosts.current.values()) g.leaveAt = Date.now() + LEAVE_AFTER_MS;
      } else if (event.agent === "you") {
        send("you", event.target, "you", event.message, "done", null, true, live);
        if (live) press(event.target);
      } else if (owner === "you") {
        send("manager", event.target, "you", event.message, "done", null, true, live);
      } else {
        send(owner, event.target, owner, event.message, "done", null, true, live);
      }
    };

    const tick = () => {
      const now = performance.now();
      let index = 0;
      const crowd = new Map<Element, number>();
      for (const ghost of ghosts.current.values()) {
        const element = ghost.onStage ? findTarget(ghost.target, ghost.aim) : null;
        if (ghost.onStage && ghost.leaveAt && Date.now() > ghost.leaveAt) {
          ghost.onStage = false;  // finished: fade out in place
        }
        let end: Pt;
        if (ghost.onStage && element) {
          const fan = crowd.get(element) ?? 0;
          crowd.set(element, fan + 1);
          end = anchor(element, fan);
        } else if (!ghost.onStage) {
          end = ghost.lastEnd ?? ghost.pos;  // hold still while fading
        } else {
          end = dockPoint(index);
        }
        index += 1;
        if (!ghost.lastEnd && ghost.snap) {
          ghost.pos = end;
          ghost.lastEnd = end;
          ghost.flying = false;
          ghost.snap = false;
        } else if (!ghost.lastEnd) {
          plan(ghost, end, now);
        } else if (!ghost.flying) {
          ghost.lastEnd = end;  // follow the element on scroll or reflow
        }
        if (ghost.flying) {
          const t = Math.min(1, (now - ghost.flightStart) / ghost.flightMs);
          ghost.pos = bezier(ghost.from, ghost.c1, ghost.c2, ghost.lastEnd!, easeOutBack(t));
          if (t >= 1) ghost.flying = false;
        } else {
          const drift = ghost.onStage && ghost.mood === "working" ? 3 : 0;  // small sway while working
          ghost.pos = { x: end.x + Math.sin(now / 900 + ghost.seed) * drift, y: end.y + Math.cos(now / 1100 + ghost.seed) * drift };
        }
        const el = nodes.current.get(ghost.agent);
        if (el) {
          el.style.transform = `translate3d(${ghost.pos.x}px, ${ghost.pos.y}px, 0)`;
          el.style.opacity = ghost.onStage ? "1" : "0";
          el.dataset.mood = ghost.mood;
          const note = el.querySelector(".ghost-pill-note");
          if (note) {
            const seconds = ghost.workingSince ? Math.floor((Date.now() - ghost.workingSince) / 1000) : 0;
            const timer = ghost.mood === "working" && ghost.workingSince && seconds >= TIMER_FROM_S ? ` · ${seconds}s` : "";
            note.textContent = `${ghost.label}${timer}`;
          }
        }
      }
      frame = requestAnimationFrame(tick);
    };

    async function open() {
      const response = await fetch(API_URL + "/runs/latest").catch(() => null);
      if (!alive) return;
      let last = 0;
      if (response?.ok) {
        const latest = await response.json();
        const running = latest.run && !latest.run.finished_at;
        for (const event of latest.events as AgentEvent[]) {
          if (running) apply(event, false); // the present moment, placed without flights
        }
        last = latest.last_event_id ?? 0; // only what happens from now on moves a cursor
      }
      source = new EventSource(`${API_URL}/events/stream?after=${last}`);
      source.onmessage = (raw) => {
        const event: AgentEvent = JSON.parse(raw.data);
        apply(event, true);
        window.dispatchEvent(new CustomEvent("agent-event", { detail: event })); // pages update themselves
      };
    }

    open();
    frame = requestAnimationFrame(tick);
    return () => {
      alive = false;
      source?.close();
      cancelAnimationFrame(frame);
    };
  }, []);

  return (
    <div className="ghost-layer" aria-hidden="true">
      {cast.map((agent) => (
        <div key={agent} className="ghost-cursor" style={{ ["--ghost" as string]: AGENT_LOOKS[agent]?.color, opacity: 0 }}
             ref={(el) => { if (el) nodes.current.set(agent, el); else nodes.current.delete(agent); }}>
          <svg className="ghost-arrow" width="18" height="18" viewBox="0 0 18 18">
            <path d="M2 2 L16 8 L9.5 9.8 L7.6 16 Z" fill="var(--ghost)" stroke="white" strokeWidth="1.3" strokeLinejoin="round" />
          </svg>
          <span className="ghost-pill">
            <span className="ghost-pill-name">{AGENT_LOOKS[agent]?.name}</span>
            <span className="ghost-pill-note" />
          </span>
        </div>
      ))}
    </div>
  );
}

function press(target: string | null) {
  if (!target) return;
  const element = document.querySelector(`[data-agent-target="${target}"]`);
  if (!element) return;
  element.classList.add("is-agent-pressed"); // visual only; the real handler is never called
  window.setTimeout(() => element.classList.remove("is-agent-pressed"), 400);
}
