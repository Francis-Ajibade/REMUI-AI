"""Startup outreach: founders and drafts for small startups."""

import re
import sqlite3
from collections.abc import Awaitable, Callable
from datetime import date
from functools import partial
from typing import Literal
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel

from pipeline import db
from pipeline.graph.nodes.research import build_researcher, run_agent
from pipeline.graph.prompts.founders import SYSTEM as FOUNDERS_SYSTEM, founders_input
from pipeline.graph.prompts.startup_note import SYSTEM as NOTE_SYSTEM, startup_note_input
from pipeline.graph.schemas import FoundStartup, Lead, Leads
from pipeline.master import Master
from pipeline.outreach import (NO_SOLICITING, Search, build_writer, checked_leads, github_links, lead_text,
                               linkedin_search, what_was_seen, with_profiles, write_drafts)
from pipeline.rank import squash, words
from pipeline.settings import Env
from pipeline.sources import reader

YC_LIST = "https://yc-oss.github.io/api/companies/all.json"
YC_PAGE = "https://www.ycombinator.com/companies/"
MAX_TEAM = 50
TINY_TEAM = 10
MAX_FOUNDERS = 2
ABOUT_CHARS = 1500
TRIES_PER_SLOT = 2
PLACES = {"Canada": "Canada", "Fully Remote": "Fully remote", "Partly Remote": "Partly remote"}
FIRST_TITLES = ("ceo", "cto")
FOUNDER = re.compile(r"\[([^\]\n]+)\]\(https://www\.ycombinator\.com/founders/[^)]+\)\s*\n\s*([^\n\[]+)")
EMAIL_IN_TEXT = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
INBOXES = ("careers", "jobs", "founders", "hello", "hi", "team", "contact", "info")
CONTACT_PATHS = ("", "/contact", "/about")

Read = Callable[[str], Awaitable[str]]


class Candidate(BaseModel):
    key: str
    name: str
    website: str
    about: str
    source: Literal["yc", "yours"]
    tags: list[str]
    yc_url: str | None = None


def site_domain(url: str) -> str:
    host = urlparse(url if "://" in url else "https://" + url).netloc.lower()
    return host.removeprefix("www.")


def skills_named(text: str, master: Master) -> list[str]:
    """Find the master skills named in a text."""
    found = []
    for skill in master.skills:
        name = re.sub(r"\s*\(.*\)", "", skill.name).strip()
        if name and re.search(rf"(?<![\w.+#]){re.escape(name)}(?![\w+#])", text, re.IGNORECASE):
            found.append(name)
    return found


def yc_candidate(company: dict, yours: bool = False) -> Candidate:
    regions = set(company.get("regions") or [])
    size = company.get("team_size") or 0
    tags = [tag for region, tag in PLACES.items() if region in regions]
    if "United States of America" in regions:
        tags.append("US")
    if size:
        tags.append(f"Tiny team ({size})" if size <= TINY_TEAM else f"{size} people")
    if company.get("batch"):
        tags.append(f"YC {company['batch']}")
    if yours:
        tags.append("Your list")
    about = "\n".join(filter(None, [company.get("one_liner"), company.get("long_description")]))
    return Candidate(key=f"yc-{company['slug']}", name=company["name"], website=company["website"],
                     about=about[:ABOUT_CHARS], source="yc", tags=tags, yc_url=YC_PAGE + company["slug"])


def yc_candidates(companies: list[dict], master: Master, skip: set[str]) -> list[Candidate]:
    """Pick small hiring YC startups in Canada or remote, best first."""
    picked = []
    for company in companies:
        size = company.get("team_size") or 0
        if (company.get("status") != "Active" or not company.get("isHiring") or not company.get("website")
                or not company.get("slug") or not 0 < size <= MAX_TEAM
                or not set(company.get("regions") or []) & PLACES.keys()
                or squash(company.get("name", "")) in skip):
            continue
        picked.append(yc_candidate(company))
    places = list(PLACES.values())
    return sorted(picked, key=lambda c: (next(i for i, tag in enumerate(places) if tag in c.tags),
                                         -len(skills_named(c.about, master))))


def founders_on_page(text: str) -> list[tuple[str, str]]:
    """Get the founders from a YC company page."""
    found: dict[str, str] = {}
    for name, title in FOUNDER.findall(text):
        found.setdefault(name.strip(), title.strip())

    def first(item: tuple[str, str]) -> int:
        title_words = words(item[1])
        return next((i for i, title in enumerate(FIRST_TITLES) if title in title_words), len(FIRST_TITLES))
    return sorted(found.items(), key=first)[:MAX_FOUNDERS]


def emails_on(pages: dict[str, str], website: str) -> list[tuple[str, str]]:
    """Find the company's addresses on its own pages."""
    domain = site_domain(website)
    found = []
    for url, text in pages.items():
        if not domain or NO_SOLICITING.search(text):
            continue
        for email in EMAIL_IN_TEXT.findall(text):
            email = email.lower().strip(".")
            host = email.split("@", 1)[1]
            if (host == domain or host.endswith("." + domain)) and (email, url) not in found:
                found.append((email, url))
    return found


def company_inbox(emails: list[tuple[str, str]]) -> tuple[str, str] | None:
    """Pick the best general inbox."""
    inboxes = [(INBOXES.index(e.split("@")[0]), e, url) for e, url in emails if e.split("@")[0] in INBOXES]
    return min(inboxes)[1:] if inboxes else None


def own_inboxes(name: str) -> set[str]:
    """Addresses that could be this person's own."""
    parts = [re.sub(r"[^a-z]", "", part) for part in name.lower().split()]
    parts = [part for part in parts if part]
    if not parts:
        return set()
    first, last = parts[0], parts[-1]
    return {first} if len(parts) == 1 else {first, f"{first}.{last}", f"{first}{last}", f"{first[0]}{last}"}


def with_emails(leads: list[Lead], emails: list[tuple[str, str]], inbox: tuple[str, str] | None) -> list[Lead]:
    """Give each founder an email: their own, else the company inbox once."""
    out = []
    for lead in leads:
        if not lead.public_email:
            mine = next(((e, url) for e, url in emails if e.split("@")[0] in own_inboxes(lead.name)), None)
            if mine is None and inbox is not None:
                mine, inbox = inbox, None
            if mine is not None:
                lead = lead.model_copy(update={"public_email": mine[0], "email_source_url": mine[1]})
        out.append(lead)
    return out


def ask_term(start_term: str | None, today: date) -> str:
    if start_term and start_term != "As soon as possible":
        return start_term
    if today.month >= 9:
        return f"Winter {today.year + 1} or Summer {today.year + 1}"
    return f"Summer {today.year} or Fall {today.year}"


async def load_yc() -> list[dict]:
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        response = await client.get(YC_LIST)
        response.raise_for_status()
        return response.json()


async def site_pages(website: str, read: Read) -> dict[str, str]:
    pages = {}
    for path in CONTACT_PATHS:
        url = website.rstrip("/") + path if path else website
        try:
            pages[url] = await read(url)
        except Exception:
            continue
    return pages


async def from_yc(candidate: Candidate, read: Read) -> tuple[list[Lead], dict[str, str]]:
    page = await read(candidate.yc_url or "")
    leads = [Lead(name=name, role=title, lead_type="founder_or_cto", source_url=candidate.yc_url or "",
                  why=f"{title} of {candidate.name}, listed on its Y Combinator page.")
             for name, title in founders_on_page(page)]
    return leads, await site_pages(candidate.website, read)


async def from_search(env: Env, name: str, read: Read, finder=None) -> tuple[Candidate, list[Lead], dict[str, str]]:
    """Find the founders of a startup that isn't on YC's list."""
    result = await run_agent(finder or await build_researcher(env, FOUNDERS_SYSTEM, FoundStartup),
                             founders_input(name))
    found: FoundStartup = result["structured_response"]
    search_text, search_urls, pages = what_was_seen(result["messages"])
    seen = squash(search_text + "\n" + "\n".join(pages.values()))
    leads = checked_leads(Leads(leads=found.founders), result["messages"])[:MAX_FOUNDERS]
    seen_sites = {site_domain(url) for url in [*search_urls, *pages]}
    website = found.website if found.website and site_domain(found.website) in seen_sites else ""
    tags = list(dict.fromkeys(p.tag for p in found.places if p.quote.strip() and squash(p.quote) in seen))
    site = await site_pages(website, read) if website else {}
    candidate = Candidate(key="own-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"), name=name,
                          website=website, about=(site.get(website) or "")[:ABOUT_CHARS], source="yours",
                          tags=[*tags, "Your list"])
    return candidate, leads, site


async def search_startup(conn: sqlite3.Connection, env: Env, master: Master, prefs: db.Preferences, user_id: int,
                         item: Candidate | str, read: Read, search: Search, writer, finder, today: date) -> bool:
    """Find founders, emails and drafts for one startup."""
    if isinstance(item, str):
        candidate, leads, pages = await from_search(env, item, read, finder)
    else:
        candidate = item
        leads, pages = await from_yc(item, read)
    school = master.education[0].institution if master.education else "their university"
    leads = await with_profiles(leads, candidate.name, school, search, need_role=False)
    emails = emails_on(pages, candidate.website)
    inbox = company_inbox(emails)
    leads = with_emails(leads, emails, inbox)
    saved = db.SavedStartup(**candidate.model_dump(), company_email=inbox[0] if inbox else None,
                            email_source_url=inbox[1] if inbox else None,
                            email_verified_on=today.isoformat() if inbox else None, searched_at="")
    if not db.save_startup(conn, user_id, saved):
        return False
    fingerprint = db.STARTUP_PREFIX + candidate.key
    term = ask_term(prefs.start_term, today)
    for lead in leads:
        lead_id = db.save_lead(conn, user_id, fingerprint, candidate.name, lead,
                               today.isoformat() if lead.public_email else None)
        if lead_id is None:
            continue
        email_allowed = lead.public_email is not None
        text = startup_note_input(candidate.name, candidate.about, lead_text(lead), term,
                                  master.profile.preferred_name, github_links(master), email_allowed)
        draft = await write_drafts(writer, env, master, NOTE_SYSTEM, text, email_allowed)
        if draft is None:
            db.log_event(conn, user_id, "writer", "failed", f"No draft for {lead.name}: it kept failing the checks",
                         target="startups")
            continue
        db.save_draft(conn, user_id, lead_id, "linkedin_note", draft.linkedin_note)
        if email_allowed and draft.email_body:
            db.save_draft(conn, user_id, lead_id, "email_draft", draft.email_body, draft.email_subject)
    return True


async def find_startups(conn: sqlite3.Connection, env: Env, master: Master, prefs: db.Preferences, user_id: int,
                        how_many: int, *, companies: list[dict] | None = None, read: Read | None = None,
                        search: Search | None = None, writer=None, finder=None,
                        today: date | None = None) -> list[str]:
    """Search new startups: your list first, then YC startups."""
    today = today or date.today()
    skip = db.contacted_companies(conn, user_id)
    companies = companies if companies is not None else await load_yc()
    by_name = {squash(c.get("name", "")): c for c in companies if c.get("slug") and c.get("website")}
    queue: list[Candidate | str] = [yc_candidate(by_name[squash(n)], yours=True) if squash(n) in by_name else n
                                    for n in prefs.startups if squash(n) not in skip]
    queue += yc_candidates(companies, master, skip | {squash(n) for n in prefs.startups})
    db.log_event(conn, user_id, "researcher", "started", f"Looking for founders at {min(how_many, len(queue))} "
                 "startups", target="startups")
    saved: list[str] = []
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        read = read or partial(reader.read_page, client)
        search = search or await linkedin_search(env)
        writer = writer or build_writer(env)
        for item in queue[:how_many * TRIES_PER_SLOT]:
            if len(saved) >= how_many:
                break
            name = item if isinstance(item, str) else item.name
            try:
                if await search_startup(conn, env, master, prefs, user_id, item, read, search, writer, finder, today):
                    saved.append(name)
            except Exception as error:  # log the type only
                db.log_event(conn, user_id, "researcher", "failed", f"Skipped {name} ({type(error).__name__})",
                             target="startups")
    db.log_event(conn, user_id, "researcher", "completed", f"Found founders at {len(saved)} startups",
                 target="startups")
    return saved
