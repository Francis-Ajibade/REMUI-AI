from datetime import date
from html import escape
from urllib.parse import quote

from pipeline.analyzer import JobAnalysis, Requirement
from pipeline.db import Preferences, SavedLead
from pipeline.rank import (RELEVANT_MATCH, ScoredJob, checked_status, closing_soon, counted_requirements,
                           returning_to_school, start_term)
from pipeline.sources.job import Job


def days_text(days: int) -> str:
    return f"{days} day{'s' if days != 1 else ''}"


def place_line(item: ScoredJob, today: date) -> str:
    job, analysis = item.job, item.analysis
    place = job.locations[0] if job.locations else "Location not stated"
    if len(job.locations) > 1:
        place += f" +{len(job.locations) - 1} more"
    parts = [place]
    workplace = analysis.workplace if analysis.workplace != "unknown" else job.workplace
    if workplace:
        parts.append(workplace)
    if job.posted_at:
        days = (today - job.posted_at.date()).days
        parts.append("posted today" if days <= 0 else f"posted {days_text(days)} ago")
    return " · ".join(parts)


def closing_line(item: ScoredJob, today: date) -> str | None:
    if item.closes_on is None:
        return None
    relevant = item.match is not None and item.match >= RELEVANT_MATCH
    if relevant and closing_soon(item, today):
        days = (item.closes_on - today).days
        return "⏰ Closes today" if days == 0 else f"⏰ Closes in {days_text(days)} ({item.closes_on:%b %-d})"
    return f"Closes {item.closes_on:%b %-d}"


def mismatch(value: str, chosen: list[str]) -> str | None:
    if value == "unknown" or not chosen or value in chosen:
        return None
    options = chosen[0] if len(chosen) == 1 else f"{', '.join(chosen[:-1])} or {chosen[-1]}"
    return f"{value}, you chose {options}"


def notes(item: ScoredJob, preferences: Preferences) -> list[str]:
    analysis = item.analysis
    found = [mismatch(analysis.workplace, preferences.arrangements),
             mismatch(analysis.employment, preferences.job_types),
             mismatch(analysis.company_type, preferences.company_types)]
    if item.match is None:
        found.append("No requirements could be checked, open the posting to read it")
    if returning_to_school(item.job):
        found.append("Asks you to return to school after the term: the resume will show the 2028 graduation date")
    return [note for note in found if note]


MARKS = {"strong": "✅", "partial": "🟡", "missing": "❌"}


def requirement_line(requirement: Requirement, valid_ids: set[str]) -> str:
    status = checked_status(requirement, valid_ids)
    skill = escape(requirement.skill)
    if status == "strong":
        return f"{MARKS[status]} {skill} ({', '.join(requirement.evidence_ids)})"
    if status == "partial":
        return f"{MARKS[status]} {skill}: {escape(requirement.reason)}"
    return f"{MARKS[status]} {skill} ({requirement.importance})"


def job_card(item: ScoredJob, preferences: Preferences, valid_ids: set[str], today: date) -> str:
    job = item.job
    headline = "Match unknown" if item.match is None else f"Match {item.match}%"
    if item.analysis.sponsorship == "offered":
        headline += " · 🔵 Sponsors"
    term = start_term(job, item.analysis)
    if term:
        headline += f" · {term}"
    lines = [f"<b>{escape(job.title)}</b> · {escape(job.company)}", escape(place_line(item, today)), headline]
    closing = closing_line(item, today)
    if closing:
        lines.append(closing)
    lines += [f"Note: {escape(note)}" for note in notes(item, preferences)]
    counted = sorted(counted_requirements(job, item.analysis), key=lambda r: r.importance != "must")
    if counted:
        lines.append("")
        lines += [requirement_line(r, valid_ids) for r in counted]
    return "\n".join(lines)


def alert_text(item: ScoredJob, flags: list[str], preferences: Preferences, valid_ids: set[str],
               today: date) -> str:
    return f"🟢 <b>New:</b> {escape(' · '.join(flags))}\n\n{job_card(item, preferences, valid_ids, today)}"


def details_text(job: Job, analysis: JobAnalysis) -> str:
    years = analysis.years_required if analysis.years_required is not None else "not stated"
    lines = [f"<b>{escape(job.title)}</b> · {escape(job.company)}",
             f"Locations: {escape('; '.join(job.locations) or 'not stated')}",
             f"Fit: {escape(analysis.field_fit_reason)}",
             f"Seniority: {analysis.seniority} · Years required: {years} · Source: {job.source}"]
    for r in counted_requirements(job, analysis):
        lines.append(f"\n<b>{escape(r.skill)}</b> ({r.importance}, {r.status})\n"
                     f"\"{escape(r.quote)}\"\n{escape(r.reason)}")
    return "\n".join(lines)


def applied_reply(applied: int, goal: int) -> str:
    done = " Goal reached for today." if applied >= goal else ""
    return f"Applied. {applied} of {goal} today.{done}"


def tailoring_started(job: Job) -> str:
    return f"Tailoring {job.title} at {job.company}. This takes a few minutes."


def tailored_caption(job: Job, rounds: int) -> str:
    return f"Resume for {job.title} at {job.company}. {rounds} round{'s' if rounds != 1 else ''}."


# quick answers shown beside the text box (free text also accepted)
ANSWER_CHOICES = {"gap": [("Have it", "have_it"), ("Learning", "learning"), ("No", "no")],
                  "tool": [("Yes", "yes"), ("No", "no")],
                  "stretch": [("I can defend it", "yes"), ("Change it", "no")],
                  "disagreement": [("Keep the writer's", "keep"), ("Take the reviewer's", "take")],
                  "metric": []}

WEB_URL = "http://localhost:5173"


def questions_waiting(job: Job, count: int, key: str) -> str:
    """Tell the phone that questions are waiting on the web."""
    plural = "s" if count != 1 else ""
    return (f"{job.title} at {job.company}: round 1 is done. {count} question{plural} waiting for you in Remui.\n"
            f"{WEB_URL}/resume?job={key}")


def approval_card(job: Job) -> str:
    return (f"Happy with the resume for {job.title} at {job.company}?\n"
            "Approve saves it as the version you'll apply with. Rewrite runs one more pass.")


def linkedin_people_search(name: str, company: str) -> str:
    """Build a LinkedIn people search link."""
    return "https://www.linkedin.com/search/results/people/?keywords=" + quote(f"{name} {company}")


def lead_message(lead: SavedLead) -> str:
    """Format one lead and their drafts."""
    lines = [f"<b>{escape(lead.name)}</b> · {escape(lead.role)}", escape(lead.why)]
    lines.append(f"LinkedIn: {escape(lead.linkedin_url)}" if lead.linkedin_url
                 else f"Find on LinkedIn: {escape(linkedin_people_search(lead.name, lead.company))}")
    if lead.public_email:
        lines.append(f"Email: {escape(lead.public_email)} (published on {escape(lead.email_source_url or '')})")
    for draft in lead.drafts:
        label = "Connection note" if draft.channel == "linkedin_note" else f"Email: {escape(draft.subject)}"
        lines += ["", f"<i>{label}</i>", f"<code>{escape(draft.body)}</code>"]
    return "\n".join(lines)


def leads_summary(company: str, count: int) -> str:
    if count == 0:
        return f"Found nobody I could confirm at {company}. Try again later or look on LinkedIn yourself."
    return (f"{count} {'person' if count == 1 else 'people'} at {company}. Nothing is sent: copy a note, send it "
            f"yourself, then mark it sent on {WEB_URL}/outreach")
