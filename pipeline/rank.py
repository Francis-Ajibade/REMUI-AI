import re
from datetime import date, datetime, timezone

from pydantic import BaseModel

from pipeline.analyzer import JobAnalysis, Requirement
from pipeline.db import Preferences
from pipeline.graph.prompts.analyze import OUTSIDE_FIELDS
from pipeline.onboarding import STUDENT_ANYWHERE
from pipeline.sources.job import Job

REMOTE_CHOICE = "Remote (anywhere)"
DEV_FIELDS = {"Software & development", "Junior developer"}


def junior_dev(analysis: JobAnalysis) -> bool:
    """A junior developer role (web only, never sent to Telegram)."""
    return analysis.seniority == "junior" and analysis.matched_field in DEV_FIELDS


def words(text: str) -> set[str]:
    cleaned = text.lower().replace("-", " ").replace("/", " ")
    return {word.strip(".") for word in re.findall(r"[a-z0-9+#.]+", cleaned)} - {""}


def leave_out_reason(title: str, leave_out: list[str]) -> str | None:
    title_words = words(title)
    for entry in leave_out:
        entry_words = words(entry)
        if entry_words and entry_words <= title_words:
            return f"title has '{entry}'"
    return None


PROVINCES = {"nl": "Newfoundland and Labrador", "pe": "Prince Edward Island", "ns": "Nova Scotia",
             "nb": "New Brunswick", "qc": "Quebec", "on": "Ontario", "mb": "Manitoba", "sk": "Saskatchewan",
             "ab": "Alberta", "bc": "British Columbia", "yt": "Yukon", "nt": "Northwest Territories", "nu": "Nunavut"}


def is_remote(job: Job) -> bool:
    if job.workplace is not None:
        return job.workplace == "Remote"
    return "remote" in words(" ".join([job.title, *job.locations]))


def province_wide(place: str) -> set[str]:
    """Province code for a province-wide location, else empty."""
    found = words(place)
    for code, name in PROVINCES.items():
        if found - {"canada"} in ({code}, words(name), words(name) | {code}):
            return {code}
    return set()


def location_reason(job: Job, locations: list[str]) -> str | None:
    if not job.locations:
        return None
    place_words = words(" ".join(job.locations))
    provinces = set().union(*(province_wide(place) for place in job.locations))
    for choice in locations:
        if choice == REMOTE_CHOICE:
            if is_remote(job) and not us_only(job):
                return None
        elif words(choice.split(",")[0]) <= place_words:
            return None
        elif provinces & words(choice.split(",")[-1]):  # province-wide posting in one of my provinces
            return None
    return f"not in your locations ({'; '.join(job.locations)})"


def date_reason(job: Job, max_days: int, now: datetime) -> str | None:
    if job.posted_at is None:
        return "no posting date"
    posted = job.posted_at if job.posted_at.tzinfo else job.posted_at.replace(tzinfo=timezone.utc)
    age = now - posted
    if age.days > max_days:
        return f"posted {age.days} days ago (the limit is {max_days})"
    return None


STUDENT_TITLE_WORDS = {"intern", "interns", "internship", "coop", "student", "students", "summer"}
CANADA_WORDS = {"canada", "on", "qc", "bc", "ab", "mb", "sk", "ns", "nb", "nl", "pe"}


def student_role(job: Job) -> bool:
    title = words(job.title)
    return bool(title & STUDENT_TITLE_WORDS) or {"co", "op"} <= title


def in_canada(job: Job) -> bool:
    place_words = words(" ".join(job.locations))
    return bool(place_words & CANADA_WORDS) or any(words(name) <= place_words for name in PROVINCES.values())


US_WORDS = {"us", "u.s", "usa", "states", "ca", "california"}


def us_only(job: Job) -> bool:
    return bool(words(" ".join(job.locations)) & US_WORDS) and not in_canada(job)


def filter_reason(job: Job, preferences: Preferences, max_days: int, now: datetime) -> str | None:
    anywhere = preferences.student_anywhere == STUDENT_ANYWHERE and student_role(job) and in_canada(job)
    return (
        leave_out_reason(job.title, preferences.hidden_title_words)
        or (None if anywhere else location_reason(job, preferences.locations))
        or date_reason(job, max_days, now)
    )


def squash(text: str) -> str:
    return " ".join(text.lower().split())


def posting_text(job: Job) -> str:
    return squash(f"{job.title}\n{job.description or ''}")


def in_posting(job: Job, quote: str, text: str | None = None) -> bool:
    """True if the quote is in the posting; pass `text` to reuse a cleaned posting."""
    cleaned = squash(quote)
    return bool(cleaned) and cleaned in (text if text is not None else posting_text(job))


RETURN_PHRASES = ("returning to school", "return to school", "returning to studies", "return to studies",
                  "returning to your studies", "return to your studies", "returning to full-time studies",
                  "return to full-time studies", "returning to university", "return to university")


def returning_to_school(job: Job) -> bool:
    """True if the posting requires returning to school."""
    text = posting_text(job)
    return any(phrase in text for phrase in RETURN_PHRASES)


def avoid_reason(job: Job, analysis: JobAnalysis, dealbreakers: dict[str, str]) -> str | None:
    allowed = set(dealbreakers) | {OUTSIDE_FIELDS}
    for hit in analysis.avoid_hits:
        if hit.avoid in allowed and in_posting(job, hit.quote):
            return f'{hit.avoid}: "{" ".join(hit.quote.split())}"'
    return None


def closing_date(job: Job, analysis: JobAnalysis) -> date | None:
    if analysis.closing and in_posting(job, analysis.closing.quote):
        return analysis.closing.closes_on
    return None


SEASON_IN_TITLE = re.compile(r"\b(summer|fall|winter|spring)\b\W*(20\d\d)?", re.IGNORECASE)


def start_term(job: Job, analysis: JobAnalysis) -> str | None:
    """Work term, e.g. 'Summer 2027', from a quoted term or the title."""
    term = analysis.start_term
    if term and in_posting(job, term.quote):
        season, year = term.season, term.year
    else:
        found = SEASON_IN_TITLE.search(job.title)
        if not found:
            return None
        season, year = found.group(1).lower(), found.group(2)
    return f"{season.title()} {year}" if year else season.title()


LEGAL_ENDINGS = {"inc", "ltd", "limited", "corp", "corporation", "llc", "co", "company"}


def fingerprint(job: Job) -> str:
    company = words(job.company) - LEGAL_ENDINGS
    if company <= {"unknown"}:
        return f"{job.source}:{job.source_id}"
    title = words(job.title) - company
    return " ".join(sorted(company)) + "|" + " ".join(sorted(title))


WEIGHTS = {"must": 2, "nice": 1}
CREDIT = {"strong": 1.0, "partial": 0.5, "missing": 0.0}


def checked_status(requirement: Requirement, valid_ids: set[str]) -> str:
    if requirement.status in ("strong", "partial"):
        cited = requirement.evidence_ids
        if not cited or any(evidence_id not in valid_ids for evidence_id in cited):
            return "missing"
    return requirement.status


def counted_requirements(job: Job, analysis: JobAnalysis) -> list[Requirement]:
    text = posting_text(job)
    return [r for r in analysis.requirements if r.status != "ignore" and in_posting(job, r.quote, text)]


def match_percent(job: Job, analysis: JobAnalysis, valid_ids: set[str]) -> int | None:
    counted = counted_requirements(job, analysis)
    if not counted:
        return None
    total = sum(WEIGHTS[r.importance] for r in counted)
    earned = sum(WEIGHTS[r.importance] * CREDIT[checked_status(r, valid_ids)] for r in counted)
    return round(100 * earned / total)


RELEVANT_MATCH = 50
CLOSING_SOON_DAYS = 7


class ScoredJob(BaseModel):
    job: Job
    analysis: JobAnalysis
    match: int | None
    closes_on: date | None


def closed_reason(closes_on: date | None, today: date) -> str | None:
    if closes_on and closes_on < today:
        return f"closed on {closes_on:%b %d}"
    return None


def closing_soon(item: ScoredJob, today: date) -> bool:
    return item.closes_on is not None and (item.closes_on - today).days <= CLOSING_SOON_DAYS


def order_jobs(items: list[ScoredJob], today: date) -> list[ScoredJob]:
    relevant = [item for item in items if item.match is not None and item.match >= RELEVANT_MATCH]
    others = [item for item in items if item.match is None or item.match < RELEVANT_MATCH]
    urgent = [item for item in relevant if closing_soon(item, today)]
    rest = [item for item in relevant if not closing_soon(item, today)]
    urgent.sort(key=lambda item: (item.closes_on, -item.match))
    rest.sort(key=lambda item: -item.match)
    others.sort(key=lambda item: -(item.match if item.match is not None else -1))
    return urgent + rest + others


STRONG_MATCH = 70
LARGE_EMPLOYERS = {"Large tech companies", "Established organizations"}
GRAD_WORDS = {"grad", "graduate", "graduates"}


def green_flags(item: ScoredJob, term: str) -> list[str]:
    """Reasons to alert on a job right away."""
    job, analysis = item.job, item.analysis
    flags = []
    if start_term(job, analysis) == term:
        flags.append(term)
    if words(job.title) & GRAD_WORDS:
        flags.append("New grad")
    if analysis.employment == "Part-time" and is_remote(job):
        flags.append("Part-time remote")
    if student_role(job) and (job.company_type or analysis.company_type) in LARGE_EMPLOYERS:
        flags.append("Large employer")
    if item.match is not None and item.match >= STRONG_MATCH:
        flags.append(f"Strong match {item.match}%")
    return flags
