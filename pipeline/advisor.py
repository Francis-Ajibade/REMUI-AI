"""Skill demand: what jobs ask for, what I meet, and readiness per field."""

from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from pipeline import db
from pipeline.analyzer import JobAnalysis, Requirement
from pipeline.db import Category, Preferences, SkillRow
from pipeline.graph.llm import chat_model
from pipeline.graph.prompts.sort_skills import SYSTEM as SORT_SYSTEM, jobs_text
from pipeline.rank import (LEGAL_ENDINGS, REMOTE_CHOICE, RELEVANT_MATCH, checked_status, counted_requirements,
                          location_reason, match_percent, words)
from pipeline.settings import Env
from pipeline.sources.job import Job

Tier = Literal["reach", "target", "base"]
Section = Literal["dream", "target", "local", "remote"]
Status = Literal["strong", "partial", "missing"]
NAMES_PER_CALL = 150  # max requirements per sorter call (16k output cap)
STRONG_MATCH = 70
JOB_TYPES = ("Intern / co-op", "Junior", "Intermediate or senior", "Not stated")
STATUS_ORDER: dict[str, int] = {"strong": 2, "partial": 1, "missing": 0}


def tidy(text: str) -> str:
    return " ".join(text.split())


# Sorter: files requirements into skill rows

class Item(BaseModel):
    job: str = Field(description="The job's id, exactly as given")
    req: int = Field(description="The requirement's number, exactly as given in brackets")
    category: Category
    name: str = Field(description="Short common name. Group versions of one thing: 'Docker containers' -> "
                                  "'Docker'. Reuse a name from <existing> when one fits")


class Extraction(BaseModel):
    items: list[Item]


def build_sorter(env: Env):
    return chat_model(env, env.analyzer_model, timeout=180).with_structured_output(Extraction, method="json_schema")


def valid_rows(result: Extraction, sent: dict[str, int]) -> list[SkillRow]:
    """Keep items whose job id and requirement number were sent."""
    found: dict[tuple[str, str, str], set[int]] = {}
    for item in result.items:
        name = tidy(item.name)
        if item.job in sent and 1 <= item.req <= sent[item.job] and name:
            found.setdefault((item.job, item.category, name), set()).add(item.req)
    return [(job, category, name, sorted(reqs)) for (job, category, name), reqs in sorted(found.items())]


def count_skills(rows: list[SkillRow]) -> dict[tuple[str, str], list[str]]:
    """(category, name) -> job keys asking for it, most asked first."""
    found: dict[tuple[str, str], list[str]] = {}
    for job, category, name, _ in rows:
        found.setdefault((category, name), []).append(job)
    return dict(sorted(found.items(), key=lambda item: len(item[1]), reverse=True))


def numbered(job: Job, analysis: JobAnalysis) -> list[str]:
    """Requirements as numbered '[n] name | "quote"' lines for the sorter."""
    return [f'[{n}] {tidy(r.skill)} | "{tidy(r.quote)}"'
            for n, r in enumerate(counted_requirements(job, analysis), start=1) if r.skill.strip()]


def batches(todo: list[tuple[str, list[str]]]) -> list[list[tuple[str, list[str]]]]:
    """Split jobs into calls of about NAMES_PER_CALL requirements."""
    out: list[list[tuple[str, list[str]]]] = [[]]
    for job in todo:
        if out[-1] and sum(len(lines) for _, lines in out[-1]) + len(job[1]) > NAMES_PER_CALL:
            out.append([])
        out[-1].append(job)
    return [batch for batch in out if batch]


async def sort_jobs(conn, sorter, user_id: int, jobs: list[tuple[str, Job, JobAnalysis]]) -> int:
    """Sort unsorted jobs into skill rows; returns how many were sorted."""
    done = {job for job, *_ in db.load_job_skills(conn, user_id)}
    counts = {db.job_key(fp): len(counted_requirements(job, analysis)) for fp, job, analysis in jobs}
    todo = [(db.job_key(fp), lines) for fp, job, analysis in jobs
            if db.job_key(fp) not in done and (lines := numbered(job, analysis))]
    total = 0
    for batch in batches(todo):
        result = await sorter.ainvoke([SystemMessage(content=SORT_SYSTEM),
                                       HumanMessage(content=jobs_text(db.skill_names(conn, user_id), batch))])
        rows = valid_rows(result, {key: counts[key] for key, _ in batch})
        db.save_job_skills(conn, user_id, rows)
        total += len({job for job, *_ in rows})
    return total


# User vs job requirements

def row_status(job: Job, analysis: JobAnalysis, reqs: list[int], valid_ids: set[str],
               counted: list[Requirement] | None = None) -> Status | None:
    """Best verdict among the row's requirements; None if unlinked."""
    counted = counted if counted is not None else counted_requirements(job, analysis)
    found = [checked_status(counted[n - 1], valid_ids) for n in reqs if 1 <= n <= len(counted)]
    found = [status for status in found if status in STATUS_ORDER]
    return max(found, key=STATUS_ORDER.__getitem__) if found else None


def as_met(job: Job, analysis: JobAnalysis, reqs: list[int], valid_ids: set[str],
           counted: list[Requirement] | None = None) -> JobAnalysis:
    """Copy of the analysis with the row's requirements marked strong."""
    counted = counted if counted is not None else counted_requirements(job, analysis)
    targets = {id(counted[n - 1]) for n in reqs if 1 <= n <= len(counted)}
    proof = sorted(valid_ids)[:1]
    return analysis.model_copy(update={"requirements": [
        r.model_copy(update={"status": "strong", "evidence_ids": proof}) if id(r) in targets else r
        for r in analysis.requirements]})


class SkillStats(BaseModel):
    jobs: int = 0
    have: int = 0
    partial: int = 0
    missing: int = 0
    gains: int = 0  # jobs that become a strong match with this skill


def skill_stats(rows: list[SkillRow], found: dict[str, tuple[Job, JobAnalysis]],
                valid_ids: set[str]) -> dict[tuple[str, str], SkillStats]:
    """Per skill: jobs asking, my split, and what-if gains."""
    asked = {row[0] for row in rows} & set(found)
    counted = {key: counted_requirements(*found[key]) for key in asked}  # read each posting once
    matches = {key: match_percent(*found[key], valid_ids) for key in asked}
    stats: dict[tuple[str, str], SkillStats] = {}
    for key, category, name, reqs in rows:
        if key not in found:
            continue
        job, analysis = found[key]
        row = stats.setdefault((category, name), SkillStats())
        row.jobs += 1
        status = row_status(job, analysis, reqs, valid_ids, counted[key])
        if status == "strong":
            row.have += 1
        elif status is not None:
            setattr(row, status, getattr(row, status) + 1)
            before = matches[key]
            if valid_ids and before is not None and before < STRONG_MATCH:
                after = match_percent(job, as_met(job, analysis, reqs, valid_ids, counted[key]), valid_ids)
                row.gains += after is not None and after >= STRONG_MATCH
    return stats


class FieldReadiness(BaseModel):
    field: str
    jobs: int
    strong: int  # match >= STRONG_MATCH
    close: int   # RELEVANT_MATCH <= match < STRONG_MATCH


def readiness(found: dict[str, tuple[Job, JobAnalysis]], valid_ids: set[str],
              fields: list[str]) -> list[FieldReadiness]:
    """Strong and close matches per chosen field."""
    out = {field: FieldReadiness(field=field, jobs=0, strong=0, close=0) for field in fields}
    for job, analysis in found.values():
        field = out.get(analysis.matched_field or "")
        match = match_percent(job, analysis, valid_ids)
        if field is None or match is None:
            continue
        field.jobs += 1
        field.strong += match >= STRONG_MATCH
        field.close += RELEVANT_MATCH <= match < STRONG_MATCH
    return [field for field in out.values() if field.jobs]


# Sections, cities, job types

def company_words(name: str) -> set[str]:
    return words(name) - LEGAL_ENDINGS


def is_listed(company: str, names: list[str]) -> bool:
    """True if one of the typed names is in the company name."""
    words_in = company_words(company)
    return any(company_words(n) and company_words(n) <= words_in for n in names)


def tier_of(company: str, prefs: Preferences) -> Tier:
    if is_listed(company, prefs.reach):
        return "reach"
    if is_listed(company, prefs.target):
        return "target"
    return "base"


def places_of(job: Job, prefs: Preferences) -> list[str]:
    return [place for place in prefs.locations if location_reason(job, [place]) is None]


def cities_of(job: Job, prefs: Preferences) -> list[str]:
    return [place for place in places_of(job, prefs) if place != REMOTE_CHOICE]


def section_of(job: Job, prefs: Preferences) -> Section:
    tier = tier_of(job.company, prefs)
    if tier != "base":
        return "dream" if tier == "reach" else "target"
    return "local" if cities_of(job, prefs) else "remote"


def job_type(analysis: JobAnalysis) -> str:
    if analysis.employment in ("Internship", "Co-op") or analysis.seniority == "intern":
        return "Intern / co-op"
    if analysis.seniority == "junior":
        return "Junior"
    if analysis.seniority in ("intermediate", "senior"):
        return "Intermediate or senior"
    return "Not stated"


def eligible_jobs(loaded) -> list[tuple[str, Job, JobAnalysis]]:
    """Jobs minus dealbreaker removals and jobs outside my fields."""
    kept = []
    for fingerprint, status, job, analysis, _ in loaded:
        found = JobAnalysis.model_validate(analysis)
        if status != "rejected" and found.field_fit != "outside":
            kept.append((fingerprint, job, found))
    return kept
