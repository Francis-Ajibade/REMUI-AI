import asyncio
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import httpx

from pipeline.analyzer import JobAnalysis, analyze, build_analyzer
from pipeline.db import (Agent, BatchRow, EventType, Preferences, applied_today, cleanup, finish_run,
                         finished_checks, job_key, latest_batch, load_preferences, load_waiting, log_event, save_job,
                         seen_fingerprints, start_batch, start_run, update_run)
from pipeline.master import evidence_ids, load_master
from pipeline.onboarding import FIELDS, STUDENT_ANYWHERE, dealbreakers
from pipeline.rank import (REMOTE_CHOICE, ScoredJob, avoid_reason, closed_reason, closing_date, date_reason,
                           filter_reason, fingerprint, match_percent, order_jobs)
from pipeline.settings import Company, Config, Env
from pipeline.sources import ashby, github, gnb, greenhouse, jobspy, jsearch, lever, reader
from pipeline.sources.job import Job


@dataclass
class RunLog:
    conn: sqlite3.Connection
    user_id: int
    run_id: str

    def event(self, agent: Agent, event_type: EventType, message: str, **extra) -> None:
        log_event(self.conn, self.user_id, agent, event_type, message, run_id=self.run_id, **extra)


async def get_changed(client: httpx.AsyncClient, url: str, etags: dict[str, str] | None) -> httpx.Response | None:
    """Fetch a url, or None if it is unchanged since its ETag."""
    headers = {"If-None-Match": etags[url]} if etags and url in etags else {}
    response = await client.get(url, headers=headers)
    if response.status_code == 304:
        return None
    response.raise_for_status()
    if etags is not None and response.headers.get("etag"):
        etags[url] = response.headers["etag"]
    return response


BOARDS = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby}


async def fetch_board(client: httpx.AsyncClient, company: Company, etags: dict[str, str] | None = None) -> list[Job]:
    board = BOARDS[company.board]
    response = await get_changed(client, board.URL.format(slug=company.slug), etags)
    return board.parse(company, response.json()) if response else []


async def fetch_watchlist(client: httpx.AsyncClient, config: Config, run: RunLog,
                          etags: dict[str, str] | None = None) -> list[Job]:
    jobs, failed = [], 0
    for company in config.watchlist:
        try:
            jobs += await fetch_board(client, company, etags)
        except (httpx.HTTPError, ValueError) as error:
            failed += 1
            run.event("fetcher", "failed", f"Could not read {company.name}'s board ({type(error).__name__})",
                      target=company.name)
        await asyncio.sleep(config.search.pause_between_companies_seconds)
    read = len(config.watchlist) - failed
    run.event("fetcher", "completed", f"Read {read} of {len(config.watchlist)} company boards: {len(jobs)} postings",
              detail={"boards_read": read, "boards_failed": failed, "postings": len(jobs)})
    return jobs


async def fetch_github(client: httpx.AsyncClient, config: Config, run: RunLog,
                       etags: dict[str, str] | None = None) -> list[Job]:
    jobs = []
    for feed in config.github_feeds:
        try:
            response = await get_changed(client, feed.url, etags)
            jobs += github.parse(feed, response.text) if response else []
        except (httpx.HTTPError, ValueError) as error:
            run.event("fetcher", "failed", f"Could not read {feed.name} ({type(error).__name__})", target=feed.name)
    run.event("fetcher", "completed", f"Read {len(config.github_feeds)} GitHub internship lists: {len(jobs)} rows",
              target="github", detail={"postings": len(jobs)})
    return jobs


READS_PER_CHECK = 20


async def read_postings(new_jobs: dict[str, Job], run: RunLog) -> None:
    """Read the full postings of new GitHub rows."""
    missing = sorted((key for key, job in new_jobs.items() if not job.description),
                     key=lambda key: new_jobs[key].posted_at, reverse=True)
    if not missing:
        return
    read = 0
    async with httpx.AsyncClient(timeout=60, headers={"User-Agent": USER_AGENT}) as client:
        for key in missing:
            job = new_jobs.pop(key)
            if read == READS_PER_CHECK:
                continue
            read += 1
            try:
                new_jobs[key] = job.model_copy(update={"description": await reader.read_page(client, job.url)})
            except httpx.HTTPError as error:
                run.event("fetcher", "failed", f"Could not read {job.title} at {job.company} "
                          f"({type(error).__name__})", target="reader")
    run.event("fetcher", "completed", f"Read {read} postings from the GitHub lists, "
              f"{len(missing) - read} left for the next check", target="reader",
              detail={"read": read, "left": len(missing) - read})


async def fetch_gnb(client: httpx.AsyncClient, run: RunLog) -> list[Job]:
    """Government of New Brunswick postings; failures are logged."""
    try:
        jobs = await gnb.fetch_jobs(client)
    except (httpx.HTTPError, ValueError) as error:
        run.event("fetcher", "failed",
                  f"Could not read the Government of New Brunswick jobs ({type(error).__name__})", target="gnb")
        return []
    run.event("fetcher", "completed", f"Read the Government of New Brunswick jobs: {len(jobs)} postings",
              target="gnb", detail={"postings": len(jobs)})
    return jobs


def search_terms(role_types: list[str]) -> str:
    titles = [title.strip() for field in role_types for title in FIELDS.get(field, field).split(",")]
    return " OR ".join(f'"{title}"' if " " in title else title for title in titles if title)


# Separate search for student roles so they get their own 50 results
STUDENT_WORDS = {
    "Software & development": ["software", "developer"],
    "Data & analytics": ["data"],
    "AI & machine learning": ["machine learning", "AI"],
    "IT & tech support": ["IT"],
    "Cybersecurity": ["security"],
    "QA & testing": ["QA"],
    "Cloud & DevOps": ["cloud", "DevOps"],
    "Junior developer": ["developer"],
}
STUDENT_HOURS = 31 * 24  # student roles are posted months ahead


def student_terms(role_types: list[str], today: date) -> str:
    """Quoted phrases joined by OR (bracket groups break Indeed and Glassdoor)."""
    words = list(dict.fromkeys(word for field in role_types for word in STUDENT_WORDS.get(field, [field])))
    summer = today.year + 1 if today.month >= 9 else today.year
    phrases = [f"{word} {kind}" for word in words for kind in ("intern", "co-op")] + [f"summer {summer}"]
    return " OR ".join(f'"{phrase}"' for phrase in phrases)


JSEARCH_WINDOW = "3days"
JSEARCH_FIRST_WINDOW = "month"
JSEARCH_FIRST_PAGES = 2


async def fetch_jsearch(client: httpx.AsyncClient, env: Env, preferences: Preferences, run: RunLog,
                        first_check: bool) -> list[Job]:
    if not env.jsearch_api_key:
        return []
    window = JSEARCH_FIRST_WINDOW if first_check else JSEARCH_WINDOW
    pages = JSEARCH_FIRST_PAGES if first_check else 1
    mode = "first check: last month" if first_check else "last 3 days"
    searches = [place for place in preferences.locations if place != REMOTE_CHOICE]
    jobs, quota_left = [], None
    for where in searches:
        try:
            result = await jsearch.search(client, env.jsearch_api_key, where, window, pages=pages)
            jobs += result.jobs
            quota_left = result.quota_left
        except (httpx.HTTPError, ValueError) as error:
            run.event("fetcher", "failed", f"JSearch search in {where} failed ({type(error).__name__})",
                      target="JSearch")
    run.event("fetcher", "completed", f"Searched JSearch in {len(searches)} places ({mode}): {len(jobs)} postings",
              detail={"places": len(searches), "postings": len(jobs), "quota_left": quota_left})
    return jobs


JOBSPY_SITES = ["indeed", "linkedin", "glassdoor"]
JOBSPY_RESULTS = 50


PAUSE = 5  # pause between searches (LinkedIn returns 429 otherwise)


async def fetch_jobspy(preferences: Preferences, run: RunLog, first_check: bool) -> list[Job]:
    hours_old = 31 * 24 if first_check else 72
    searches = {place: False for place in preferences.locations if place != REMOTE_CHOICE}
    if REMOTE_CHOICE in preferences.locations:
        searches["Canada"] = True
    student_places = ({**searches, "Canada": False} if preferences.student_anywhere == STUDENT_ANYWHERE
                      else searches)
    students_terms = student_terms(preferences.role_types, date.today())
    plan = ([("student roles", students_terms, STUDENT_HOURS, where, remote)
             for where, remote in student_places.items()]
            + [("roles", search_terms(preferences.role_types), hours_old, where, remote)
               for where, remote in searches.items()])
    jobs, students = [], 0
    for name, terms, hours, where, remote_only in plan:
        try:
            found, errors = await jobspy.search(JOBSPY_SITES, terms, where, JOBSPY_RESULTS, hours, remote_only)
            jobs += found
            students += len(found) if name == "student roles" else 0
            for site, error in errors.items():
                run.event("fetcher", "failed", f"{site} stopped early in {where} ({error[:80]})", target=site)
        except Exception as error:
            run.event("fetcher", "failed", f"jobspy search for {name} in {where} failed "
                      f"({type(error).__name__})", target="jobspy")
        await asyncio.sleep(PAUSE)
    per_site = Counter(job.source for job in jobs)
    run.event("fetcher", "completed", f"Searched {len(JOBSPY_SITES)} job sites in {len(searches)} places: "
              f"{len(jobs)} postings, {students} from the student search",
              detail={"places": len(searches), "postings": len(jobs), "student": students, "per_site": per_site})
    return jobs


USER_AGENT = "Remui/0.1 (personal job search tool)"


async def fetch_all(env: Env, config: Config, preferences: Preferences, run: RunLog, first_check: bool,
                    quick: bool = False, etags: dict[str, str] | None = None) -> list[Job]:
    """Fetch every source, or only boards and GitHub lists when quick."""
    async with httpx.AsyncClient(timeout=40, headers={"User-Agent": USER_AGENT}) as client:
        from_boards = await fetch_watchlist(client, config, run, etags)
        from_github = await fetch_github(client, config, run, etags)
        if quick:
            return from_boards + from_github
        from_gnb = await fetch_gnb(client, run)
        from_jsearch = await fetch_jsearch(client, env, preferences, run, first_check)
    from_jobspy = await fetch_jobspy(preferences, run, first_check)
    # direct sources first
    return from_boards + from_github + from_gnb + from_jsearch + from_jobspy


ANALYZER_AT_ONCE = 8


def ranked_waiting(conn: sqlite3.Connection, user_id: int, config: Config, now: datetime) -> list[ScoredJob]:
    """Every open waiting job, best first."""
    valid_ids = evidence_ids(load_master())
    today = now.astimezone(ZoneInfo(config.schedule.timezone)).date()
    items = []
    for job, saved in load_waiting(conn, user_id):
        analysis = JobAnalysis.model_validate(saved)
        closes_on = closing_date(job, analysis)
        if date_reason(job, config.search.max_posted_days, now) or closed_reason(closes_on, today):
            continue
        items.append(ScoredJob(job=job, analysis=analysis, match=match_percent(job, analysis, valid_ids),
                               closes_on=closes_on))
    return order_jobs(items, today)


BATCH_SIZE = 10
OPEN = ("shown", "tailored")


@dataclass
class Batch:
    number: int
    rows: list[BatchRow]
    goal_met: bool

    @property
    def done(self) -> int:
        return sum(row.status not in OPEN for row in self.rows)


def scored(rows: list[BatchRow], config: Config, now: datetime) -> list[ScoredJob]:
    """Batch jobs as ranked cards, best first."""
    valid_ids = evidence_ids(load_master())
    today = now.astimezone(ZoneInfo(config.schedule.timezone)).date()
    items = []
    for row in rows:
        analysis = JobAnalysis.model_validate(row.analysis)
        items.append(ScoredJob(job=row.job, analysis=analysis, match=match_percent(row.job, analysis, valid_ids),
                               closes_on=closing_date(row.job, analysis)))
    return order_jobs(items, today)


def current_batch(conn: sqlite3.Connection, user_id: int, config: Config, now: datetime,
                  force: bool = False) -> Batch:
    """The batch of 10 shared by web and Telegram; refills when every job is done."""
    preferences = load_preferences(conn, user_id)
    goal = (preferences.daily_goal or 0) if preferences else 0
    goal_met = bool(goal) and applied_today(conn, user_id, ZoneInfo(config.schedule.timezone)) >= goal
    number, rows = latest_batch(conn, user_id)
    if any(row.status in OPEN for row in rows) or (goal_met and not force):
        return Batch(number, rows, goal_met)
    picks = [fingerprint(item.job) for item in ranked_waiting(conn, user_id, config, now)[:BATCH_SIZE]]
    if not picks:
        return Batch(number, rows, goal_met)
    number = start_batch(conn, user_id, picks)
    log_event(conn, user_id, "manager", "progress", f"Batch {number}: {len(picks)} jobs ready",
              target="batch", detail={"batch": number, "jobs": len(picks)})
    return Batch(*latest_batch(conn, user_id), goal_met)


async def run_check(conn: sqlite3.Connection, env: Env, config: Config, user_id: int, quick: bool = False,
                    etags: dict[str, str] | None = None) -> list[ScoredJob]:
    """Run one check: fetch, filter, analyze and rank."""
    preferences = load_preferences(conn, user_id)
    if preferences is None:
        return []
    cleanup(conn)
    first_check = finished_checks(conn, user_id) == 0
    run_id = start_run(conn, user_id, "check", "fetching")
    run = RunLog(conn, user_id, run_id)
    run.event("manager", "started", "Started a quick check of the boards" if quick else "Started a check")
    try:
        postings = await fetch_all(env, config, preferences, run, first_check, quick, etags)
        update_run(conn, run_id, stage="filtering", counts={"fetched": len(postings)})
        now = datetime.now(timezone.utc)
        kept = [job for job in postings if filter_reason(job, preferences, config.search.max_posted_days, now) is None]
        unique: dict[str, Job] = {}
        for job in kept:
            unique.setdefault(fingerprint(job), job)
        seen = seen_fingerprints(conn, user_id, list(unique))
        new_jobs = {key: job for key, job in unique.items() if key not in seen}
        run.event("manager", "progress",
                  f"Kept {len(kept)} of {len(postings)} postings, {len(unique)} unique, {len(new_jobs)} new",
                  detail={"kept": len(kept), "unique": len(unique), "new": len(new_jobs)})
        await read_postings(new_jobs, run)
        update_run(conn, run_id, stage="analyzing", counts={"kept": len(kept), "unique": len(unique), "new": len(new_jobs)})
        master = load_master()
        valid_ids = evidence_ids(master)
        target_fields = {field: FIELDS.get(field, "") for field in preferences.role_types}
        breakers = dealbreakers(preferences)
        today = now.astimezone(ZoneInfo(config.schedule.timezone)).date()

        scored: list[ScoredJob] = []
        rereads = 0
        for job, saved in load_waiting(conn, user_id):
            analysis = JobAnalysis.model_validate(saved)
            closes_on = closing_date(job, analysis)
            if date_reason(job, config.search.max_posted_days, now) or closed_reason(closes_on, today):
                continue
            key = fingerprint(job)
            match = match_percent(job, analysis, valid_ids)
            fresh = unique.get(key)
            if match is None and fresh and len(fresh.description or "") > len(job.description or ""):
                new_jobs[key] = fresh
                rereads += 1
                continue
            scored.append(ScoredJob(job=job, analysis=analysis, match=match, closes_on=closes_on))
        if rereads:
            run.event("manager", "progress", f"Re-reading {rereads} waiting jobs that now have a fuller description")

        analyzer = build_analyzer(env)
        rejected = failed = 0
        last_error: Exception | None = None
        limit = asyncio.Semaphore(ANALYZER_AT_ONCE)

        async def read(key: str, job: Job) -> None:
            nonlocal rejected, failed, last_error
            async with limit:
                try:
                    analysis = await analyze(analyzer, job, master, target_fields, breakers)
                except Exception as error:
                    failed += 1
                    last_error = error
                    run.event("analyzer", "failed",
                              f"Could not read {job.title} at {job.company} ({type(error).__name__})",
                              target=f"job-{job_key(key)}", fingerprint=key)
                    return
            closes_on = closing_date(job, analysis)
            reason = avoid_reason(job, analysis, breakers) or closed_reason(closes_on, today)
            save_job(conn, user_id, key, job, analysis.model_dump(mode="json"), reason)
            if reason:
                rejected += 1
                run.event("verifier", "completed", f"Removed {job.title} at {job.company}: {reason}",
                          target=f"job-{job_key(key)}", fingerprint=key)
                return
            match = match_percent(job, analysis, valid_ids)
            shown = "match unknown" if match is None else f"match {match}%"
            run.event("analyzer", "completed", f"{job.title} at {job.company}: {shown}",
                      target=f"job-{job_key(key)}", fingerprint=key)
            scored.append(ScoredJob(job=job, analysis=analysis, match=match, closes_on=closes_on))

        await asyncio.gather(*(read(key, job) for key, job in new_jobs.items()))
        if new_jobs and failed == len(new_jobs) and last_error:
            raise last_error

        ranked = order_jobs(scored, today)
        update_run(conn, run_id, counts={"rejected": rejected, "failed": failed, "ranked": len(ranked)})
        finish_run(conn, run_id)
        run.event("manager", "completed", f"Check finished: {len(ranked)} jobs ready, {rejected} removed")
        return ranked
    except Exception as error:
        run.event("manager", "failed", f"Check stopped ({type(error).__name__})")
        finish_run(conn, run_id, "failed")
        raise

