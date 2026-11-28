import type { AgentEvent } from "./GhostLayer";

/** What one event means. The cursor engine and the agent graph both read events through this. */
export type Kind = "run" | "handoff" | "activity" | "result" | "waiting" | "resumed" | "failed" | "completed";

const ACTIVITY_PREFIXES = ["Searching", "Reading", "Search returned", "Researching"];

export function kindOf(event: AgentEvent): Kind {
  if (event.type === "started") return "run";
  if (event.type === "handoff") return "handoff";
  if (event.type === "waiting") return "waiting";
  if (event.type === "resumed") return "resumed";
  if (event.type === "failed") return "failed";
  if (event.type === "completed" && event.agent === "manager") return "completed";
  if (event.detail?.live || ACTIVITY_PREFIXES.some((p) => event.message.startsWith(p))) return "activity";
  return "result";
}

/** Who an event belongs to. The questions step is the Manager talking to you, so it is yours. */
export function ownerOf(event: AgentEvent): string {
  if (event.type === "handoff") return String(event.detail?.to ?? event.agent);
  if (event.agent === "manager" && event.target === "waiting-badge") return "you";
  return event.agent;
}

export function eventTime(event: AgentEvent): number {
  return new Date(event.at.replace(" ", "T") + "Z").getTime();
}

export type Phase = "idle" | "working" | "done" | "waiting" | "failed";

export type AgentCard = {
  phase: Phase;
  since: number;              // when the current phase began (event time, ms)
  now: string;                // the latest thing it did, one line
  steps: AgentEvent[];        // live activity in the current task: searches, pages, lines
  result: AgentEvent | null;  // the latest finished task, with what it produced
  history: AgentEvent[];      // earlier finished tasks (round 1 when round 2 is shown)
  tasks: number;              // how many times it has been handed work this run
};

export type Packet = { id: number; from: string; to: string; label: string };

export type Graph = {
  root: AgentEvent | null;
  agents: Record<string, AgentCard>;
  packets: Packet[];          // data moving between agents right now (cleared by the view after it plays)
  finished: AgentEvent | null;
  stage: string;              // the step bar's current step
};

export const AGENTS = ["manager", "researcher", "writer", "verifier", "reviewer", "you"] as const;

const blank = (): AgentCard => ({ phase: "idle", since: 0, now: "", steps: [], result: null, history: [], tasks: 0 });

export const EMPTY: Graph = {
  root: null,
  agents: Object.fromEntries(AGENTS.map((a) => [a, blank()])),
  packets: [],
  finished: null,
  stage: "",
};

/** Where a handoff's packet travels from, and what it carries: the real data each step receives. */
function packetFor(event: AgentEvent): Packet {
  const to = String(event.detail?.to ?? "");
  const step = String(event.detail?.step ?? "");
  const round = Number(event.detail?.round ?? 1);
  if (to === "researcher") return { id: event.id, from: "manager", to, label: "Company to research" };
  if (step === "write") return { id: event.id, from: "manager", to, label: round > 1 ? `Fix list, round ${round}` : "Job + your facts" };
  if (step === "check") return { id: event.id, from: "writer", to, label: `Draft ${round}` };
  if (step === "review") return { id: event.id, from: "verifier", to, label: `Checked draft ${round}` };
  if (step === "ask") return { id: event.id, from: "manager", to, label: "Questions" };
  if (step === "finish") return { id: event.id, from: "reviewer", to: "manager", label: "Best round" };
  return { id: event.id, from: "manager", to, label: "Task" };
}

const STAGES: Record<string, string> = { researcher: "research", writer: "write", verifier: "check", reviewer: "review", you: "questions" };

/** Fold one real event into the graph. Nothing appears ahead of the event that causes it. */
export function advance(graph: Graph, event: AgentEvent): Graph {
  const kind = kindOf(event);
  const at = eventTime(event);
  if (kind === "run") {
    const fresh = structuredClone(EMPTY);
    fresh.root = event;
    fresh.agents.manager = { ...blank(), phase: "working", since: at, now: event.message, tasks: 1 };
    fresh.stage = "start";
    return fresh;
  }
  if (!graph.root) return graph;
  const agents = { ...graph.agents };
  const packets = [...graph.packets];
  const owner = ownerOf(event);
  const card = agents[owner] ?? blank();

  if (kind === "handoff") {
    packets.push(packetFor(event));
    agents.manager = { ...agents.manager, now: event.message };
    agents[owner] = {
      ...card, phase: "working", since: at, now: event.message, steps: [],
      history: card.result ? [...card.history, card.result] : card.history, result: card.result,
      tasks: card.tasks + 1,
    };
    const stage = event.detail?.step === "write" && Number(event.detail?.round) > 1 ? "patch"
      : event.detail?.step === "finish" ? "done" : STAGES[owner] ?? graph.stage;
    return { ...graph, agents, packets, stage };
  }
  if (kind === "completed") {
    agents.manager = { ...agents.manager, phase: "done", since: at, now: event.message };
    return { ...graph, agents, packets, finished: event, stage: "done" };
  }
  if (kind === "activity") {
    agents[owner] = { ...card, phase: card.phase === "idle" ? "working" : card.phase,
                      since: card.phase === "idle" ? at : card.since, now: event.message,
                      steps: [...card.steps, event].slice(-14) };
    return { ...graph, agents, packets };
  }
  if (kind === "waiting") {
    agents.you = { ...agents.you, phase: "waiting", since: at, now: event.message, result: event };
    return { ...graph, agents, packets, stage: "questions" };
  }
  if (kind === "resumed") {
    agents.you = { ...agents.you, phase: "working", since: at, now: event.message };
    return { ...graph, agents, packets };
  }
  if (kind === "failed") {
    agents[owner] = { ...card, phase: "failed", since: at, now: event.message, result: event };
    return { ...graph, agents, packets };
  }
  if (event.agent === "you" && Array.isArray(event.detail?.answered)) {
    // answers wait with the Manager until Continue
    agents.you = { ...card, now: event.message, steps: [...card.steps, event].slice(-14) };
    packets.push({ id: event.id, from: "you", to: "manager", label: "1 answer" });
    return { ...graph, agents, packets };
  }
  // A finished task: what the agent produced is in event.detail
  agents[owner] = { ...card, phase: "done", since: at, now: event.message, result: event };
  if (owner === "researcher" && Array.isArray(event.detail?.facts)) {
    packets.push({ id: event.id, from: "researcher", to: "writer", label: `${(event.detail.facts as unknown[]).length} facts` });
  }
  if (owner === "you" && Array.isArray(event.detail?.answers)) {
    packets.push({ id: event.id, from: "you", to: "writer", label: `${(event.detail.answers as unknown[]).length} answer${(event.detail.answers as unknown[]).length === 1 ? "" : "s"}` });
  }
  return { ...graph, agents, packets };
}
