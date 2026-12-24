"""Tailoring loop: write, check, review, then patch once or finish."""

from pathlib import Path

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from pipeline.export import fit_to_page, keep_version
from pipeline.graph.nodes.review import build_reviewer, review
from pipeline.graph.nodes.write import build_patcher, build_writer, patch, write
from pipeline.graph.memory import unasked
from pipeline.graph.patch import merge
from pipeline.graph.prompts.review import review_text
from pipeline.graph.prompts.write import job_text, patch_text
from pipeline.graph.schemas import Answer, Question
from pipeline.graph.state import JobState
from pipeline.master import Master, evidence_ids
from pipeline.rank import returning_to_school
from pipeline.settings import Env
from pipeline.verify import keyword_check, page_check, still_to_fix, style_check, verify


def build_graph(env: Env, master: Master, max_rounds: int, writer=None, patcher=None, reviewer=None,
                checkpointer=None):
    writer = writer or build_writer(env)
    patcher = patcher or build_patcher(env)
    reviewer = reviewer or build_reviewer(env)
    valid_ids = evidence_ids(master)

    async def write_node(state: JobState) -> dict:
        number = state.get("round", 0) + 1
        emit = get_stream_writer()

        def live(kind: str):
            return lambda text: emit({"kind": kind, "round": number, "text": text})

        if not state.get("round"):
            text = job_text(state["job"], state["analysis"], valid_ids, research=state.get("research"),
                            declined=state.get("declined", ()), new_answers=state.get("new_answers", ()),
                            known=state.get("known", ()))
            draft = await write(writer, env.writer_model, master, text, on_text=live("writing"))
        else:
            previous = state["draft"].model_copy(update={"resume": state["clean"]})
            # keep the round-1 keywords as the target
            last = state["review"].model_copy(update={"keywords": state["target"]})
            text = patch_text(state["job"], previous, last, state["problems"], state.get("trimmed", ()),
                              research=state.get("research"), declined=state.get("declined", ()),
                              new_answers=state.get("new_answers", ()), known=state.get("known", ()))
            jobs = frozenset({e.id for e in master.experience}
                             | {a.id for a in previous.additions if a.kind == "experience"})
            projects = frozenset(p.id for p in master.projects)
            draft = merge(previous, await patch(patcher, env.writer_model, master, text, on_text=live("patching")),
                          jobs, projects)
        return {"draft": draft, "round": state.get("round", 0) + 1}

    def check_node(state: JobState) -> dict:
        draft = state["draft"]
        clean, removed, tool_questions = verify(draft.resume, master, draft.additions)
        clean, pdf, trimmed = fit_to_page(clean, master, draft.additions, Path(state["folder"]) / "draft",
                                          returning_to_school(state["job"]))
        # working copy for the web preview
        (Path(state["folder"]) / "draft" / "draft.json").write_text(
            draft.model_copy(update={"resume": clean}).model_dump_json(indent=2))
        problems = removed + style_check(clean, master, draft.additions) + page_check(pdf)
        answered = [*state.get("known", []), *state.get("declined", []), *state.get("new_answers", [])]
        return {"clean": clean, "problems": problems, "trimmed": trimmed,
                "questions": unasked(tool_questions + draft.questions, answered)}

    async def review_node(state: JobState) -> dict:
        draft, clean = state["draft"], state["clean"]
        result = await review(reviewer, env.reviewer_model, master,
                              review_text(state["job"], clean, state.get("research")))
        target = state.get("target") or result.keywords
        asked = {q.about.lower() for q in state["questions"] if q.kind in ("gap", "tool")}
        counted = [k for k in target if k.term.lower() not in asked]  # skip keywords already asked about
        hits, missing = keyword_check(clean, master, draft.additions, counted)
        to_fix = still_to_fix(state["problems"], len(hits), len(counted))
        stretch = [Question(kind="stretch", about=m.line, line=m.line, ask=m.note)
                   for m in result.mistakes if m.kind == "stretch"]
        update = {"review": result, "target": target, "problems": state["problems"] + missing, "to_fix": to_fix,
                  "questions": state["questions"] + stretch,
                  "keyword_hits": len(hits), "keyword_total": len(counted)}
        # list, not tuple: the checkpointer stores lists
        score = [any(m.kind == "over_one_page" for m in state["problems"]), len(to_fix)]
        if "best" not in state or score <= state["best_score"]:  # one page beats two; ties go to the later round
            update |= {"best": draft.model_copy(update={"resume": clean}), "best_score": score}
        return update

    def needs_round(state: JobState) -> bool:
        actionable = [m for m in state["review"].mistakes if m.kind != "stretch"]
        return bool(state["to_fix"] or actionable) and state["round"] < max_rounds

    def route(state: JobState) -> str:
        if state["round"] == 1 and state["questions"]:
            return "ask"  # ask once, after round 1
        return "write" if needs_round(state) else "finish"

    def ask_node(state: JobState) -> dict:
        # resume with Command(resume=[answer dicts])
        raw = interrupt([q.model_dump() for q in state["questions"]])
        answers = [Answer.model_validate(a) for a in raw or []]
        declined = [a for a in answers if a.reply in ("no", "learning")]
        return {"new_answers": answers, "declined": [*state.get("declined", []), *declined]}

    def after_ask(state: JobState) -> str:
        if state["new_answers"] and state["round"] < max_rounds:
            return "write"  # rewrite whenever there are new answers
        return "write" if needs_round(state) else "finish"

    def finish_node(state: JobState) -> dict:
        best = state["best"]
        keep_version(Path(state["folder"]) / "resume.pdf")
        _, pdf, _ = fit_to_page(best.resume, master, best.additions, Path(state["folder"]),
                                returning_to_school(state["job"]))
        return {"pdf": str(pdf)}

    graph = StateGraph(JobState)
    graph.add_node("write", write_node)
    graph.add_node("check", check_node)
    graph.add_node("review", review_node)
    graph.add_node("ask", ask_node)
    graph.add_node("finish", finish_node)
    graph.add_edge(START, "write")
    graph.add_edge("write", "check")
    graph.add_edge("check", "review")
    graph.add_conditional_edges("review", route, {"write": "write", "ask": "ask", "finish": "finish"})
    graph.add_conditional_edges("ask", after_ask, {"write": "write", "finish": "finish"})
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
