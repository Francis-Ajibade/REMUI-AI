import html
import logging
import re

import httpx
from pydantic import ValidationError

from pipeline.settings import Company
from pipeline.sources.job import Job

URL = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"


def html_to_text(content: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html.unescape(content))
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def to_job(company: Company, raw: dict) -> Job:
    location = (raw.get("location") or {}).get("name", "").strip()
    return Job(
        source="greenhouse",
        source_id=str(raw["id"]),
        company=company.name,
        company_type=company.company_type,
        title=raw["title"].strip(),
        locations=[location] if location else [],
        posted_at=raw.get("first_published"),
        url=raw["absolute_url"],
        description=html_to_text(raw.get("content") or "") or None,
    )


async def fetch_jobs(client: httpx.AsyncClient, company: Company) -> list[Job]:
    response = await client.get(URL.format(slug=company.slug))
    response.raise_for_status()
    return parse(company, response.json())


def parse(company: Company, data: dict) -> list[Job]:
    jobs = []
    for raw in data.get("jobs", []):
        try:
            jobs.append(to_job(company, raw))
        except (KeyError, ValidationError):
            logging.warning("Skipped a malformed Greenhouse job from %s", company.name)
    return jobs
