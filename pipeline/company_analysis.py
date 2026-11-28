"""Company analysis: research plus one analysis call, checked by code."""

from langchain_core.messages import SystemMessage
from pydantic import BaseModel, Field

from pipeline import db
from pipeline.companies import Company
from pipeline.graph.llm import chat_model, user_message
from pipeline.graph.nodes.research import build_researcher, run_research, same
from pipeline.graph.prompts.analyze import format_master
from pipeline.graph.prompts.company import SYSTEM
from pipeline.graph.prompts.hiring import SYSTEM as HIRING_SYSTEM, hiring_input
from pipeline.graph.schemas import Fact, Research
from pipeline.master import Master
from pipeline.rank import counted_requirements, in_posting, squash
from pipeline.settings import Env

MAX_QUOTES_PER_ROLE = 8


class BarItem(BaseModel):
    item: str
    why: str
    source: str = Field(description="A quote copied exactly from one of the postings, or a research source_url")


class FieldPlan(BaseModel):
    field: str
    add: list[str]
    stand_out: str


class RolePlan(BaseModel):
    role: str = Field(description="The role's key, exactly as given")
    stand_out: str


class Project(BaseModel):
    skill: str = Field(description="One of the missing skills, exactly as listed")
    title: str
    steps: list[str]
    done_when: str = Field(description="The resume line the candidate could honestly write once it is built")


class GenericGap(BaseModel):
    your_line: str = Field(description="A line copied exactly from the master file")
    what_they_want: str


class CompanyAnalysis(BaseModel):
    summary: str
    bar: list[BarItem]
    fields: list[FieldPlan]
    roles: list[RolePlan]
    projects: list[Project]
    generic: list[GenericGap]


class StoredAnalysis(BaseModel):
    analysis: CompanyAnalysis
    sources: list[Fact] = []


def build_analyst(env: Env):
    return chat_model(env, env.reviewer_model).with_structured_output(CompanyAnalysis, method="json_schema")


def missing_skills(detail) -> dict[str, str]:
    """Skills this company asks for that I don't fully meet."""
    found = {a.name.lower(): a.name for a in detail.asks if a.category in ("technical", "certification")
             and a.have < a.jobs}
    for role in detail.roles:
        found.update({m.lower(): m for m in role.missing})
    return found


def facts_text(company: Company, detail, research: Research | None, fields: list[str], start: str | None) -> str:
    """The code facts sent to the analysis model."""
    analyses = {key: (job, analysis) for key, job, analysis in company.roles}
    ways = "\n".join(f"- {w.field}: {w.roles} role(s), average match {w.match}%" for w in detail.best_way_in)
    asks = "\n".join(f"- {a.name} ({a.category}): {a.jobs} role(s) ask, the candidate meets it in {a.have}"
                     for a in detail.asks)
    roles = []
    for r in detail.roles:
        job, analysis = analyses[r.key]
        quotes = [q.quote for q in counted_requirements(job, analysis)][:MAX_QUOTES_PER_ROLE]
        roles.append(f'<role key="{r.key}">\n{r.title} | {r.job_type} | match '
                     f'{"unknown" if r.match is None else f"{r.match}%"} | missing must-haves: '
                     f'{", ".join(r.missing) or "none"}\nQuotes from the posting:\n'
                     + "\n".join(f'- "{q}"' for q in quotes) + "\n</role>")
    found = ("\n".join([research.summary, *(f"- {f.fact} (source_url: {f.source_url})" for f in research.facts)])
             if research else "No research is available. Lean on the postings.")
    names = f" (also posts as {', '.join(company.names[1:])})" if len(company.names) > 1 else ""
    return (f"<company>{company.name}{names}</company>\n\n<best_way_in>\n{ways or '- none yet'}\n</best_way_in>\n\n"
            f"<what_their_roles_ask_for>\n{asks or '- not sorted yet'}\n</what_their_roles_ask_for>\n\n"
            f"<missing_skills>\n{', '.join(missing_skills(detail).values()) or 'none'}\n</missing_skills>\n\n"
            + "\n\n".join(roles) + f"\n\n<research>\n{found}\n</research>\n\n"
            f"<candidate>\nFields they want: {', '.join(fields)}\nWants to start: {start or 'not said'}\n</candidate>")


def no_dashes(text: str) -> str:
    """Replace em dashes in model wording (Rule 6)."""
    return text.replace(" — ", ", ").replace("—", ", ").strip()


def keep_valid(result: CompanyAnalysis, company: Company, detail, research: Research | None,
            master: Master) -> CompanyAnalysis:
    urls = {same(f.source_url) for f in research.facts} if research else set()
    postings = [job for _, job, _ in company.roles]

    def sourced(source: str) -> bool:
        source = source.strip().strip('"')
        if source.startswith("http"):
            return same(source) in urls
        return any(in_posting(job, source) for job in postings)

    keys = {key for key, _, _ in company.roles}
    missing = missing_skills(detail)
    master_text = squash(format_master(master))
    return CompanyAnalysis(
        summary=no_dashes(result.summary),
        bar=[b.model_copy(update={"item": no_dashes(b.item), "why": no_dashes(b.why),
                                  "source": b.source.strip().strip('"')})
             for b in result.bar if sourced(b.source)][:6],
        fields=[FieldPlan(field=f.field, add=[no_dashes(a) for a in f.add], stand_out=no_dashes(f.stand_out))
                for f in result.fields],
        roles=[r.model_copy(update={"stand_out": no_dashes(r.stand_out)}) for r in result.roles if r.role in keys],
        projects=[p.model_copy(update={"skill": missing[p.skill.strip().lower()], "title": no_dashes(p.title),
                                       "steps": [no_dashes(s) for s in p.steps], "done_when": no_dashes(p.done_when)})
                  for p in result.projects if p.skill.strip().lower() in missing][:4],
        generic=[g.model_copy(update={"what_they_want": no_dashes(g.what_they_want)}) for g in result.generic
                 if squash(g.your_line) and squash(g.your_line) in master_text][:3],
    )


async def analyse_company(conn, env: Env, user_id: int, company: Company, detail, master: Master,
                          fields: list[str], places: list[str], start: str | None, cache_days: int,
                          researcher=None, analyst=None) -> StoredAnalysis:
    """Research, analysis call, checks, then save."""
    def say(agent: str, kind: str, message: str, extra: dict | None = None) -> None:
        db.log_event(conn, user_id, agent, kind, message, target=f"company-{company.key}", detail=extra)

    cache_key = f"tech:{company.key}"
    saved = db.load_research(conn, cache_key, cache_days)
    research: Research | None = Research.model_validate_json(saved) if saved else None
    if research:
        say("researcher", "progress", f"Reused this month's research on {company.name}'s tech hiring")
    else:
        say("researcher", "started", f"Researching how {company.name} hires for tech roles")

        def step(kind: str, what: str) -> None:
            if kind == "search":
                say("researcher", "progress", f"Searching: {what}", {"query": what})
            elif kind == "read":
                say("researcher", "progress", f"Reading {what}", {"url": what})

        role_fields = [w.field for w in detail.best_way_in] or fields
        try:
            agent = researcher or await build_researcher(env, HIRING_SYSTEM)
            research = await run_research(agent, hiring_input(company.name, role_fields,
                                                              [r.title for r in detail.roles], places), step)
            db.save_research(conn, cache_key, research.model_dump_json())
            say("researcher", "completed", f"Found {len(research.facts)} facts on {company.name}'s tech hiring")
        except Exception as error:  # continue with postings only
            say("researcher", "failed", f"Research skipped: {type(error).__name__}")
    say("reviewer", "started", f"Writing the analysis of {company.name}")
    model = analyst or build_analyst(env)
    raw = await model.ainvoke([SystemMessage(content=SYSTEM),
                               user_message(master, env.reviewer_model,
                                            facts_text(company, detail, research, fields, start))])
    result = StoredAnalysis(analysis=keep_valid(raw, company, detail, research, master),
                            sources=research.facts if research else [])
    db.save_analysis(conn, user_id, company.key, result.model_dump_json())
    say("reviewer", "completed", f"Analysis of {company.name} ready")
    return result
