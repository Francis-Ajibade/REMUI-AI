import logging

import httpx
from pydantic import ValidationError

from pipeline.settings import Company
from pipeline.sources.job import Job

URL = "https://api.ashbyhq.com/posting-api/job-board/{slug}"

WORKPLACES = {"Remote": "Remote", "Hybrid": "Hybrid", "OnSite": "On-site"}

EMPLOYMENT = {
    "FullTime": "Full-time",
    "PartTime": "Part-time",
    "Intern": "Internship",
    "Contract": "Contract",
    "Temporary": "Contract",
}


def to_job(company: Company, raw: dict) -> Job:
    places = [raw.get("location") or ""]
    places += [extra.get("location") or "" for extra in raw.get("secondaryLocations") or []]
    workplace = WORKPLACES.get(raw.get("workplaceType") or "")
    if workplace is None and raw.get("isRemote"):
        workplace = "Remote"
    return Job(
        source="ashby",
        source_id=raw["id"],
        company=company.name,
        company_type=company.company_type,
        title=raw["title"].strip(),
        locations=[place.strip() for place in places if place.strip()],
        workplace=workplace,
        employment=EMPLOYMENT.get(raw.get("employmentType") or ""),
        posted_at=raw.get("publishedAt"),
        url=raw["jobUrl"],
        description=(raw.get("descriptionPlain") or "").strip() or None,
    )


async def fetch_jobs(client: httpx.AsyncClient, company: Company) -> list[Job]:
    response = await client.get(URL.format(slug=company.slug))
    response.raise_for_status()
    return parse(company, response.json())


def parse(company: Company, data: dict) -> list[Job]:
    jobs = []
    for raw in data.get("jobs", []):
        if raw.get("isListed") is False:
            continue
        try:
            jobs.append(to_job(company, raw))
        except (KeyError, ValidationError):
            logging.warning("Skipped a malformed Ashby job from %s", company.name)
    return jobs
