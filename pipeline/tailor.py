"""One tailoring run: daily cap, the loop, events, and the saved result."""

import json
import re
import sqlite3
import time
from urllib.parse import urlparse
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langchain_core.utils.json import parse_partial_json
from langgraph.types import Command
from pydantic import BaseModel

from pipeline import db
from pipeline.analyzer import JobAnalysis
from pipeline.graph.build import build_graph
from pipeline.graph.memory import DECLINED, known_answers, usable
from pipeline.graph.nodes.research import build_researcher, research
from pipeline.graph.schemas import Answer, Question, Research
from pipeline.master import Master
from pipeline.settings import Config, Env
from pipeline.sources.job import Job

CHECKPOINTS = Path("data/checkpoints.db")  # stores paused loops across restarts


class DailyCapReached(Exception):
    pass


class AlreadyTailoring(Exception):
    """A run is already in progress for this job."""


class Tailored(BaseModel):
    """The finished PDF and any questions."""

    pdf: Path
    rounds: int
    questions: list[Question]


class Waiting(BaseModel):
    """The loop paused for answers after round 1."""

    questions: list[Question]


def folder_name(fingerprint: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", fingerprint.lower()).strip("-")[:80]


def answer_rows(rows: list[tuple]) -> list[Answer]:
    return [Answer(question=Question(kind=kind, about=about, entry_id=entry_id, line=line, ask=ask), reply=reply)
            for kind, about, entry_id, line, ask, reply in rows]


async def tailor(conn: sqlite3.Connection, env: Env, config: Config, master: Master, user_id: int,
                 fingerprint: str, tz: ZoneInfo, graph=None, researcher=None) -> Tailored | Waiting:
    if db.tailored_today(conn, user_id, tz) >= config.caps.tailored_per_day:
        raise DailyCapReached(f"{config.caps.tailored_per_day} resumes tailored today")

    state_now = db.active_tailors(conn, user_id).get(fingerprint)
    if state_now == "waiting":
        raise AlreadyTailoring("waiting for your answers")
    if state_now == "running":
        raise AlreadyTailoring("already tailoring")

    found = db.find_job(conn, user_id, db.job_key(fingerprint))
    if found is None:
        raise LookupError("job not found")
    _, job, analysis, _ = found

    run_id = db.start_run(conn, user_id, "tailor", stage="research")
    db.update_run(conn, run_id, counts={"fingerprint": fingerprint})
    db.log_event(conn, user_id, "manager", "started", f"Tailoring {job.title} at {job.company}",
                 run_id=run_id, target=f"job-{db.job_key(fingerprint)}", fingerprint=fingerprint)

    found_research = await company_research(conn, env, config, user_id, run_id, fingerprint, job, researcher)
    past = usable(answer_rows(db.load_answers(conn, user_id)))
    given = usable(answer_rows(db.load_answers(conn, user_id, fingerprint)))  # this job's answers feed round 1
    state = {"job": job, "analysis": JobAnalysis(**analysis), "folder": str(folder(env, fingerprint)),
             "research": found_research, "declined": [a for a in past if a.reply in DECLINED],
             "new_answers": [a for a in given if a.reply not in DECLINED],
             "known": known_answers(past, given)}  # answers from other jobs, used as evidence
    return await run_graph(conn, env, config, master, user_id, fingerprint, run_id, graph, state)


async def resume_tailor(conn: sqlite3.Connection, env: Env, config: Config, master: Master, user_id: int,
                        fingerprint: str, run_id: str, answers: list[Answer], graph=None) -> Tailored | Waiting:
    """Continue a paused run with the saved answers."""
    db.log_event(conn, user_id, "manager", "resumed", f"Continuing with {len(answers)} answers",
                 run_id=run_id, target="waiting-badge", fingerprint=fingerprint)
    db.update_run(conn, run_id, status="running")
    command = Command(resume=[a.model_dump() for a in answers])
    return await run_graph(conn, env, config, master, user_id, fingerprint, run_id, graph, command)


def folder(env: Env, fingerprint: str) -> Path:
    return env.output_dir.expanduser() / folder_name(fingerprint)


async def run_graph(conn, env: Env, config: Config, master: Master, user_id: int, fingerprint: str,
                    run_id: str, graph, graph_input) -> Tailored | Waiting:
    thread = {"configurable": {"thread_id": db.job_key(fingerprint)}}
    log = RunLog(conn, user_id, run_id, fingerprint, folder(env, fingerprint), master)
    try:
        if graph is not None:
            result = await stream(log, graph, graph_input, thread)
        else:
            CHECKPOINTS.parent.mkdir(parents=True, exist_ok=True)
            async with AsyncSqliteSaver.from_conn_string(str(CHECKPOINTS)) as saver:
                live = build_graph(env, master, config.caps.rounds_per_job, checkpointer=saver)
                result = await stream(log, live, graph_input, thread)
    except Exception as error:  # log the type only: messages can hold posting text or keys
        db.log_event(conn, user_id, "manager", "failed", f"Tailoring failed: {type(error).__name__}",
                     run_id=run_id, fingerprint=fingerprint)
        db.finish_run(conn, run_id, "failed")
        raise
    if isinstance(result, Waiting):
        db.update_run(conn, run_id, stage="ask", status="waiting",
                      counts={"questions": [q.model_dump() for q in result.questions]})
        db.log_event(conn, user_id, "manager", "waiting", f"{len(result.questions)} questions need answers",
                     run_id=run_id, target="waiting-badge", fingerprint=fingerprint,
                     detail={"questions": [q.ask for q in result.questions]})
        return result
    return finish_up(conn, env, user_id, fingerprint, run_id, result)


STEP_AGENT = {"write": "writer", "check": "verifier", "review": "reviewer", "ask": "you", "finish": "manager"}
STEP_TARGET = {"write": "resume", "check": "resume", "review": "resume", "ask": "waiting-badge", "finish": "pdf"}
LIVE_EVERY = 0.7


@dataclass
class RunLog:
    """Reports a run's events and live text."""

    conn: sqlite3.Connection
    user_id: int
    run_id: str
    fingerprint: str
    folder: Path
    master: Master
    last_live: float = 0.0
    seen: set = field(default_factory=set)

    def event(self, agent: str, kind: str, message: str, target: str, detail: dict | None = None) -> None:
        db.log_event(self.conn, self.user_id, agent, kind, message, run_id=self.run_id, target=target,
                     fingerprint=self.fingerprint, detail=detail)

    def handoff(self, step: str, state: dict) -> None:
        number = state.get("round", 0) + (1 if step == "write" else 0)
        message = {
            "write": f"Handing draft {number} to the Writer",
            "check": f"Handing draft {number} to the Verifier",
            "review": f"Handing draft {number} to the Reviewer",
            "ask": "Sending the questions to you in Telegram",
            "finish": "Saving the best round as your resume",
        }.get(step)
        if message:
            self.event("manager", "handoff", message, STEP_TARGET[step],
                       {"to": STEP_AGENT[step], "step": step, "round": number})

    def live(self, chunk: dict, force: bool = False) -> None:
        """Save the Writer's text so far and log new milestones."""
        now = time.monotonic()
        if not force and now - self.last_live < LIVE_EVERY:
            return
        self.last_live = now
        partial = parse_partial_json(chunk["text"]) or {}
        live_file = self.folder / "draft" / "live.json"
        live_file.parent.mkdir(parents=True, exist_ok=True)
        live_file.write_text(json.dumps({"kind": chunk["kind"], "round": chunk["round"], "text": chunk["text"],
                                         "partial": partial}))
        for milestone, message in milestones(chunk["kind"], partial, self.headings()):
            key = (chunk["round"], milestone)
            if key not in self.seen:
                self.seen.add(key)
                self.event("writer", "progress", message, "resume", {"round": chunk["round"], "live": True})

    def headings(self) -> dict[str, str]:
        jobs = {e.id: e.org for e in self.master.experience}
        return jobs | {p.id: p.name for p in self.master.projects}


def milestones(kind: str, partial: dict, headings: dict[str, str]) -> list[tuple[str, str]]:
    """What the Writer has started so far, in reading order."""
    found: list[tuple[str, str]] = []
    if kind == "patching":
        for n, change in enumerate(partial.get("changes") or [], 1):
            if isinstance(change, dict) and change.get("line_id"):
                found.append((f"change-{n}", f"Changing {change['line_id']}"))
        return found
    resume = partial.get("resume") or {}
    if not isinstance(resume, dict):
        return found
    if resume.get("summary"):
        found.append(("summary", "Writing the summary"))
    lines = 0
    for section in ("experience", "projects"):
        for entry in resume.get(section) or []:
            if not isinstance(entry, dict) or not entry.get("entry_id"):
                continue
            name = headings.get(entry["entry_id"], entry["entry_id"])
            found.append((f"entry-{entry['entry_id']}", f"Writing {name}"))
            for line in entry.get("lines") or []:
                if isinstance(line, dict) and line.get("text"):
                    lines += 1
                    found.append((f"line-{lines}", f"Line {lines}"))
    return found


async def stream(log: RunLog, graph, graph_input, thread: dict) -> Waiting | dict:
    """Run the graph step by step, logging events; returns Waiting at a pause."""
    resuming = isinstance(graph_input, Command)
    state: dict = dict((await graph.aget_state(thread)).values) if resuming else dict(graph_input)
    paused = False
    last_chunk: dict | None = None
    async for mode, chunk in graph.astream(graph_input, thread, stream_mode=["updates", "tasks", "custom"]):
        if mode == "tasks" and "result" not in chunk and chunk.get("name") in STEP_AGENT:
            if resuming and chunk["name"] == "ask":
                continue  # already logged before the pause
            log.handoff(chunk["name"], state)
        elif mode == "custom" and chunk.get("kind") in ("writing", "patching"):
            last_chunk = chunk
            log.live(chunk)
        elif mode == "updates":
            for step_name, result in chunk.items():
                if step_name == "__interrupt__":
                    paused = True
                    continue
                if step_name == "write" and last_chunk:
                    log.live(last_chunk, force=True)
                    last_chunk = None
                state.update(result)
                log_step(log.conn, log.user_id, log.run_id, log.fingerprint, step_name, state)
    snapshot = await graph.aget_state(thread)
    if paused:
        return Waiting(questions=snapshot.values["questions"])
    return snapshot.values


def finish_up(conn, env: Env, user_id: int, fingerprint: str, run_id: str, state: dict) -> Tailored:
    (folder(env, fingerprint) / "draft.json").write_text(state["best"].model_dump_json(indent=2))
    db.update_run(conn, run_id, counts={"rounds": state["round"], "to_fix": state["to_fix"],
                                        "questions": [q.model_dump() for q in state["questions"]]})
    db.set_job_status(conn, user_id, fingerprint, "tailored")
    db.finish_run(conn, run_id)
    db.log_event(conn, user_id, "manager", "completed", f"Resume ready after {state['round']} rounds",
                 run_id=run_id, target="pdf", fingerprint=fingerprint)
    return Tailored(pdf=Path(state["pdf"]), rounds=state["round"], questions=state["questions"])


async def company_research(conn: sqlite3.Connection, env: Env, config: Config, user_id: int, run_id: str,
                           fingerprint: str, job: Job, researcher=None) -> Research | None:
    company = fingerprint.split("|")[0]  # company part of the fingerprint

    def say(agent: str, kind: str, message: str, detail: dict | None = None) -> None:
        db.log_event(conn, user_id, agent, kind, message, run_id=run_id, target="research",
                     fingerprint=fingerprint, detail=detail)

    saved = db.load_research(conn, company, config.search.research_cache_days)
    if saved:
        found = Research.model_validate_json(saved)
        say("researcher", "progress", f"Reused this month's research on {job.company}",
            {"summary": found.summary, "facts": [f.model_dump() for f in found.facts], "cached": True})
        return found
    say("manager", "handoff", f"Handing {job.company} research to the Researcher", {"to": "researcher"})

    def step(kind: str, what: str) -> None:
        if kind == "search":
            say("researcher", "progress", f"Searching: {what}", {"query": what})
        elif kind == "read":
            say("researcher", "progress", f"Reading {urlparse(what).netloc or what}", {"url": what})
        elif kind == "found":
            say("researcher", "progress", f"Search returned {what}")

    try:
        found = await research(researcher or await build_researcher(env), job, on_step=step)
    except Exception as error:  # continue without research
        say("researcher", "progress", f"Research skipped: {type(error).__name__}")
        return None
    db.save_research(conn, company, found.model_dump_json())
    say("researcher", "progress", f"Researched {job.company}: {len(found.facts)} facts",
        {"summary": found.summary, "facts": [f.model_dump() for f in found.facts]})
    return found


def step_detail(step_name: str, state: dict) -> dict:
    """A step's output for the Watch tree (never prompts or errors)."""
    if step_name == "write":
        resume = state["draft"].resume
        entries = [{"id": e.entry_id, "lines": len(e.lines)} for e in [*resume.experience, *resume.projects]]
        return {"round": state["round"], "summary": resume.summary, "entries": entries,
                "lines": sum(e["lines"] for e in entries), "questions": len(state["draft"].questions)}
    if step_name == "check":
        return {"round": state["round"], "trimmed": len(state.get("trimmed", [])),
                "problems": [{"kind": m.kind, "note": m.note} for m in state["problems"]][:10]}
    if step_name == "review":
        review = state["review"]
        return {"round": state["round"], "score": review.score,
                "notes": [{"kind": m.kind, "note": m.note} for m in review.mistakes][:8],
                "keyword_hits": state["keyword_hits"], "keyword_total": state["keyword_total"]}
    if step_name == "ask":
        return {"answers": [{"ask": a.question.ask, "reply": a.reply} for a in state.get("new_answers", [])]}
    return {}


def log_step(conn: sqlite3.Connection, user_id: int, run_id: str, fingerprint: str, step_name: str,
             state: dict) -> None:
    if step_name == "write":
        agent, message, target = "writer", f"Wrote draft {state['round']}", "resume"
    elif step_name == "check":
        agent, message, target = "verifier", f"Checked draft {state['round']}: {len(state['problems'])} problems", "resume"
    elif step_name == "review":
        agent, message, target = "reviewer", f"Reviewed draft {state['round']}: {len(state['to_fix'])} left to fix", "resume"
    elif step_name == "ask":
        agent, message, target = "manager", f"Got {len(state.get('new_answers', []))} answers", "waiting-badge"
    elif step_name == "finish":
        agent, message, target = "manager", "Saved the final resume", "pdf"
    else:
        return
    db.log_event(conn, user_id, agent, "progress", message, run_id=run_id, target=target, fingerprint=fingerprint,
                 detail=step_detail(step_name, state))
    counts = {"round": state["round"]} if "round" in state else {}
    if step_name == "review":
        counts |= {"keyword_hits": state["keyword_hits"], "keyword_total": state["keyword_total"]}
    db.update_run(conn, run_id, stage=step_name, counts=counts or None)
