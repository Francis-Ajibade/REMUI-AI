from datetime import date
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from pipeline.graph.llm import chat_model
from pipeline.graph.prompts.analyze import SYSTEM, job_block, master_block
from pipeline.master import Master
from pipeline.settings import Env
from pipeline.sources.job import Job


class Requirement(BaseModel):
    skill: str
    quote: str
    importance: Literal["must", "nice"]
    status: Literal["strong", "partial", "missing", "ignore"]
    evidence_ids: list[str] = []
    reason: str


class AvoidHit(BaseModel):
    avoid: str
    quote: str


class ClosingDate(BaseModel):
    closes_on: date
    quote: str


class StartTerm(BaseModel):
    season: Literal["summer", "fall", "winter", "spring"]
    year: int | None
    quote: str


class JobAnalysis(BaseModel):
    field_fit: Literal["in_field", "adjacent", "outside"]
    matched_field: str | None
    field_fit_reason: str
    workplace: Literal["Remote", "Hybrid", "On-site", "unknown"]
    employment: Literal["Full-time", "Part-time", "Internship", "Co-op", "Contract", "unknown"]
    company_type: Literal["Early-stage startups", "Growing companies", "Established organizations",
                          "Large tech companies", "unknown"]
    seniority: Literal["intern", "junior", "intermediate", "senior", "unknown"]
    years_required: int | None
    sponsorship: Literal["offered", "not_offered", "not_mentioned"]
    requirements: list[Requirement]
    avoid_hits: list[AvoidHit] = []
    closing: ClosingDate | None = None
    start_term: StartTerm | None = None


def build_analyzer(env: Env):
    return chat_model(env, env.analyzer_model, timeout=120).with_structured_output(JobAnalysis, method="json_schema")


async def analyze(
    analyzer, job: Job, master: Master, target_fields: dict[str, str], dealbreakers: dict[str, str]
) -> JobAnalysis:
    messages = [
        SystemMessage(content=SYSTEM),
        HumanMessage(content=[
            {"type": "text", "text": master_block(master), "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": job_block(job, target_fields, dealbreakers)},
        ]),
    ]
    return await analyzer.ainvoke(messages)
