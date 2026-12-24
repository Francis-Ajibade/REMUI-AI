"""Lead finder and outreach drafts."""

import json
import re
import sqlite3
from collections.abc import Awaitable, Callable
from datetime import date
from urllib.parse import urlparse

from langchain_core.messages import AIMessage, SystemMessage, ToolMessage

from pipeline import db
from pipeline.graph.llm import chat_model, user_message
from pipeline.graph.nodes.research import URL, build_researcher, run_agent, same, tavily_search, text_of
from pipeline.graph.prompts.leads import SYSTEM as LEADS_SYSTEM, leads_input
from pipeline.graph.prompts.outreach import SYSTEM as DRAFT_SYSTEM, outreach_input
from pipeline.graph.schemas import Lead, Leads, OutreachDraft, Research
from pipeline.master import Master
from pipeline.rank import LEGAL_ENDINGS, squash, words
from pipeline.settings import Env
from pipeline.sources.job import Job
from pipeline.verify import NUMBER

MAX_LEADS = 3
NOTE_LIMIT = 195
EMAIL_WORDS = 140
DRAFT_TRIES = 2
LEAD_TIMEOUT = 180  # seconds
EMAIL = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")
NO_SOLICITING = re.compile(r"\b(no|not to|do not|don't) solicit|unsolicited", re.IGNORECASE)
REFERRAL = re.compile(r"\brefer(ral|rals|red|ring|s)?\b", re.IGNORECASE)
CHAT_NUMBERS = {"10", "15"}  # "a 10-minute chat", "a quick 15-minute chat"
CONTACT_DATA_SITES = ("datanyze.com", "zoominfo.com", "rocketreach.co", "apollo.io", "lusha.com", "contactout.com",
                      "signalhire.com", "leadiq.com", "seamless.ai")
ROLE_WORDS_NEEDED = 2
SMALL_WORDS = {"and", "the", "for", "with", "at", "of", "in", "on", "team"}
COMPANY_ENDINGS = LEGAL_ENDINGS | {"technologies", "technology", "group", "holdings", "canada"}

Search = Callable[[str], Awaitable[list[dict]]]


def what_was_seen(messages: list) -> tuple[str, set[str], dict[str, str]]:
    """Collect the search text, search URLs and read pages."""
    asked = {call["id"]: call["args"].get("url", "") for m in messages if isinstance(m, AIMessage)
             for call in m.tool_calls if call["name"] == "read_page"}
    searches, pages = [], {}
    for m in messages:
        if isinstance(m, ToolMessage) and m.name == "tavily_search":
            searches.append(text_of(m.content))
        elif isinstance(m, ToolMessage) and m.name == "read_page" and m.tool_call_id in asked:
            pages[same(asked[m.tool_call_id])] = text_of(m.content)
    search_text = "\n".join(searches)
    return search_text, {same(u) for u in URL.findall(search_text)}, pages


def checked_leads(found: Leads, messages: list) -> list[Lead]:
    """Keep only the people, links and emails that were really seen."""
    search_text, search_urls, pages = what_was_seen(messages)
    seen_text = squash(search_text + "\n" + "\n".join(pages.values()))
    kept: list[Lead] = []
    for lead in found.leads:
        if not lead.name.strip() or squash(lead.name) not in seen_text or lead.name in {k.name for k in kept}:
            continue
        linkedin = lead.linkedin_url
        if linkedin and ("linkedin.com/in/" not in linkedin or same(linkedin) not in search_urls):
            linkedin = None
        email, source = lead.public_email, lead.email_source_url
        page = pages.get(same(source or ""), "")
        if not (email and EMAIL.match(email) and email.lower() in page.lower() and not NO_SOLICITING.search(page)
                and not from_contact_data_site(source or "")):
            email, source = None, None
        kept.append(lead.model_copy(update={"linkedin_url": linkedin, "public_email": email,
                                            "email_source_url": source}))
    return kept[:MAX_LEADS]


def from_contact_data_site(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    return any(host == site or host.endswith("." + site) for site in CONTACT_DATA_SITES)


def person_name(name: str) -> str:
    return name.split(",")[0].strip()


def short_company(company: str) -> str:
    """Drop endings like Inc, Group or Technologies from a company name."""
    parts = company.replace(",", " ").replace(".", " ").split()
    while len(parts) > 1 and parts[-1].lower() in COMPANY_ENDINGS:
        parts.pop()
    return squash(" ".join(parts))


def search_results(text: str) -> list[dict]:
    try:
        return json.loads(text).get("results", [])
    except (ValueError, AttributeError):
        return []


def finder_results(messages: list) -> list[dict]:
    """Collect the results of the finder's searches."""
    return [result for m in messages if isinstance(m, ToolMessage) and m.name == "tavily_search"
            for result in search_results(text_of(m.content))]


def headline(content: str) -> str:
    found = re.search(r"Headline:\s*(.+)", content)
    return found.group(1) if found else content[:300]


def profile_match(lead: Lead, company: str, school: str, results: list[dict], need_role: bool = True) -> str | None:
    """Find the one LinkedIn profile that matches this person, or None."""
    role_words = words(lead.role) - words(company) - SMALL_WORDS
    needed = min(ROLE_WORDS_NEEDED, len(role_words))
    fits = set()
    for result in results:
        url, content, title = result.get("url") or "", result.get("content") or "", result.get("title") or ""
        first_line = content.split("\n", 1)[0]
        text, owner = squash(f"{title}\n{content}"), squash(f"{title}\n{first_line}")
        if ("linkedin.com/in/" not in url or squash(person_name(lead.name)) not in owner
                or short_company(company) not in text):
            continue
        if lead.lead_type == "alumni":
            if squash(school) in text:
                fits.add(same(url))
        elif not need_role or (needed and len(role_words & words(f"{title} {headline(content)}")) >= needed):
            fits.add(same(url))
    return fits.pop() if len(fits) == 1 else None


async def linkedin_search(env: Env) -> Search:
    """Search LinkedIn through Tavily."""
    tool = await tavily_search(env)

    async def search(query: str) -> list[dict]:
        found = await tool.ainvoke({"query": query, "include_domains": ["linkedin.com"], "max_results": 5})
        return search_results(found if isinstance(found, str) else text_of(found))
    return search


async def with_profiles(leads: list[Lead], company: str, school: str, search: Search,
                        need_role: bool = True, seen: list[dict] | None = None) -> list[Lead]:
    """Attach each person's matching LinkedIn profile, from the finder's results first."""
    out = []
    for lead in leads:
        link = profile_match(lead, company, school, seen or [], need_role)
        if link is None:
            try:
                link = profile_match(lead, company, school, await search(f"{person_name(lead.name)} {company}"),
                                     need_role)
            except Exception:
                link = None
        out.append(lead.model_copy(update={"linkedin_url": link}))
    return out


async def confirmed(leads: list[Lead], company: str, school: str, search: Search,
                    seen: list[dict] | None = None) -> list[Lead]:
    """Keep people with a LinkedIn profile or a public email."""
    return [lead for lead in await with_profiles(leads, company, school, search, seen=seen)
            if lead.linkedin_url or lead.public_email]


def draft_problems(draft: OutreachDraft, master: Master, allowed_numbers: set[str]) -> list[str]:
    bullets = {b.id: b for entry in [*master.experience, *master.projects] for b in entry.bullets}
    problems = []
    note, email = draft.linkedin_note, f"{draft.email_subject}\n{draft.email_body}"
    if len(note) > NOTE_LIMIT:
        problems.append(f"the LinkedIn note is {len(note)} characters; the limit is {NOTE_LIMIT}")
    if REFERRAL.search(note) or REFERRAL.search(email):
        problems.append("the first message must not mention a referral")
    if "—" in note or "—" in email:
        problems.append("no em dashes")
    if len(draft.email_body.split()) > EMAIL_WORDS:
        problems.append(f"the email is {len(draft.email_body.split())} words; the limit is {EMAIL_WORDS}")
    unknown = [i for i in draft.proof_ids if i not in bullets]
    if unknown:
        problems.append(f"{unknown[0]} is not a bullet in the master file")
    backed = allowed_numbers | {n for i in draft.proof_ids if i in bullets for n in NUMBER.findall(bullets[i].text)}
    invented = [n for n in NUMBER.findall(f"{note}\n{email}") if n not in backed]
    if invented:
        problems.append(f"{invented[0]} is not in the cited facts")
    return problems


def lead_text(lead: Lead) -> str:
    return f"{lead.name}, {lead.role}. {lead.why}"


def github_links(master: Master) -> list[str]:
    return [link for link in master.profile.links if "github.com" in link]


async def write_drafts(writer, env: Env, master: Master, system: str, text: str,
                       email_allowed: bool) -> OutreachDraft | None:
    """Write a draft, retrying once if it fails the checks."""
    allowed = CHAT_NUMBERS | set(NUMBER.findall(text))
    problems: list[str] = []
    for _ in range(DRAFT_TRIES):
        ask = text + ("\n\nFix these problems from the last try:\n" + "\n".join(f"- {p}" for p in problems)
                      if problems else "")
        draft = await writer.ainvoke([SystemMessage(system), user_message(master, env.writer_model, ask)])
        if not email_allowed:
            draft = draft.model_copy(update={"email_subject": "", "email_body": ""})
        problems = draft_problems(draft, master, allowed)
        if not problems:
            return draft
    return None


def build_writer(env: Env):
    return chat_model(env, env.writer_model, timeout=120).with_structured_output(OutreachDraft, method="json_schema")


async def find_leads(conn: sqlite3.Connection, env: Env, master: Master, user_id: int, fingerprint: str, job: Job,
                     finder=None, writer=None, search: Search | None = None) -> list[db.SavedLead]:
    """Find up to 3 people for a job and draft a note for each."""
    key = db.job_key(fingerprint)

    def say(agent: db.Agent, kind: db.EventType, message: str) -> None:
        db.log_event(conn, user_id, agent, kind, message, target=f"job-{key}", fingerprint=fingerprint)

    say("researcher", "started", f"Looking for people to contact at {job.company}")
    school = master.education[0].institution if master.education else "their university"
    result = await run_agent(finder or await build_researcher(env, LEADS_SYSTEM, Leads), leads_input(job, school))
    found = result["structured_response"]
    seen = checked_leads(found, result["messages"])
    if len(seen) < len(found.leads):
        say("verifier", "completed", f"Dropped {len(found.leads) - len(seen)} people who never appeared in what "
                                     "was actually found")
    leads = await confirmed(seen, job.company, school, search or await linkedin_search(env),
                            finder_results(result["messages"]))
    if len(leads) < len(seen):
        say("verifier", "completed", f"Dropped {len(seen) - len(leads)} people with no LinkedIn profile that matched "
                                     "their name, company and role")
    research = db.load_research(conn, fingerprint.split("|")[0], 30)
    research = Research.model_validate_json(research) if research else None
    writer = writer or build_writer(env)
    saved_ids = []
    for lead in leads:
        lead_id = db.save_lead(conn, user_id, fingerprint, job.company, lead,
                               date.today().isoformat() if lead.public_email else None)
        if lead_id is None:
            continue
        saved_ids.append(lead_id)
        text = outreach_input(job, lead_text(lead), research, master.profile.preferred_name, github_links(master),
                              lead.public_email is not None)
        draft = await write_drafts(writer, env, master, DRAFT_SYSTEM, text, lead.public_email is not None)
        if draft is None:
            say("writer", "failed", f"No draft for {lead.name}: it kept failing the checks")
            continue
        db.save_draft(conn, user_id, lead_id, "linkedin_note", draft.linkedin_note)
        if lead.public_email and draft.email_body:
            db.save_draft(conn, user_id, lead_id, "email_draft", draft.email_body, draft.email_subject)
    say("researcher", "completed", f"Found {len(saved_ids)} new people at {job.company}")
    return [lead for lead in db.load_outreach(conn, user_id) if lead.id in saved_ids]
