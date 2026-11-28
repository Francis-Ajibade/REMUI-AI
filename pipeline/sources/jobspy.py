import asyncio
from datetime import datetime, timezone

import pandas as pd
from jobspy import scrape_jobs
from pydantic import ValidationError

from pipeline.sources.job import Job

JOB_TYPES = {
    "fulltime": "Full-time",
    "parttime": "Part-time",
    "internship": "Internship",
    "contract": "Contract",
}


def text(value) -> str | None:
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return None
    cleaned = str(value).strip()
    return cleaned or None


def to_job(row: dict) -> Job:
    job_type = (text(row.get("job_type")) or "").split(",")[0].strip()
    posted = row.get("date_posted")
    posted_at = None
    if posted is not None and not pd.isna(posted):
        posted_at = datetime(posted.year, posted.month, posted.day, tzinfo=timezone.utc)
    location = text(row.get("location"))
    return Job(
        source=row["site"],
        source_id=str(row["id"]),
        company=text(row.get("company")) or "Unknown company",
        title=row["title"],
        locations=[location] if location else [],
        workplace="Remote" if row.get("is_remote") is True else None,
        employment=JOB_TYPES.get(job_type),
        posted_at=posted_at,
        url=text(row.get("job_url_direct")) or row["job_url"],
        description=text(row.get("description")),
    )


async def search(sites: list[str], terms: str, where: str, results: int, hours_old: int,
                 remote_only: bool = False) -> tuple[list[Job], dict[str, str]]:
    frame = await asyncio.to_thread(
        scrape_jobs, site_name=sites, search_term=terms, location=where, results_wanted=results,
        hours_old=hours_old, is_remote=remote_only, country_indeed="Canada", fetch_description=True, verbose=0,
    )
    jobs = []
    for row in frame.to_dict("records"):
        try:
            jobs.append(to_job(row))
        except (KeyError, TypeError, ValidationError):
            continue
    return jobs, frame.attrs.get("errors", {})
