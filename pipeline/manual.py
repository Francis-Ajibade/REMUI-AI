import hashlib
from datetime import datetime, timezone

from pydantic import Field

from pipeline import db
from pipeline.analyzer import JobAnalysis, analyze
from pipeline.graph.llm import chat_model
from pipeline.master import load_master
from pipeline.onboarding import FIELDS, dealbreakers
from pipeline.rank import fingerprint
from pipeline.settings import Env
from pipeline.sources.job import Job

MIN_DESCRIPTION = 300  # minimum length of a pasted posting


class Pasted(JobAnalysis):
    company: str = Field(description="The hiring company, exactly as named in the posting")
    title: str = Field(description="The job title, exactly as posted")


async def add_pasted(conn, env: Env, user_id: int, text: str, url: str = "") -> tuple[str, Job]:
    draft = Job(source="manual", source_id=hashlib.sha256(text.encode()).hexdigest()[:16],
                company="(read it from the posting)", title="(read it from the posting)", locations=[],
                url=url, posted_at=datetime.now(timezone.utc), description=text.strip())
    preferences = db.load_preferences(conn, user_id)
    targets = {field: FIELDS.get(field, "") for field in preferences.role_types}
    reader = chat_model(env, env.analyzer_model, timeout=120).with_structured_output(Pasted, method="json_schema")
    found = await analyze(reader, draft, load_master(), targets, dealbreakers(preferences))
    job = draft.model_copy(update={"company": found.company, "title": found.title})
    key = fingerprint(job)
    db.save_job(conn, user_id, key, job, found.model_dump(mode="json", exclude={"company", "title"}))
    db.log_event(conn, user_id, "you", "completed", f"Pasted {job.title} at {job.company}",
                 target=f"job-{db.job_key(key)}", fingerprint=key)
    return key, job
