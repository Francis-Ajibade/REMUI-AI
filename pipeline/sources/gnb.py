"""Government of New Brunswick jobs from its public Oracle Recruiting API."""

import asyncio
import html
import logging
import re
from datetime import datetime

import httpx
from pydantic import ValidationError

from pipeline.sources.greenhouse import html_to_text
from pipeline.sources.job import Job

HOST = "https://emgi.fa.ca3.oraclecloud.com"
API = f"{HOST}/hcmRestApi/resources/latest"
SITE = "CX_1001"
PAGE = 25
PAUSE = 0.5  # seconds between detail calls
MAX_PAGES = 8  # page limit
EMPLOYER = "Government of New Brunswick"
TEXT_FIELDS = ("ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr")


def list_url(offset: int) -> str:
    return (f"{API}/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations"
            f"&finder=findReqs;siteNumber={SITE},limit={PAGE},offset={offset},sortBy=POSTING_DATES_DESC")


def detail_url(job_id: str) -> str:
    return (f"{API}/recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
            f'&finder=ById;Id="{job_id}",siteNumber={SITE}')


def posting_url(job_id: str) -> str:
    return f"{HOST}/hcmUI/CandidateExperience/en/sites/{SITE}/job/{job_id}"


def employer(description_html: str) -> str:
    """The department named first in the posting, else the Government."""
    first = re.search(r"<(p|h[1-6]|div)[^>]*>(.*?)</\1>", description_html or "", re.S)
    name = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", first.group(2)))).strip() if first else ""
    return name if 3 <= len(name) <= 60 and "brunswick" in name.lower() else EMPLOYER


def closing_line(end: str | None) -> str:
    """Closing date line appended to the posting text."""
    if not end:
        return ""
    try:
        when = datetime.fromisoformat(end)
    except ValueError:
        return ""
    return f"\nClosing date: {when:%B} {when.day}, {when.year}"


def to_job(listed: dict, detail: dict) -> Job:
    job_id = str(listed["Id"])
    description_html = detail.get("ExternalDescriptionStr") or ""
    text = " ".join(html_to_text(detail.get(field) or "") for field in TEXT_FIELDS).strip()
    places = [listed.get("PrimaryLocation"), *(loc.get("Name") for loc in listed.get("secondaryLocations") or [])]
    return Job(
        source="gnb",
        source_id=job_id,
        company=employer(description_html),
        title=listed["Title"].strip(),
        locations=[place.strip() for place in places if place and place.strip()],
        posted_at=listed.get("PostedDate"),
        url=posting_url(job_id),
        description=(text + closing_line(detail.get("ExternalPostedEndDate"))) or None,
    )


async def fetch_jobs(client: httpx.AsyncClient) -> list[Job]:
    """All open postings with full text; failed details are skipped."""
    listed: list[dict] = []
    for page in range(MAX_PAGES):
        response = await client.get(list_url(page * PAGE))
        response.raise_for_status()
        items = response.json().get("items") or [{}]
        found = items[0].get("requisitionList") or []
        listed += found
        if len(found) < PAGE or len(listed) >= (items[0].get("TotalJobsCount") or 0):
            break
    jobs = []
    for raw in listed:
        try:
            response = await client.get(detail_url(str(raw["Id"])))
            response.raise_for_status()
            jobs.append(to_job(raw, (response.json().get("items") or [{}])[0]))
        except (KeyError, ValidationError, httpx.HTTPError) as error:
            logging.warning("Skipped a GNB posting (%s)", type(error).__name__)
        await asyncio.sleep(PAUSE)
    return jobs
