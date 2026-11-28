import logging

import httpx
from pydantic import BaseModel, SecretStr, ValidationError

from pipeline.sources.job import Job

URL = "https://jsearch.p.rapidapi.com/search-v2"
HOST = "jsearch.p.rapidapi.com"

EMPLOYMENT = {
    "FULLTIME": "Full-time",
    "PARTTIME": "Part-time",
    "INTERN": "Internship",
    "CONTRACTOR": "Contract",
}


def to_job(raw: dict) -> Job:
    region = ", ".join(part for part in [raw.get("job_city"), raw.get("job_state"), raw.get("job_country")] if part)
    places = [raw.get("job_location") or "", region]
    kinds = [EMPLOYMENT[kind] for kind in raw.get("job_employment_types") or [] if kind in EMPLOYMENT]
    return Job(
        source="jsearch",
        source_id=raw["job_id"],
        company=(raw.get("employer_name") or "").strip() or "Unknown company",
        title=raw["job_title"].strip(),
        locations=[place for place in places if place],
        workplace="Remote" if raw.get("job_is_remote") else None,
        employment=kinds[0] if kinds else None,
        posted_at=raw.get("job_posted_at_datetime_utc"),
        url=raw.get("job_apply_link") or raw["job_google_link"],
        description=(raw.get("job_description") or "").strip() or None,
    )


class SearchResult(BaseModel):
    jobs: list[Job]
    quota_left: int | None
    quota_limit: int | None


def read_quota(response: httpx.Response, name: str) -> int | None:
    value = response.headers.get(name)
    return int(value) if value and value.isdigit() else None


async def search(
    client: httpx.AsyncClient,
    api_key: SecretStr,
    where: str,
    date_posted: str,
    country: str = "ca",
    keywords: str = "tech",
    pages: int = 1,
) -> SearchResult:
    query = f"{keywords} jobs in {where}"
    response = await client.get(
        URL,
        params={"query": query, "num_pages": pages, "country": country, "date_posted": date_posted},
        headers={"x-rapidapi-key": api_key.get_secret_value(), "x-rapidapi-host": HOST},
    )
    response.raise_for_status()
    data = response.json().get("data") or []
    raws = data.get("jobs", []) if isinstance(data, dict) else data
    jobs = []
    for raw in raws:
        try:
            jobs.append(to_job(raw))
        except (KeyError, ValidationError):
            logging.warning("Skipped a malformed JSearch job")
    return SearchResult(
        jobs=jobs,
        quota_left=read_quota(response, "x-ratelimit-requests-remaining"),
        quota_limit=read_quota(response, "x-ratelimit-requests-limit"),
    )
