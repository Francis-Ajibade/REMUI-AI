import asyncio
import json
import logging
import sqlite3
from contextlib import closing
from pathlib import Path
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from telegram import Bot

from pipeline import advisor, companies, company_analysis, db
from pipeline.analyzer import JobAnalysis, Requirement
from pipeline.bot.cards import notes
from pipeline.manual import MIN_DESCRIPTION, add_pasted
from pipeline.outreach import LEAD_TIMEOUT, find_leads
from pipeline.startups import find_startups, skills_named
from pipeline.master import evidence_ids, load_master
from pipeline.onboarding import (
    QUESTIONS,
    SETUP,
    Progress,
    Setup,
    answer_error,
    clean,
    first_unanswered,
    progress,
)
from pipeline.rank import (REMOTE_CHOICE, ScoredJob, checked_status, closing_date, counted_requirements, junior_dev,
                          match_percent, start_term)
from pipeline.settings import Env, load_config
from pipeline.graph.schemas import Draft
from pipeline.sources.job import Job
from pipeline.bot.handlers import close_card, deliver, send_next
from pipeline.check import current_batch
from pipeline.export import addition_skill, keep_version
from pipeline.bot.cards import ANSWER_CHOICES
from pipeline.tailor import Waiting, answer_rows, folder, folder_name, resume_tailor, tailor

env = Env()
config = load_config()
app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
QUESTIONS_BY_FIELD = {q.field: q for q in QUESTIONS}


class Answer(BaseModel):
    field: str
    values: list[str]


class FinishResult(BaseModel):
    telegram_sent: bool


class JobRow(BaseModel):
    key: str
    title: str
    company: str
    location: str
    url: str
    source: str
    status: db.JobStatus
    match: int | None
    closes_on: date | None
    rejected_reason: str | None
    workplace: str | None
    employment: str | None
    posted_at: datetime | None
    matched: list[str]
    missing: list[str]
    active: str | None = None  # "running" or "waiting" during a tailor
    junior_dev: bool = False
    batch: int | None = None
    term: str | None = None  # work term for student roles, e.g. "Summer 2027"


class JobDetail(JobRow):
    locations: list[str]
    description: str | None
    field_fit_reason: str
    seniority: str
    years_required: int | None
    sponsorship: str
    notes: list[str]
    requirements: list[Requirement]


class ApplicationRow(BaseModel):
    key: str  # job_key(fingerprint)
    company: str
    title: str
    url: str
    stage: str
    applied_at: str | None


class Applications(BaseModel):
    applied_today: int
    daily_goal: int | None
    items: list[ApplicationRow]


ACTIVITY_SHOWN = 50


class LastCheck(BaseModel):
    status: str
    stage: str | None
    counts: dict[str, int]
    started_at: str
    finished_at: str | None


class EventRow(BaseModel):
    at: str
    agent: str
    type: str
    message: str


class Activity(BaseModel):
    last_check: LastCheck | None
    events: list[EventRow]


class LiveEvent(BaseModel):
    id: int
    at: str
    agent: str
    type: str
    target: str | None
    message: str
    fingerprint: str | None
    detail: dict = {}  # agent output only, no prompts or errors
    key: str | None = None  # job_key(fingerprint)


class RunRow(BaseModel):
    id: str
    kind: str
    status: str
    stage: str | None
    counts: dict
    started_at: str
    finished_at: str | None


class LatestRun(BaseModel):
    run: RunRow | None
    events: list[LiveEvent]  # run events, oldest first
    last_event_id: int = 0  # live stream starts after this id


class Place(BaseModel):
    label: str
    detail: str
    lat: float
    lon: float


PHOTON_URL = "https://photon.komoot.io/api/"
PROVINCES = {
    "Alberta": "AB", "British Columbia": "BC", "Manitoba": "MB", "New Brunswick": "NB",
    "Newfoundland and Labrador": "NL", "Nova Scotia": "NS", "Ontario": "ON",
    "Prince Edward Island": "PE", "Quebec": "QC", "Saskatchewan": "SK",
    "Northwest Territories": "NT", "Nunavut": "NU", "Yukon": "YT",
}


def load(conn: sqlite3.Connection) -> db.Preferences:
    return db.load_preferences(conn, env.telegram_user_id) or db.Preferences()


def saved_preferences() -> db.Preferences:
    with closing(db.connect()) as conn:
        return load(conn)


@app.get("/onboarding/questions")
def questions() -> Setup:
    return SETUP


@app.get("/onboarding/progress")
def get_progress(prefs: db.Preferences = Depends(saved_preferences)) -> Progress:
    return progress(prefs)


@app.get("/preferences")
def get_preferences(prefs: db.Preferences = Depends(saved_preferences)) -> db.Preferences:
    return prefs


@app.post("/onboarding/answer")
def save_answer(answer: Answer) -> db.Preferences:
    q = QUESTIONS_BY_FIELD.get(answer.field)
    if q is None:
        raise HTTPException(404, {"field": answer.field, "message":
            "This question doesn't exist anymore. Reload the page to get the latest questions."})
    error = answer_error(q, answer.values)
    if error:
        raise HTTPException(422, {"field": q.field, "message": error})
    values = clean(answer.values)
    if q.kind == "many":
        value = values
    else:
        value = values[0] if values else None
    with closing(db.connect()) as conn:
        prefs = db.Preferences.model_validate({**load(conn).model_dump(), q.field: value})
        db.save_preferences(conn, env.telegram_user_id, prefs)
    return prefs


@app.post("/onboarding/finish")
async def finish(prefs: db.Preferences = Depends(saved_preferences)) -> FinishResult:
    missing = first_unanswered(prefs)
    if missing:
        q, error = missing
        raise HTTPException(422, {"field": q.field, "message": error})
    try:
        async with Bot(env.telegram_bot_token.get_secret_value()) as bot:
            await bot.send_message(env.telegram_user_id, "You're all set up. Job cards will show up here.")
        return FinishResult(telegram_sent=True)
    except Exception as e:
        logging.error("Walkthrough finished, but the Telegram welcome failed: %s", type(e).__name__)
        return FinishResult(telegram_sent=False)


def place_from_photon(feature: dict) -> Place:
    props = feature["properties"]
    lon, lat = feature["geometry"]["coordinates"]
    name = props.get("name", "")
    state = props.get("state")
    country = props.get("country", "")
    if country == "Canada" and state in PROVINCES:
        label = f"{name}, {PROVINCES[state]}"
    elif state and state != name:
        label = f"{name}, {state}"
    elif country and country != name:
        label = f"{name}, {country}"
    else:
        label = name
    detail = ", ".join(part for part in [state, country] if part and part != name)
    return Place(label=label, detail=detail, lat=lat, lon=lon)


@app.get("/places")
async def places(q: str) -> list[Place]:
    query = q.strip()
    if len(query) < 2:
        return []
    params = [("q", query), ("limit", "6"), ("lang", "en"), ("lat", "46"), ("lon", "-66"),
              ("layer", "city"), ("layer", "state"), ("layer", "country")]
    try:
        async with httpx.AsyncClient(timeout=6, headers={"User-Agent": "Remui/0.1 (personal job search tool)"}) as client:
            response = await client.get(PHOTON_URL, params=params)
            response.raise_for_status()
            features = response.json().get("features", [])
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, {"field": "locations", "message":
            "Place search isn't available right now. You can still add the place as you typed it."})
    results: list[Place] = []
    for feature in features:
        place = place_from_photon(feature)
        if place.label and place.label not in [r.label for r in results]:
            results.append(place)
    return results[:3]


def job_row(fingerprint: str, status: str, job: Job, analysis: JobAnalysis, reason: str | None,
            valid_ids: set[str]) -> JobRow:
    counted = sorted(counted_requirements(job, analysis), key=lambda r: r.importance != "must")
    checked = [(r.skill, checked_status(r, valid_ids)) for r in counted]
    return JobRow(
        key=db.job_key(fingerprint), title=job.title, company=job.company,
        location=job.locations[0] if job.locations else "", url=job.url, source=job.source,
        status=status, match=match_percent(job, analysis, valid_ids),
        closes_on=closing_date(job, analysis), rejected_reason=reason,
        workplace=analysis.workplace if analysis.workplace != "unknown" else job.workplace,
        employment=analysis.employment if analysis.employment != "unknown" else job.employment,
        posted_at=job.posted_at,
        matched=[skill for skill, status in checked if status == "strong"],
        missing=[skill for skill, status in checked if status == "missing"],
        junior_dev=junior_dev(analysis),
        term=start_term(job, analysis),
    )


@app.get("/jobs")
def jobs() -> list[JobRow]:
    valid_ids = evidence_ids(load_master())
    with closing(db.connect()) as conn:
        rows = db.load_jobs(conn, env.telegram_user_id)
        active = db.active_tailors(conn, env.telegram_user_id)
        batches = db.job_batches(conn, env.telegram_user_id)
    out = []
    for fingerprint, status, job, saved, reason in rows:
        row = job_row(fingerprint, status, job, JobAnalysis.model_validate(saved), reason, valid_ids)
        row.active = active.get(fingerprint)
        row.batch = batches.get(fingerprint)
        out.append(row)
    return out


@app.get("/jobs/{key}")
def job_detail(key: str) -> JobDetail:
    valid_ids = evidence_ids(load_master())
    with closing(db.connect()) as conn:
        rows = db.load_jobs(conn, env.telegram_user_id)
        prefs = load(conn)
    for fingerprint, status, job, saved, reason in rows:
        if db.job_key(fingerprint) != key:
            continue
        analysis = JobAnalysis.model_validate(saved)
        row = job_row(fingerprint, status, job, analysis, reason, valid_ids)
        item = ScoredJob(job=job, analysis=analysis, match=row.match, closes_on=row.closes_on)
        requirements = [r.model_copy(update={"status": checked_status(r, valid_ids)})
                        for r in counted_requirements(job, analysis)]
        return JobDetail(**row.model_dump(), locations=job.locations, description=job.description,
                         field_fit_reason=analysis.field_fit_reason, seniority=analysis.seniority,
                         years_required=analysis.years_required, sponsorship=analysis.sponsorship,
                         notes=notes(item, prefs), requirements=requirements)
    raise HTTPException(404, {"field": "key", "message": "This job is no longer stored."})


@app.get("/applications")
def applications() -> Applications:
    with closing(db.connect()) as conn:
        today = db.applied_today(conn, env.telegram_user_id, ZoneInfo(config.schedule.timezone))
        prefs = load(conn)
        rows = db.load_applications(conn, env.telegram_user_id)
    return Applications(applied_today=today, daily_goal=prefs.daily_goal,
                        items=[ApplicationRow(key=db.job_key(f), company=c, title=t, url=u, stage=s, applied_at=a)
                               for f, c, t, u, s, a in rows])


class DemandJob(BaseModel):
    key: str
    company: str
    title: str
    url: str
    section: advisor.Section
    job_type: str
    cities: list[str]


class DemandRow(BaseModel):
    category: db.Category
    name: str
    jobs: int
    have: int
    partial: int
    missing: int
    gains: int  # jobs that become a strong match with this skill


class HeatRow(BaseModel):
    name: str
    cells: dict[str, int]  # job type -> % asking


class Demand(BaseModel):
    jobs: int
    unsorted: int
    local_jobs: int  # jobs in my cities
    rows: list[DemandRow]
    readiness: list[advisor.FieldReadiness]
    heat: list[HeatRow]
    job_types: dict[str, int]
    companies: list[str]
    cities: list[str]


class Count(BaseModel):
    name: str
    jobs: int


class SkillProfile(DemandRow):
    fields: list[Count]
    companies: list[Count]
    together: list[Count]
    by_type: dict[str, int]  # job type -> % asking


class DemandData(BaseModel, arbitrary_types_allowed=True):
    kept: list[DemandJob]
    skills: list[tuple[str, str, str, list[int]]]
    found: dict[str, tuple[Job, JobAnalysis]]
    companies: list[str]
    cities: list[str]
    fields: list[str]
    sortable: set[str]
    valid_ids: set[str]


def load_demand(section: str, job_type: str, company: str, city: str) -> DemandData:
    """Eligible jobs, filtered for the Skill demand page."""
    with closing(db.connect()) as conn:
        prefs = load(conn)
        jobs = advisor.eligible_jobs(db.load_jobs(conn, env.telegram_user_id))
        skills = db.load_job_skills(conn, env.telegram_user_id)
    analyses = {db.job_key(fp): (job, analysis) for fp, job, analysis in jobs}
    described = [DemandJob(key=key, company=job.company, title=job.title, url=job.url,
                           section=advisor.section_of(job, prefs), job_type=advisor.job_type(analysis),
                           cities=advisor.cities_of(job, prefs)) for key, (job, analysis) in analyses.items()]
    kept = [j for j in described if (not section or j.section == section) and (not job_type or j.job_type == job_type)
            and (not company or j.company == company) and (not city or city in j.cities)]
    return DemandData(kept=kept, skills=skills, found={j.key: analyses[j.key] for j in kept},
                      companies=sorted({j.company for j in described}),
                      cities=[place for place in prefs.locations if place != REMOTE_CHOICE], fields=prefs.role_types,
                      sortable={key for key, (job, analysis) in analyses.items() if advisor.numbered(job, analysis)},
                      valid_ids=evidence_ids(load_master()))


def type_shares(data: DemandData, asking: set[str]) -> dict[str, int]:
    """Job type -> % of its jobs in `asking`."""
    totals: dict[str, int] = {}
    hits: dict[str, int] = {}
    for j in data.kept:
        totals[j.job_type] = totals.get(j.job_type, 0) + 1
        hits[j.job_type] = hits.get(j.job_type, 0) + (j.key in asking)
    return {t: round(100 * hits[t] / n) for t, n in totals.items()}


HEAT_ROWS = 6


@app.get("/demand")
def demand(section: str = "", job_type: str = "", company: str = "", city: str = "") -> Demand:
    data = load_demand(section, job_type, company, city)
    rows = [row for row in data.skills if row[0] in data.found]
    counted = advisor.count_skills(rows)  # same count the skill profile uses
    stats = advisor.skill_stats(rows, data.found, data.valid_ids)
    unsorted = (set(data.found) & data.sortable) - {row[0] for row in rows}
    technical = [(name, set(keys)) for (category, name), keys in counted.items() if category == "technical"]
    return Demand(
        jobs=len(data.kept), unsorted=len(unsorted), local_jobs=sum(1 for j in data.kept if j.cities),
        rows=[DemandRow(category=c, name=n, **stats[(c, n)].model_dump()) for (c, n) in counted],
        readiness=advisor.readiness(data.found, data.valid_ids, data.fields),
        heat=[HeatRow(name=name, cells=type_shares(data, keys)) for name, keys in technical[:HEAT_ROWS]],
        job_types={t: sum(1 for j in data.kept if j.job_type == t) for t in advisor.JOB_TYPES},
        companies=data.companies, cities=data.cities)


@app.get("/demand/skill")
def get_skill(category: db.Category, name: str, section: str = "", job_type: str = "", company: str = "",
                 city: str = "") -> SkillProfile:
    data = load_demand(section, job_type, company, city)
    rows = [row for row in data.skills if row[0] in data.found]
    asking = {key for key, c, n, _ in rows if c == category and n == name}
    if not asking:
        raise HTTPException(404, "No job asks for that skill with these filters.")
    stats = advisor.skill_stats([row for row in rows if row[1] == category and row[2] == name], data.found,
                                data.valid_ids)[(category, name)]

    def top(names: list[str], limit: int) -> list[Count]:
        counts: dict[str, int] = {}
        for value in names:
            counts[value] = counts.get(value, 0) + 1
        return [Count(name=k, jobs=v) for k, v in sorted(counts.items(), key=lambda kv: -kv[1])[:limit]]

    by_key = {j.key: j for j in data.kept}
    together = [n for key, c, n, _ in rows
                if key in asking and c in ("technical", "certification") and (c, n) != (category, name)]
    return SkillProfile(
        category=category, name=name, **stats.model_dump(),
        fields=top([data.found[key][1].matched_field or "Other" for key in asking], 5),
        companies=top([by_key[key].company for key in asking], 5),
        together=top(together, 6), by_type=type_shares(data, asking))


@app.get("/demand/jobs")
def skill_jobs(category: db.Category, name: str, section: str = "", job_type: str = "", company: str = "",
                      city: str = "") -> list[DemandJob]:
    data = load_demand(section, job_type, company, city)
    asking = {key for key, c, n, _ in data.skills if c == category and n == name}
    return [j for j in data.kept if j.key in asking]


# Companies

class CompanySummary(BaseModel):
    key: str
    name: str
    names: list[str]
    roles: int
    moved: bool
    analyzed: bool
    new_roles: int  # roles added since the last analysis


class CompanySections(BaseModel):
    sections: dict[advisor.Section, list[CompanySummary]]
    busy: list[CompanySummary]  # busiest companies not in Dream or Target


class FieldWay(BaseModel):
    field: str
    roles: int
    match: int  # average match %


class CompanyAsk(BaseModel):
    category: db.Category
    name: str
    jobs: int
    have: int


class CompanyRole(BaseModel):
    key: str
    title: str
    url: str
    job_type: str
    match: int | None
    missing: list[str]


class CompanyDetail(BaseModel):
    key: str
    name: str
    names: list[str]
    section: advisor.Section
    moved: bool
    roles: list[CompanyRole]
    best_way_in: list[FieldWay]
    asks: list[CompanyAsk]
    analysis: company_analysis.StoredAnalysis | None = None
    analyzed_at: str | None = None  # UTC
    new_roles: int = 0


class CompanyData(BaseModel, arbitrary_types_allowed=True):
    found: dict[str, companies.Company]
    skills: list[tuple[str, str, str, list[int]]]
    valid_ids: set[str]
    saved: dict[str, db.SavedCompany]
    seen: dict[str, str]
    prefs: db.Preferences


def company_data() -> CompanyData:
    with closing(db.connect()) as conn:
        prefs = load(conn)
        jobs = advisor.eligible_jobs(db.load_jobs(conn, env.telegram_user_id))
        saved = db.load_companies(conn, env.telegram_user_id)
        skills = db.load_job_skills(conn, env.telegram_user_id)
        seen = db.first_seen(conn, env.telegram_user_id)
    roles = [(db.job_key(fp), job, analysis) for fp, job, analysis in jobs]
    return CompanyData(found=companies.group_companies(roles, prefs, saved), skills=skills,
                        valid_ids=evidence_ids(load_master()), saved=saved, seen=seen, prefs=prefs)


def new_roles(world: CompanyData, company: companies.Company) -> int:
    at = world.saved.get(company.key, db.SavedCompany()).analyzed_at
    return 0 if not at else sum(1 for key, _, _ in company.roles if world.seen.get(key, "") > at)


def to_summary(world: CompanyData, company: companies.Company) -> CompanySummary:
    return CompanySummary(key=company.key, name=company.name, names=company.names, roles=len(company.roles),
                          moved=company.moved, analyzed=bool(world.saved.get(company.key, db.SavedCompany()).analysis),
                          new_roles=new_roles(world, company))


@app.get("/companies")
def list_companies() -> CompanySections:
    world = company_data()
    ranked = sorted(world.found.values(), key=lambda c: (-len(c.roles), c.name.lower()))
    sections = {section: [to_summary(world, c) for c in ranked if c.section == section]
                for section in companies.SECTIONS}
    busy = [to_summary(world, c) for c in ranked if c.section in ("local", "remote") and len(c.roles) >= 3][:2]
    return CompanySections(sections=sections, busy=busy)


ASK_CATEGORIES = ("technical", "certification", "academic")


def company_view(world: CompanyData, key: str) -> tuple[companies.Company, CompanyDetail]:
    company = world.found.get(key)
    if company is None:
        raise HTTPException(404, "No company with that name in your jobs.")
    by_key = {job_key: (job, analysis) for job_key, job, analysis in company.roles}
    roles, fields = [], {}
    for job_key, job, analysis in company.roles:
        match = match_percent(job, analysis, world.valid_ids)
        missing = [r.skill for r in counted_requirements(job, analysis)
                   if r.importance == "must" and checked_status(r, world.valid_ids) == "missing"]
        roles.append(CompanyRole(key=job_key, title=job.title, url=job.url, job_type=advisor.job_type(analysis),
                                 match=match, missing=missing[:3]))
        if analysis.matched_field and match is not None:
            fields.setdefault(analysis.matched_field, []).append(match)
    stats = advisor.skill_stats([row for row in world.skills if row[0] in by_key and row[1] in ASK_CATEGORIES],
                                by_key, world.valid_ids)
    asks = sorted(stats.items(), key=lambda item: (-item[1].jobs, item[0][1]))[:8]
    saved = world.saved.get(company.key, db.SavedCompany())
    return company, CompanyDetail(
        key=company.key, name=company.name, names=company.names, section=company.section, moved=company.moved,
        roles=sorted(roles, key=lambda r: -(r.match or 0)),
        best_way_in=sorted((FieldWay(field=f, roles=len(ms), match=round(sum(ms) / len(ms)))
                            for f, ms in fields.items()), key=lambda w: (-w.match, -w.roles)),
        asks=[CompanyAsk(category=c, name=n, jobs=s.jobs, have=s.have) for (c, n), s in asks],
        analysis=company_analysis.StoredAnalysis.model_validate_json(saved.analysis) if saved.analysis else None,
        analyzed_at=saved.analyzed_at, new_roles=new_roles(world, company))


@app.get("/companies/{key}")
def get_company(key: str) -> CompanyDetail:
    return company_view(company_data(), key)[1]


ANALYSING: set[str] = set()  # blocks a second paid run for the same company


@app.post("/companies/{key}/analysis")
async def run_analysis(key: str) -> CompanyDetail:
    """Paid: company research (cached 30 days) plus one analysis call."""
    world = company_data()
    company, detail = company_view(world, key)
    if key in ANALYSING:
        raise HTTPException(409, "This company is already being analysed.")
    ANALYSING.add(key)
    try:
        with closing(db.connect()) as conn:
            await company_analysis.analyse_company(
                conn, env, env.telegram_user_id, company, detail, load_master(), world.prefs.role_types,
                [p for p in world.prefs.locations if p != REMOTE_CHOICE] or ["Canada"], world.prefs.start_term,
                config.search.research_cache_days)
    except Exception as error:
        with closing(db.connect()) as conn:
            db.log_event(conn, env.telegram_user_id, "reviewer", "failed",
                         f"Analysis failed: {type(error).__name__}", target=f"company-{key}")
        raise HTTPException(502, f"The analysis failed ({type(error).__name__}). Try again.") from None
    finally:
        ANALYSING.discard(key)
    return company_view(company_data(), key)[1]


class ResumeLine(BaseModel):
    text: str
    evidence_ids: list[str]


class ResumeEntry(BaseModel):
    entry_id: str
    heading: str
    lines: list[ResumeLine]


class ResumePreview(BaseModel):
    status: str
    summary: str
    entries: list[ResumeEntry]
    skills: list[str]
    has_pdf: bool
    source: str = ""


def resume_folder(key: str) -> Path | None:
    with closing(db.connect()) as conn:
        found = db.find_job(conn, env.telegram_user_id, key)
    if found is None:
        return None
    return env.output_dir.expanduser() / folder_name(found[0])


@app.get("/resume/{key}")
def resume_preview(key: str) -> ResumePreview:
    """Verified resume lines for the preview pane."""
    folder = resume_folder(key)
    if folder is None:
        raise HTTPException(404, {"field": "key", "message": "This job is no longer stored."})
    draft_file = folder / "draft.json"
    working = folder / "draft" / "draft.json"
    building = working.exists() and (not draft_file.exists()
                                     or working.stat().st_mtime > draft_file.stat().st_mtime)
    if building:
        draft_file = working
    elif not draft_file.exists():
        return ResumePreview(status="none", summary="", entries=[], skills=[], has_pdf=False)
    draft = Draft.model_validate_json(draft_file.read_text())
    master = load_master()
    jobs = {e.id: f"{e.title}, {e.org}" for e in master.experience}
    jobs |= {a.id: f"{a.title}, {a.org}" for a in draft.additions if a.kind == "experience"}
    projects = {p.id: p.name for p in master.projects}
    skills = {s.id: s.name for s in master.skills} | {a.id: addition_skill(a) for a in draft.additions
                                                      if a.kind == "skill"}
    entries = [ResumeEntry(entry_id=e.entry_id, heading=jobs.get(e.entry_id, e.entry_id),
                           lines=[ResumeLine(text=l.text, evidence_ids=l.evidence_ids) for l in e.lines])
               for e in draft.resume.experience]
    entries += [ResumeEntry(entry_id=e.entry_id, heading=projects.get(e.entry_id, e.entry_id),
                            lines=[ResumeLine(text=l.text, evidence_ids=l.evidence_ids) for l in e.lines])
                for e in draft.resume.projects]
    has_pdf = (folder / "resume.pdf").exists()
    status = "building" if building else ("tailored" if has_pdf else "draft")
    tex = draft_file.parent / "resume.tex"
    return ResumePreview(status=status, summary=draft.resume.summary, entries=entries,
                         skills=[skills.get(s, s) for s in draft.resume.skills], has_pdf=has_pdf,
                         source=tex.read_text() if tex.exists() else "")


class ResumeFile(BaseModel):
    key: str
    company: str
    title: str
    status: str
    active: str | None  # "running" or "waiting" during a tailor


@app.get("/resumes")
def resumes() -> list[ResumeFile]:
    """Jobs with a resume or one in progress."""
    with closing(db.connect()) as conn:
        rows = db.load_jobs(conn, env.telegram_user_id)
        active = db.active_tailors(conn, env.telegram_user_id)
    found = [ResumeFile(key=db.job_key(fp), company=job.company, title=job.title, status=status, active=active.get(fp))
             for fp, status, job, _, _ in rows if status in ("tailored", "applied") or fp in active]
    return sorted(found, key=lambda r: (r.active is None, r.status != "tailored"))


class LiveSource(BaseModel):
    kind: str  # round 1 writes, later rounds patch
    round: int
    text: str
    partial: dict


@app.get("/resume/{key}/live")
def resume_live(key: str) -> LiveSource | None:
    """The Writer's output so far for the current round."""
    folder = resume_folder(key)
    live = (folder / "draft" / "live.json") if folder else None
    if live is None or not live.exists():
        return None
    return LiveSource.model_validate_json(live.read_text())


@app.get("/resume/{key}/draft.pdf")
def resume_draft_pdf(key: str) -> FileResponse:
    """Latest compiled PDF for the job."""
    folder = resume_folder(key)
    if folder is None:
        raise HTTPException(404, {"field": "key", "message": "This job is no longer stored."})
    found = [pdf for pdf in (folder / "resume.pdf", folder / "draft" / "resume.pdf") if pdf.exists()]
    if not found:
        raise HTTPException(404, {"field": "key", "message": "No PDF has been compiled for this job yet."})
    newest = max(found, key=lambda pdf: pdf.stat().st_mtime)
    return FileResponse(newest, media_type="application/pdf", headers={"Cache-Control": "no-store"})


@app.get("/resume/{key}/pdf")
def resume_pdf(key: str) -> FileResponse:
    folder = resume_folder(key)
    pdf = (folder / "resume.pdf") if folder else None
    if pdf is None or not pdf.exists():
        raise HTTPException(404, {"field": "key", "message": "No finished resume for this job yet."})
    return FileResponse(pdf, media_type="application/pdf", filename=pdf.parent.name + ".pdf",
                        headers={"Cache-Control": "no-store"})


@app.get("/activity")
def activity() -> Activity:
    with closing(db.connect()) as conn:
        check = db.latest_check(conn, env.telegram_user_id)
        events = db.recent_events(conn, env.telegram_user_id, ACTIVITY_SHOWN)
    last = None
    if check:
        status, stage, counts, started, finished = check
        last = LastCheck(status=status, stage=stage, counts=counts, started_at=started, finished_at=finished)
    return Activity(last_check=last, events=[EventRow(at=a, agent=g, type=t, message=m) for a, g, t, m in events])


def live_event(row: tuple) -> LiveEvent:
    fields = dict(zip(("id", "at", "agent", "type", "target", "message", "fingerprint", "detail"), row))
    fields["detail"] = json.loads(fields["detail"] or "{}")
    fields["key"] = db.job_key(fields["fingerprint"]) if fields["fingerprint"] else None
    return LiveEvent(**fields)


@app.get("/jobs/{key}/log")
def job_log(key: str) -> list[LiveEvent]:
    with closing(db.connect()) as conn:
        fingerprint, *_ = found_job(conn, key)
        return [live_event(row) for row in db.job_events(conn, env.telegram_user_id, fingerprint)]


@app.get("/runs/latest")
def latest_run() -> LatestRun:
    """Newest run and its events, for the first paint."""
    with closing(db.connect()) as conn:
        newest = conn.execute("SELECT COALESCE(MAX(id), 0) FROM events WHERE user_id = ?",
                              (env.telegram_user_id,)).fetchone()[0]
        found = db.latest_run(conn, env.telegram_user_id)
        if found is None:
            return LatestRun(run=None, events=[], last_event_id=newest)
        run_id, kind, status, stage, counts, started, finished = found
        rows = db.run_events(conn, env.telegram_user_id, run_id)
    return LatestRun(run=RunRow(id=run_id, kind=kind, status=status, stage=stage, counts=counts,
                                started_at=started, finished_at=finished),
                     events=[live_event(r) for r in rows], last_event_id=newest)


STREAM_SECONDS = 15


@app.get("/events/stream")
async def event_stream(request: Request) -> StreamingResponse:
    """New events as Server-Sent Events, resumable with Last-Event-ID."""
    start_id = int(request.headers.get("Last-Event-ID", 0) or request.query_params.get("after", 0) or 0)

    async def stream():
        last = start_id
        yield "retry: 300\n\n"
        # Ends after STREAM_SECONDS so the dev server can reload;
        # the browser reconnects with Last-Event-ID.
        for _ in range(STREAM_SECONDS):
            if await request.is_disconnected():
                return
            with closing(db.connect()) as conn:
                rows = db.events_after(conn, env.telegram_user_id, last)
            for row in rows:
                last = row[0]
                yield f"id: {last}\ndata: {live_event(row).model_dump_json()}\n\n"
            if not rows:
                yield ": ping\n\n"  # keep-alive
            await asyncio.sleep(1)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# Actions

class ActionResult(BaseModel):
    ok: bool
    message: str


BACKGROUND: set[asyncio.Task] = set()  # holds running tasks so they aren't garbage-collected


def found_job(conn, key: str):
    found = db.find_job(conn, env.telegram_user_id, key)
    if found is None:
        raise HTTPException(404, {"field": "key", "message": "This job is no longer stored."})
    return found


FINDING: set[str] = set()  # jobs with a lead search running


async def web_tailor(key: str, fingerprint: str, job: Job) -> None:
    """Run the loop, send the questions or the PDF to Telegram, then find leads."""
    tz = ZoneInfo(config.schedule.timezone)
    try:
        with closing(db.connect()) as conn:
            result = await tailor(conn, env, config, load_master(), env.telegram_user_id, fingerprint, tz)
        async with Bot(env.telegram_bot_token.get_secret_value()) as bot:
            await deliver(bot, env.telegram_user_id, env, key, fingerprint, job, result)
        await leads_once(fingerprint, job, result)
    except Exception as error:  # tailor() logs the failure; never show error text
        logging.error("Web tailor failed: %s", type(error).__name__)


@app.post("/jobs/{key}/tailor")
async def tailor_job(key: str) -> ActionResult:
    tz = ZoneInfo(config.schedule.timezone)
    with closing(db.connect()) as conn:
        fingerprint, job, _, _ = found_job(conn, key)
        busy = db.active_tailors(conn, env.telegram_user_id).get(fingerprint)
        if busy:
            return ActionResult(ok=False, message="Waiting for your answers on the Resume page." if busy == "waiting"
                                else "Already tailoring this one.")
        if db.tailored_today(conn, env.telegram_user_id, tz) >= config.caps.tailored_per_day:
            return ActionResult(ok=False, message=f"{config.caps.tailored_per_day} resumes tailored today.")
    task = asyncio.create_task(web_tailor(key, fingerprint, job))
    BACKGROUND.add(task)
    task.add_done_callback(BACKGROUND.discard)
    return ActionResult(ok=True, message=f"Tailoring {job.title} at {job.company}.")


async def web_leads(fingerprint: str, job: Job) -> None:
    try:
        with closing(db.connect()) as conn:
            await asyncio.wait_for(find_leads(conn, env, load_master(), env.telegram_user_id, fingerprint, job),
                                   LEAD_TIMEOUT)
    except TimeoutError:
        with closing(db.connect()) as conn:
            db.log_event(conn, env.telegram_user_id, "researcher", "failed",
                         f"Lead search at {job.company} stopped after {LEAD_TIMEOUT // 60} minutes",
                         fingerprint=fingerprint)
    except Exception as error:  # log the type only
        logging.error("Lead search failed: %s", type(error).__name__)
        with closing(db.connect()) as conn:
            db.log_event(conn, env.telegram_user_id, "researcher", "failed",
                         f"Lead search stopped ({type(error).__name__})", fingerprint=fingerprint)
    finally:
        FINDING.discard(fingerprint)


async def leads_once(fingerprint: str, job: Job, result: Waiting | object) -> None:
    """Find leads once the PDF is made, unless they are saved or being found."""
    if isinstance(result, Waiting) or fingerprint in FINDING:
        return
    with closing(db.connect()) as conn:
        if db.lead_names(conn, env.telegram_user_id, fingerprint):
            return
    FINDING.add(fingerprint)
    await web_leads(fingerprint, job)


@app.post("/jobs/{key}/leads")
async def leads_for_job(key: str) -> ActionResult:
    with closing(db.connect()) as conn:
        fingerprint, job, _, _ = found_job(conn, key)
    if fingerprint in FINDING:
        return ActionResult(ok=False, message="Already looking for people at this company.")
    FINDING.add(fingerprint)
    task = asyncio.create_task(web_leads(fingerprint, job))
    BACKGROUND.add(task)
    task.add_done_callback(BACKGROUND.discard)
    return ActionResult(ok=True, message=f"Looking for people at {job.company}. They show up on the Outreach page.")


class OutreachJob(BaseModel):
    key: str
    company: str
    title: str
    url: str
    job: bool
    searching: bool
    leads: list[db.SavedLead]


@app.get("/outreach")
def outreach() -> list[OutreachJob]:
    with closing(db.connect()) as conn:
        leads = db.load_outreach(conn, env.telegram_user_id)
        jobs = {fp: job for fp, _, job, _, _ in db.load_jobs(conn, env.telegram_user_id)}
        sites = {db.STARTUP_PREFIX + s.key: s.website for s in db.load_startups(conn, env.telegram_user_id)}
    grouped: dict[str, list[db.SavedLead]] = {}
    for lead in leads:
        grouped.setdefault(lead.fingerprint, []).append(lead)

    def title(fp: str) -> str:
        return "Startup, no open role" if fp.startswith(db.STARTUP_PREFIX) else jobs[fp].title if fp in jobs else ""

    out = [OutreachJob(key=db.job_key(fp), company=items[0].company, title=title(fp),
                       url=sites.get(fp) or (jobs[fp].url if fp in jobs else ""), job=fp in jobs,
                       searching=fp in FINDING, leads=items)
           for fp, items in grouped.items()]
    out += [OutreachJob(key=db.job_key(fp), company=jobs[fp].company, title=jobs[fp].title, url=jobs[fp].url,
                        job=True, searching=True, leads=[]) for fp in FINDING if fp not in grouped and fp in jobs]
    return out


class NoteBudget(BaseModel):
    left: int
    budget: int


@app.get("/outreach/notes")
def note_budget() -> NoteBudget:
    budget = config.caps.linkedin_notes_per_month
    with closing(db.connect()) as conn:
        sent = db.notes_sent_this_month(conn, env.telegram_user_id, ZoneInfo(config.schedule.timezone))
    return NoteBudget(left=max(budget - sent, 0), budget=budget)


class DraftStatus(BaseModel):
    status: db.OutreachStatus


@app.post("/outreach/drafts/{draft_id}/status")
def draft_status(draft_id: int, body: DraftStatus) -> ActionResult:
    with closing(db.connect()) as conn:
        if not db.set_draft_status(conn, env.telegram_user_id, draft_id, body.status):
            raise HTTPException(404, {"field": "draft_id", "message": "No such draft."})
    return ActionResult(ok=True, message=f"Marked {body.status}.")


STARTUP_SEARCH: set[str] = set()  # set while a startup search runs


class StartupView(db.SavedStartup):
    skills: list[str]
    open_role: str | None
    people: list[db.SavedLead]


class StartupList(BaseModel):
    searching: bool
    startups: list[StartupView]


@app.get("/startups")
def startups() -> StartupList:
    master = load_master()
    with closing(db.connect()) as conn:
        saved = db.load_startups(conn, env.telegram_user_id)
        leads = db.load_outreach(conn, env.telegram_user_id)
        jobs = db.load_jobs(conn, env.telegram_user_id)
    roles = {" ".join(job.company.lower().split()): db.job_key(fp) for fp, status, job, _, _ in jobs
             if status not in ("skipped", "rejected")}
    people: dict[str, list[db.SavedLead]] = {}
    for lead in leads:
        people.setdefault(lead.fingerprint, []).append(lead)
    return StartupList(searching=bool(STARTUP_SEARCH), startups=[
        StartupView(**s.model_dump(), skills=skills_named(s.about, master),
                    open_role=roles.get(" ".join(s.name.lower().split())),
                    people=people.get(db.STARTUP_PREFIX + s.key, []))
        for s in saved])


async def web_startups() -> None:
    try:
        with closing(db.connect()) as conn:
            prefs = db.load_preferences(conn, env.telegram_user_id) or db.Preferences()
            await find_startups(conn, env, load_master(), prefs, env.telegram_user_id,
                                config.caps.startups_per_day)
    except Exception as error:  # log the type only
        logging.error("Startup search failed: %s", type(error).__name__)
        with closing(db.connect()) as conn:
            db.log_event(conn, env.telegram_user_id, "researcher", "failed",
                         f"Startup search stopped ({type(error).__name__})", target="startups")
    finally:
        STARTUP_SEARCH.clear()


@app.post("/startups/search")
async def search_startups() -> ActionResult:
    if STARTUP_SEARCH:
        return ActionResult(ok=False, message="Already looking for startups.")
    STARTUP_SEARCH.add("running")
    task = asyncio.create_task(web_startups())
    BACKGROUND.add(task)
    task.add_done_callback(BACKGROUND.discard)
    return ActionResult(ok=True, message=f"Looking for founders at {config.caps.startups_per_day} more startups. "
                                         "This takes a few minutes.")


class PasteJob(BaseModel):
    description: str = Field(min_length=MIN_DESCRIPTION)
    url: str = ""


class PasteResult(ActionResult):
    key: str | None = None


@app.post("/jobs/paste")
async def paste_job(body: PasteJob) -> PasteResult:
    try:
        with closing(db.connect()) as conn:
            fingerprint, _ = await add_pasted(conn, env, env.telegram_user_id, body.description, body.url.strip())
    except Exception as error:  # log the type only: messages can hold posting text
        logging.error("Paste failed: %s", type(error).__name__)
        return PasteResult(ok=False, message="Could not read that posting. Try again.")
    key = db.job_key(fingerprint)
    started = await tailor_job(key)
    return PasteResult(ok=started.ok, message=started.message, key=key)


class StageChange(BaseModel):
    stage: db.Stage


@app.post("/applications/{key}/stage")
def change_stage(key: str, body: StageChange) -> ActionResult:
    with closing(db.connect()) as conn:
        rows = db.load_applications(conn, env.telegram_user_id)
        found = next((row for row in rows if db.job_key(row[0]) == key), None)
        if found is None:
            raise HTTPException(404, {"field": "key", "message": "No application for this job."})
        fingerprint, company, title, *_ = found
        db.set_stage(conn, env.telegram_user_id, fingerprint, body.stage)
        db.log_event(conn, env.telegram_user_id, "you", "completed", f"Moved {title} at {company} to {body.stage}",
                     target=f"job-{key}", fingerprint=fingerprint)
    return ActionResult(ok=True, message=f"Moved to {body.stage}.")


MAX_PDF = 5_000_000  # bytes


@app.post("/jobs/{key}/resume")
async def replace_resume(key: str, file: UploadFile) -> ActionResult:
    data = await file.read(MAX_PDF + 1)
    if len(data) > MAX_PDF or not data.startswith(b"%PDF-"):
        return ActionResult(ok=False, message="Upload a PDF under 5 MB.")
    with closing(db.connect()) as conn:
        fingerprint, job, _, _ = found_job(conn, key)
        pdf = folder(env, fingerprint) / "resume.pdf"
        pdf.parent.mkdir(parents=True, exist_ok=True)
        keep_version(pdf)
        pdf.write_bytes(data)
        db.save_document(conn, env.telegram_user_id, pdf)
        db.log_event(conn, env.telegram_user_id, "you", "completed",
                     f"Replaced the resume for {job.title} at {job.company} with your own PDF",
                     target="pdf", fingerprint=fingerprint)
    return ActionResult(ok=True, message="Your PDF is now the current resume. The old one is in the versions folder.")


class CompanyMove(BaseModel):
    section: advisor.Section | None  # None resets to automatic


class CompanyMerge(BaseModel):
    into: str | None  # None undoes the merge


@app.post("/companies/{key}/move")
def move_company(key: str, body: CompanyMove) -> ActionResult:
    found = company_data().found
    if key not in found:
        raise HTTPException(404, "No company with that name in your jobs.")
    with closing(db.connect()) as conn:
        db.set_company(conn, env.telegram_user_id, key, "section", body.section)
        where = body.section or "its automatic section"
        db.log_event(conn, env.telegram_user_id, "you", "completed", f"Moved {found[key].name} to {where}")
    return ActionResult(ok=True, message=f"Moved {found[key].name}.")


@app.post("/companies/{key}/merge")
def merge_company(key: str, body: CompanyMerge) -> ActionResult:
    found = company_data().found
    if key not in found or (body.into is not None and (body.into not in found or body.into == key)):
        raise HTTPException(404, "Pick two different companies from your jobs.")
    with closing(db.connect()) as conn:
        db.set_company(conn, env.telegram_user_id, key, "merged_into", body.into)
    target = found[body.into].name if body.into else "its own name"
    return ActionResult(ok=True, message=f"{found[key].name} now counts as {target}.")


async def sync_telegram(card: int | None, label: str, url: str) -> None:
    """Update the job's Telegram card and send the next one."""
    try:
        async with Bot(env.telegram_bot_token.get_secret_value()) as bot:
            if card:
                await close_card(bot, env.telegram_user_id, card, label, url)
            await send_next(bot, env, config, announce_goal=False)
    except Exception as error:
        logging.error("Telegram not updated: %s", type(error).__name__)


def in_background(coroutine) -> None:
    task = asyncio.create_task(coroutine)
    BACKGROUND.add(task)
    task.add_done_callback(BACKGROUND.discard)


def after_action(conn: sqlite3.Connection, fingerprint: str, label: str, url: str) -> None:
    current_batch(conn, env.telegram_user_id, config, datetime.now(timezone.utc))
    in_background(sync_telegram(db.card_message(conn, env.telegram_user_id, fingerprint), label, url))


def close_waiting(conn: sqlite3.Connection, fingerprint: str) -> None:
    waiting = db.waiting_run(conn, env.telegram_user_id, fingerprint)
    if waiting:
        db.finish_run(conn, waiting[0])


@app.post("/jobs/{key}/skip")
async def skip_job(key: str) -> ActionResult:
    with closing(db.connect()) as conn:
        fingerprint, job, _, _ = found_job(conn, key)
        db.set_job_status(conn, env.telegram_user_id, fingerprint, "skipped")
        close_waiting(conn, fingerprint)
        db.log_event(conn, env.telegram_user_id, "you", "completed", f"Skipped {job.title} at {job.company}",
                     target=f"job-{key}", fingerprint=fingerprint)
        after_action(conn, fingerprint, "Skipped on the web", job.url)
    return ActionResult(ok=True, message="Skipped.")


@app.post("/jobs/{key}/applied")
async def applied_job(key: str) -> ActionResult:
    tz = ZoneInfo(config.schedule.timezone)
    with closing(db.connect()) as conn:
        fingerprint, job, _, _ = found_job(conn, key)
        db.save_application(conn, env.telegram_user_id, fingerprint, job)
        pdf = folder(env, fingerprint) / "resume.pdf"
        if pdf.exists():
            db.save_document(conn, env.telegram_user_id, pdf)
        close_waiting(conn, fingerprint)
        db.log_event(conn, env.telegram_user_id, "you", "completed", f"Applied to {job.title} at {job.company}",
                     target=f"job-{key}", fingerprint=fingerprint)
        applied = db.applied_today(conn, env.telegram_user_id, tz)
        goal = load(conn).daily_goal or 0
        after_action(conn, fingerprint, "✅ Applied on the web", job.url)
    return ActionResult(ok=True, message=f"Applied. {applied} of {goal} today.")


class BatchInfo(BaseModel):
    number: int
    done: int
    total: int
    goal_met: bool


def batch_info(conn: sqlite3.Connection, force: bool = False) -> BatchInfo:
    batch = current_batch(conn, env.telegram_user_id, config, datetime.now(timezone.utc), force=force)
    return BatchInfo(number=batch.number, done=batch.done, total=len(batch.rows), goal_met=batch.goal_met)


async def sync_batch(force: bool) -> BatchInfo:
    with closing(db.connect()) as conn:
        before = db.latest_batch(conn, env.telegram_user_id)[0]
        info = batch_info(conn, force)
    if info.number != before:  # new batch: send its first card to Telegram
        in_background(sync_telegram(None, "", ""))
    return info


@app.get("/batch")
async def get_batch() -> BatchInfo:
    """The current batch of 10 shared with Telegram."""
    return await sync_batch(force=False)


@app.post("/batch/next")
async def next_batch() -> BatchInfo:
    """Start the next batch after today's goal is met."""
    return await sync_batch(force=True)


# Questions

class Choice(BaseModel):
    label: str
    value: str


class QuestionItem(BaseModel):
    idx: int
    kind: str
    about: str
    entry_id: str | None = None
    line: str | None = None
    ask: str
    choices: list[Choice]  # quick answers (free text also accepted)
    reply: str | None = None


class WaitingJob(BaseModel):
    key: str
    company: str
    title: str
    since: str
    questions: list[QuestionItem]


def question_items(conn, fingerprint: str, started_at: str, questions: list[dict]) -> list[QuestionItem]:
    given = {}
    for kind, about, _, _, ask, reply in db.load_answers(conn, env.telegram_user_id, fingerprint, since=started_at):
        given[(kind, about, ask)] = reply
    return [QuestionItem(idx=i, kind=q["kind"], about=q["about"], entry_id=q.get("entry_id"), line=q.get("line"),
                         ask=q["ask"], choices=[Choice(label=l, value=v) for l, v in ANSWER_CHOICES.get(q["kind"], [])],
                         reply=given.get((q["kind"], q["about"], q["ask"])))
            for i, q in enumerate(questions)]


@app.get("/questions")
def waiting_questions() -> list[WaitingJob]:
    """Runs paused for answers, with the saved answers."""
    out = []
    with closing(db.connect()) as conn:
        for _, started_at, fingerprint, questions in db.waiting_runs(conn, env.telegram_user_id):
            found = db.find_job(conn, env.telegram_user_id, db.job_key(fingerprint))
            if found is None:
                continue
            job = found[1]
            out.append(WaitingJob(key=db.job_key(fingerprint), company=job.company, title=job.title,
                                  since=started_at, questions=question_items(conn, fingerprint, started_at, questions)))
    return out


class AnswerIn(BaseModel):
    idx: int = Field(ge=0)
    reply: str = Field(min_length=1, max_length=1500)


@app.post("/jobs/{key}/answers")
def answer_question(key: str, answer: AnswerIn) -> ActionResult:
    with closing(db.connect()) as conn:
        fingerprint, job, _, _ = found_job(conn, key)
        waiting = db.waiting_run(conn, env.telegram_user_id, fingerprint)
        if waiting is None or answer.idx >= len(waiting[2]):
            return ActionResult(ok=False, message="This run is no longer waiting.")
        run_id, _, questions = waiting
        question = questions[answer.idx]
        db.save_answer(conn, env.telegram_user_id, fingerprint, question, answer.reply.strip())
        db.log_event(conn, env.telegram_user_id, "you", "progress", f"Answered: {question['about']}",
                     run_id=run_id, target=f"question-{answer.idx}", fingerprint=fingerprint,
                     detail={"answered": [{"about": question["about"], "reply": answer.reply.strip()}]})
    return ActionResult(ok=True, message="Saved.")


CONTINUING: set[str] = set()  # allows one Continue per paused run


async def web_resume(key: str, fingerprint: str, job: Job, run_id: str, answers: list) -> None:
    try:
        with closing(db.connect()) as conn:
            result = await resume_tailor(conn, env, config, load_master(), env.telegram_user_id,
                                         fingerprint, run_id, answers)
        async with Bot(env.telegram_bot_token.get_secret_value()) as bot:
            await deliver(bot, env.telegram_user_id, env, key, fingerprint, job, result)
    except Exception as error:  # the run logs the failure; never show error text
        logging.error("Web continue failed: %s", type(error).__name__)
        return
    finally:
        CONTINUING.discard(fingerprint)
    await leads_once(fingerprint, job, result)


@app.post("/jobs/{key}/continue")
async def continue_job(key: str) -> ActionResult:
    with closing(db.connect()) as conn:
        fingerprint, job, _, _ = found_job(conn, key)
        waiting = db.waiting_run(conn, env.telegram_user_id, fingerprint)
        if waiting is None or fingerprint in CONTINUING:
            return ActionResult(ok=False, message="Nothing is waiting here.")
        run_id, started_at, _ = waiting
        answers = answer_rows(db.load_answers(conn, env.telegram_user_id, fingerprint, since=started_at))
    CONTINUING.add(fingerprint)
    task = asyncio.create_task(web_resume(key, fingerprint, job, run_id, answers))
    BACKGROUND.add(task)
    task.add_done_callback(BACKGROUND.discard)
    return ActionResult(ok=True, message=f"Rewriting with {len(answers)} answer{'s' if len(answers) != 1 else ''}.")


@app.post("/jobs/{key}/approve")
def approve_job(key: str) -> ActionResult:
    """Store the exact approved file."""
    with closing(db.connect()) as conn:
        fingerprint, job, _, _ = found_job(conn, key)
        pdf = folder(env, fingerprint) / "resume.pdf"
        if not pdf.exists():
            return ActionResult(ok=False, message="No finished resume for this job yet.")
        db.save_document(conn, env.telegram_user_id, pdf)
        db.log_event(conn, env.telegram_user_id, "you", "completed",
                     f"Approved the resume for {job.title} at {job.company}", target="pdf", fingerprint=fingerprint)
    return ActionResult(ok=True, message="Approved. This is the version you'll apply with.")
