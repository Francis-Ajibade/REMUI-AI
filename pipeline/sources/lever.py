import logging
from datetime import datetime, timezone

import httpx
from pydantic import ValidationError

from pipeline.settings import Company
from pipeline.sources.greenhouse import html_to_text
from pipeline.sources.job import Job

URL = "https://api.lever.co/v0/postings/{slug}?mode=json"

WORKPLACES = {"remote": "Remote", "hybrid": "Hybrid", "onsite": "On-site"}

EMPLOYMENT_WORDS = [
    ("intern", "Internship"),
    ("co-op", "Co-op"),
    ("coop", "Co-op"),
    ("contract", "Contract"),
    ("temporary", "Contract"),
    ("part", "Part-time"),
    ("full", "Full-time"),
    ("permanent", "Full-time"),
]


def employment(commitment: str | None) -> str | None:
    text = (commitment or "").lower()
    for word, value in EMPLOYMENT_WORDS:
        if word in text:
            return value
    return None


def description(raw: dict) -> str | None:
    parts = [raw.get("descriptionPlain") or ""]
    for section in raw.get("lists") or []:
        parts.append(section.get("text") or "")
        parts.append(html_to_text(section.get("content") or ""))
    parts.append(raw.get("additionalPlain") or "")
    text = " ".join(part.strip() for part in parts if part.strip())
    return text or None


def to_job(company: Company, raw: dict) -> Job:
    categories = raw.get("categories") or {}
    places = categories.get("allLocations") or [categories.get("location") or ""]
    created = raw.get("createdAt")
    return Job(
        source="lever",
        source_id=raw["id"],
        company=company.name,
        company_type=company.company_type,
        title=raw["text"].strip(),
        locations=[place.strip() for place in places if place.strip()],
        workplace=WORKPLACES.get(raw.get("workplaceType") or ""),
        employment=employment(categories.get("commitment")),
        posted_at=datetime.fromtimestamp(created / 1000, tz=timezone.utc) if created else None,
        url=raw["hostedUrl"],
        description=description(raw),
    )


async def fetch_jobs(client: httpx.AsyncClient, company: Company) -> list[Job]:
    response = await client.get(URL.format(slug=company.slug))
    response.raise_for_status()
    return parse(company, response.json())


def parse(company: Company, data: list) -> list[Job]:
    jobs = []
    for raw in data:
        try:
            jobs.append(to_job(company, raw))
        except (KeyError, ValidationError):
            logging.warning("Skipped a malformed Lever job from %s", company.name)
    return jobs
