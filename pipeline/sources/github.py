import json
import logging
import re
from datetime import datetime, timezone

from pydantic import ValidationError

from pipeline.settings import GithubFeed
from pipeline.sources.job import Job

LINK = re.compile(r"\]\((https?://[^)\s]+)\)")
TERM_SUFFIX = re.compile(r"\s*\([^)]*\)\s*$")  # "(Summer 2027)": Simplify's titles leave it out, so dedupe needs it gone
SAME_COMPANY = "↳"


def from_simplify(rows: list[dict]) -> list[Job]:
    jobs = []
    for raw in rows:
        if not raw.get("active") or not raw.get("is_visible", True):
            continue
        try:
            jobs.append(Job(
                source="github",
                source_id=str(raw["id"]),
                company=raw["company_name"].strip(),
                title=raw["title"].strip(),
                locations=[place.strip() for place in raw.get("locations") or [] if place.strip()],
                posted_at=datetime.fromtimestamp(raw["date_posted"], tz=timezone.utc),
                url=raw["url"],
            ))
        except (KeyError, TypeError, ValidationError):
            logging.warning("Skipped a malformed Simplify row")
    return jobs


def from_markdown(text: str) -> list[Job]:
    """Parse a markdown table of internships."""
    jobs, company = [], ""
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 5:
            continue
        name, title, place, apply, posted = cells
        if name != SAME_COMPANY:
            company = name
        links = LINK.findall(apply)
        if not links:
            continue
        try:
            posted_at = datetime.strptime(posted, "%b %d, %Y").replace(tzinfo=timezone.utc)
            jobs.append(Job(source="github", source_id=links[-1], company=company, title=TERM_SUFFIX.sub("", title),
                            locations=[place] if place else [], posted_at=posted_at, url=links[-1]))
        except (ValueError, ValidationError):
            logging.warning("Skipped a malformed internship table row")
    return jobs


def parse(feed: GithubFeed, text: str) -> list[Job]:
    if feed.format == "simplify_json":
        return from_simplify(json.loads(text))
    return from_markdown(text)
