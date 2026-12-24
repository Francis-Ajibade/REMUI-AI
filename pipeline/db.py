import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from pipeline.graph.schemas import Lead
from pipeline.sources.job import Job

DB_PATH = Path("data/pipeline.db")

JobStatus = Literal["analyzed", "shown", "skipped", "tailored", "applied", "rejected"]
Agent = Literal["manager", "fetcher", "analyzer", "researcher", "verifier", "writer", "reviewer",
                "coach", "tracker", "you"]
EventType = Literal["started", "progress", "completed", "handoff", "waiting", "resumed", "failed"]
RunStatus = Literal["running", "waiting", "completed", "failed"]


class Preferences(BaseModel):
    role_types: list[str] = []
    job_types: list[str] = []
    locations: list[str] = []
    arrangements: list[str] = []
    company_types: list[str] = []
    work_authorization: str | None = None
    hidden_title_words: list[str] = []
    avoid: list[str] = []
    max_years: int | Literal["No limit"] | None = None
    daily_goal: int | None = None
    student_anywhere: str | None = None
    career_stage: str | None = None
    start_term: str | None = None
    reach: list[str] = []
    target: list[str] = []
    startups: list[str] = []


EVENTS_TABLE = """CREATE TABLE IF NOT EXISTS {name} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            run_id TEXT REFERENCES runs(id),
            agent TEXT NOT NULL CHECK (agent IN ('manager', 'fetcher', 'analyzer', 'researcher', 'verifier',
                                                 'writer', 'reviewer', 'coach', 'tracker', 'you')),
            type TEXT NOT NULL CHECK (type IN ('started', 'progress', 'completed', 'handoff',
                                               'waiting', 'resumed', 'failed')),
            target TEXT,
            message TEXT NOT NULL,
            fingerprint TEXT,
            detail TEXT NOT NULL DEFAULT '{{}}',
            at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""


def add_researcher(conn: sqlite3.Connection) -> None:
    """Migration: allow agent 'researcher' in events."""
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'events'").fetchone()[0]
    if "'researcher'" in sql:
        return
    with conn:
        conn.execute("DROP INDEX IF EXISTS events_by_run")
        conn.execute(EVENTS_TABLE.format(name="events_new"))
        conn.execute("INSERT INTO events_new SELECT id, user_id, run_id, agent, type, target, message, "
                     "fingerprint, detail, at FROM events")
        conn.execute("DROP TABLE events")
        conn.execute("ALTER TABLE events_new RENAME TO events")


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS preferences (
            user_id INTEGER PRIMARY KEY,
            data TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS jobs (
            user_id INTEGER NOT NULL,
            fingerprint TEXT NOT NULL,
            source TEXT NOT NULL,
            source_id TEXT NOT NULL,
            status TEXT NOT NULL
                CHECK (status IN ('analyzed', 'shown', 'skipped', 'tailored', 'applied', 'rejected')),
            data TEXT NOT NULL,
            analysis TEXT NOT NULL,
            rejected_reason TEXT,
            first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, fingerprint)
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            fingerprint TEXT NOT NULL,
            company TEXT NOT NULL,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            stage TEXT NOT NULL DEFAULT 'drafting'
                CHECK (stage IN ('drafting', 'ready', 'applied', 'interviewing',
                                 'offer', 'rejected', 'withdrawn', 'archived')),
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            applied_at TEXT,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (user_id, fingerprint)
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            application_id INTEGER REFERENCES applications(id),
            kind TEXT NOT NULL CHECK (kind IN ('resume', 'cover_letter', 'email')),
            format TEXT NOT NULL CHECK (format IN ('pdf', 'docx', 'txt')),
            storage_key TEXT NOT NULL UNIQUE,
            sha256 TEXT NOT NULL,
            saved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('check', 'tailor')),
            status TEXT NOT NULL DEFAULT 'running'
                CHECK (status IN ('running', 'waiting', 'completed', 'failed')),
            stage TEXT,
            summary TEXT NOT NULL DEFAULT '{}',
            started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            finished_at TEXT
        )"""
    )
    conn.execute(
        EVENTS_TABLE.format(name="events")
    )
    add_researcher(conn)
    conn.execute("CREATE INDEX IF NOT EXISTS events_by_run ON events (run_id, id)")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS research (
            company TEXT PRIMARY KEY,
            data TEXT NOT NULL,
            saved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS answers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            fingerprint TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('gap', 'tool', 'metric', 'stretch', 'disagreement')),
            about TEXT NOT NULL,
            entry_id TEXT,
            line TEXT,
            ask TEXT NOT NULL,
            reply TEXT NOT NULL,
            at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS job_skills (
            user_id INTEGER NOT NULL,
            job TEXT NOT NULL,
            category TEXT NOT NULL
                CHECK (category IN ('technical', 'certification', 'academic', 'experience', 'soft', 'other')),
            name TEXT NOT NULL,
            saved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, job, category, name)
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS companies (
            user_id INTEGER NOT NULL,
            key TEXT NOT NULL,
            section TEXT CHECK (section IN ('dream', 'target', 'local', 'remote')),
            merged_into TEXT,
            analyzed_at TEXT,
            analysis TEXT,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, key)
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS outreach_leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            fingerprint TEXT NOT NULL,
            company TEXT NOT NULL,
            person_name TEXT NOT NULL,
            role_title TEXT NOT NULL,
            lead_type TEXT NOT NULL,
            source_url TEXT NOT NULL,
            why TEXT NOT NULL,
            linkedin_url TEXT,
            public_email TEXT,
            email_source_url TEXT,
            email_verified_on TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (user_id, fingerprint, person_name),
            CHECK (public_email IS NULL OR (email_source_url IS NOT NULL AND email_verified_on IS NOT NULL))
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS outreach_drafts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            lead_id INTEGER NOT NULL REFERENCES outreach_leads(id),
            channel TEXT NOT NULL CHECK (channel IN ('linkedin_note', 'email_draft')),
            subject TEXT NOT NULL DEFAULT '',
            body TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'sent', 'replied', 'skipped')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS poll_state (
            url TEXT PRIMARY KEY,
            etag TEXT NOT NULL,
            checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS startups (
            user_id INTEGER NOT NULL,
            key TEXT NOT NULL,
            name TEXT NOT NULL,
            website TEXT NOT NULL,
            about TEXT NOT NULL,
            source TEXT NOT NULL CHECK (source IN ('yc', 'yours')),
            tags TEXT NOT NULL DEFAULT '[]',
            yc_url TEXT,
            company_email TEXT,
            email_source_url TEXT,
            email_verified_on TEXT,
            searched_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, key),
            CHECK (company_email IS NULL OR (email_source_url IS NOT NULL AND email_verified_on IS NOT NULL))
        )"""
    )
    add_batch_columns(conn)
    add_skill_reqs(conn)
    return conn


class SavedCompany(BaseModel):
    section: str | None = None  # None means automatic
    merged_into: str | None = None
    analyzed_at: str | None = None  # stored in UTC
    analysis: str | None = None


def load_companies(conn: sqlite3.Connection, user_id: int) -> dict[str, SavedCompany]:
    """Companies with a saved Move, merge or analysis."""
    rows = conn.execute("SELECT key, section, merged_into, analyzed_at, analysis FROM companies WHERE user_id = ?",
                        (user_id,)).fetchall()
    return {key: SavedCompany(section=section, merged_into=merged, analyzed_at=at, analysis=analysis)
            for key, section, merged, at, analysis in rows}


def save_analysis(conn: sqlite3.Connection, user_id: int, key: str, analysis: str) -> None:
    with conn:
        conn.execute("INSERT OR IGNORE INTO companies (user_id, key) VALUES (?, ?)", (user_id, key))
        conn.execute("UPDATE companies SET analysis = ?, analyzed_at = CURRENT_TIMESTAMP, "
                     "updated_at = CURRENT_TIMESTAMP WHERE user_id = ? AND key = ?", (analysis, user_id, key))


def first_seen(conn: sqlite3.Connection, user_id: int) -> dict[str, str]:
    """Job key -> first seen time (UTC)."""
    rows = conn.execute("SELECT fingerprint, first_seen_at FROM jobs WHERE user_id = ?", (user_id,)).fetchall()
    return {job_key(fp): seen for fp, seen in rows}


def set_company(conn: sqlite3.Connection, user_id: int, key: str, column: Literal["section", "merged_into"],
                value: str | None) -> None:
    with conn:
        conn.execute("INSERT OR IGNORE INTO companies (user_id, key) VALUES (?, ?)", (user_id, key))
        # column is a Literal, safe to format
        conn.execute(f"UPDATE companies SET {column} = ?, updated_at = CURRENT_TIMESTAMP "
                     "WHERE user_id = ? AND key = ?", (value, user_id, key))


Category = Literal["technical", "certification", "academic", "experience", "soft", "other"]


SkillRow = tuple[str, str, str, list[int]]  # (job key, category, name, requirement numbers)


def save_job_skills(conn: sqlite3.Connection, user_id: int, rows: list[SkillRow]) -> None:
    """Save skill rows; duplicates are ignored."""
    with conn:
        conn.executemany("INSERT OR IGNORE INTO job_skills (user_id, job, category, name, reqs) VALUES (?, ?, ?, ?, ?)",
                         [(user_id, job, category, name, json.dumps(reqs)) for job, category, name, reqs in rows])


def load_job_skills(conn: sqlite3.Connection, user_id: int) -> list[SkillRow]:
    rows = conn.execute("SELECT job, category, name, reqs FROM job_skills WHERE user_id = ? "
                        "ORDER BY job, category, name", (user_id,)).fetchall()
    return [(job, category, name, json.loads(reqs)) for job, category, name, reqs in rows]


def skill_names(conn: sqlite3.Connection, user_id: int) -> dict[str, list[str]]:
    """Skill names already in use, by category."""
    names: dict[str, list[str]] = {}
    for category, name in conn.execute(
            "SELECT DISTINCT category, name FROM job_skills WHERE user_id = ? ORDER BY category, name", (user_id,)):
        names.setdefault(category, []).append(name)
    return names


def add_skill_reqs(conn: sqlite3.Connection) -> None:
    """Migration: add the reqs column to job_skills."""
    have = {row[1] for row in conn.execute("PRAGMA table_info(job_skills)")}
    if "reqs" not in have:
        with conn:
            conn.execute("ALTER TABLE job_skills ADD COLUMN reqs TEXT NOT NULL DEFAULT '[]'")


def add_batch_columns(conn: sqlite3.Connection) -> None:
    """Migration: add the batch and card_message columns to jobs."""
    have = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
    with conn:
        if "batch" not in have:
            conn.execute("ALTER TABLE jobs ADD COLUMN batch INTEGER")
        if "card_message" not in have:
            conn.execute("ALTER TABLE jobs ADD COLUMN card_message INTEGER")


class BatchRow(BaseModel):
    fingerprint: str
    status: JobStatus
    card: int | None
    job: Job
    analysis: dict


def latest_batch(conn: sqlite3.Connection, user_id: int) -> tuple[int, list[BatchRow]]:
    """Newest batch number and its jobs."""
    number = conn.execute("SELECT MAX(batch) FROM jobs WHERE user_id = ?", (user_id,)).fetchone()[0] or 0
    rows = conn.execute(
        """SELECT fingerprint, status, card_message, data, analysis FROM jobs
           WHERE user_id = ? AND batch = ? AND data != '{}'""", (user_id, number)
    ).fetchall()
    return number, [BatchRow(fingerprint=fp, status=status, card=card, job=Job.model_validate_json(data),
                             analysis=json.loads(analysis)) for fp, status, card, data, analysis in rows]


def start_batch(conn: sqlite3.Connection, user_id: int, fingerprints: list[str]) -> int:
    """Mark jobs shown under the next batch number."""
    number = (conn.execute("SELECT MAX(batch) FROM jobs WHERE user_id = ?", (user_id,)).fetchone()[0] or 0) + 1
    with conn:
        conn.executemany(
            """UPDATE jobs SET status = 'shown', batch = ?, card_message = NULL, updated_at = CURRENT_TIMESTAMP
               WHERE user_id = ? AND fingerprint = ?""",
            [(number, user_id, fp) for fp in fingerprints],
        )
    return number


def set_card(conn: sqlite3.Connection, user_id: int, fingerprint: str, message_id: int | None) -> None:
    with conn:
        conn.execute("UPDATE jobs SET card_message = ? WHERE user_id = ? AND fingerprint = ?",
                     (message_id, user_id, fingerprint))


def card_message(conn: sqlite3.Connection, user_id: int, fingerprint: str) -> int | None:
    row = conn.execute("SELECT card_message FROM jobs WHERE user_id = ? AND fingerprint = ?",
                       (user_id, fingerprint)).fetchone()
    return row[0] if row else None


def add_to_batch(conn: sqlite3.Connection, user_id: int, fingerprint: str, message_id: int) -> None:
    """Add an alerted job to the newest batch."""
    number = conn.execute("SELECT MAX(batch) FROM jobs WHERE user_id = ?", (user_id,)).fetchone()[0] or 1
    with conn:
        conn.execute(
            """UPDATE jobs SET status = 'shown', batch = ?, card_message = ?, updated_at = CURRENT_TIMESTAMP
               WHERE user_id = ? AND fingerprint = ?""", (number, message_id, user_id, fingerprint))


def load_etags(conn: sqlite3.Connection) -> dict[str, str]:
    return dict(conn.execute("SELECT url, etag FROM poll_state").fetchall())


def save_etags(conn: sqlite3.Connection, etags: dict[str, str]) -> None:
    with conn:
        conn.executemany(
            """INSERT INTO poll_state (url, etag) VALUES (?, ?)
               ON CONFLICT(url) DO UPDATE SET etag = excluded.etag, checked_at = CURRENT_TIMESTAMP""",
            list(etags.items()))


def analyzed_since(conn: sqlite3.Connection, user_id: int, since: str) -> set[str]:
    """Waiting jobs first stored since a UTC time."""
    rows = conn.execute("SELECT fingerprint FROM jobs WHERE user_id = ? AND status = 'analyzed' AND "
                        "first_seen_at >= ?", (user_id, since)).fetchall()
    return {row[0] for row in rows}


def job_batches(conn: sqlite3.Connection, user_id: int) -> dict[str, int]:
    return dict(conn.execute("SELECT fingerprint, batch FROM jobs WHERE user_id = ? AND batch IS NOT NULL",
                             (user_id,)).fetchall())


def save_preferences(conn: sqlite3.Connection, user_id: int, prefs: Preferences) -> None:
    with conn:
        conn.execute(
            """INSERT INTO preferences (user_id, data) VALUES (?, ?)
               ON CONFLICT(user_id) DO UPDATE
               SET data = excluded.data, updated_at = CURRENT_TIMESTAMP""",
            (user_id, prefs.model_dump_json()),
        )


def load_preferences(conn: sqlite3.Connection, user_id: int) -> Preferences | None:
    row = conn.execute(
        "SELECT data FROM preferences WHERE user_id = ?", (user_id,)
    ).fetchone()
    return Preferences.model_validate_json(row[0]) if row else None


def seen_fingerprints(conn: sqlite3.Connection, user_id: int, fingerprints: list[str]) -> set[str]:
    if not fingerprints:
        return set()
    marks = ", ".join("?" for _ in fingerprints)
    rows = conn.execute(
        f"SELECT fingerprint FROM jobs WHERE user_id = ? AND fingerprint IN ({marks})",
        (user_id, *fingerprints),
    ).fetchall()
    return {row[0] for row in rows}


def save_job(conn: sqlite3.Connection, user_id: int, fingerprint: str, job: Job, analysis: dict,
             rejected_reason: str | None = None) -> None:
    status = "rejected" if rejected_reason else "analyzed"
    with conn:
        conn.execute(
            """INSERT INTO jobs (user_id, fingerprint, source, source_id, status, data, analysis, rejected_reason)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(user_id, fingerprint) DO UPDATE SET
                   source = excluded.source, source_id = excluded.source_id, status = excluded.status,
                   data = excluded.data, analysis = excluded.analysis,
                   rejected_reason = excluded.rejected_reason, updated_at = CURRENT_TIMESTAMP
               WHERE jobs.status = 'analyzed'""",
            (user_id, fingerprint, job.source, job.source_id, status, job.model_dump_json(),
             json.dumps(analysis), rejected_reason),
        )


def load_waiting(conn: sqlite3.Connection, user_id: int) -> list[tuple[Job, dict]]:
    rows = conn.execute(
        "SELECT data, analysis FROM jobs WHERE user_id = ? AND status = 'analyzed' AND data != '{}'", (user_id,)
    ).fetchall()
    return [(Job.model_validate_json(data), json.loads(analysis)) for data, analysis in rows]


def job_key(fingerprint: str) -> str:
    return hashlib.sha1(fingerprint.encode()).hexdigest()[:16]


def find_job(conn: sqlite3.Connection, user_id: int, key: str) -> tuple[str, Job, dict, str] | None:
    rows = conn.execute(
        "SELECT fingerprint, data, analysis, status FROM jobs WHERE user_id = ? AND data != '{}'", (user_id,)
    ).fetchall()
    for fingerprint, data, analysis, status in rows:
        if job_key(fingerprint) == key:
            return fingerprint, Job.model_validate_json(data), json.loads(analysis), status
    return None


def load_jobs(conn: sqlite3.Connection, user_id: int) -> list[tuple[str, str, Job, dict, str | None]]:
    rows = conn.execute(
        """SELECT fingerprint, status, data, analysis, rejected_reason FROM jobs
           WHERE user_id = ? AND data != '{}' ORDER BY first_seen_at DESC""", (user_id,)
    ).fetchall()
    return [(fp, status, Job.model_validate_json(data), json.loads(analysis), reason)
            for fp, status, data, analysis, reason in rows]


def load_applications(conn: sqlite3.Connection,
                      user_id: int) -> list[tuple[str, str, str, str, str, str | None]]:
    return conn.execute(
        """SELECT fingerprint, company, title, url, stage, applied_at FROM applications
           WHERE user_id = ? ORDER BY applied_at DESC""",
        (user_id,),
    ).fetchall()


EVENT_COLUMNS = "id, at, agent, type, target, message, fingerprint, detail"


def events_after(conn: sqlite3.Connection, user_id: int, after_id: int,
                 limit: int = 200) -> list[tuple[int, str, str, str, str | None, str, str | None, str]]:
    """Events newer than after_id, oldest first."""
    return conn.execute(
        f"""SELECT {EVENT_COLUMNS} FROM events
            WHERE user_id = ? AND id > ? ORDER BY id LIMIT ?""", (user_id, after_id, limit)
    ).fetchall()


def run_events(conn: sqlite3.Connection, user_id: int,
               run_id: str) -> list[tuple[int, str, str, str, str | None, str, str | None]]:
    """One run's events, oldest first."""
    return conn.execute(
        f"""SELECT {EVENT_COLUMNS} FROM events
            WHERE user_id = ? AND run_id = ? ORDER BY id""", (user_id, run_id)
    ).fetchall()


def job_events(conn: sqlite3.Connection, user_id: int, fingerprint: str) -> list[tuple]:
    """One job's events, without live ticks."""
    return conn.execute(
        f"""SELECT {EVENT_COLUMNS} FROM events
            WHERE user_id = ? AND fingerprint = ? AND detail NOT LIKE '%"live": true%' ORDER BY id""",
        (user_id, fingerprint),
    ).fetchall()


def latest_run(conn: sqlite3.Connection,
               user_id: int) -> tuple[str, str, str, str | None, dict, str, str | None] | None:
    """The newest run of any kind."""
    row = conn.execute(
        """SELECT id, kind, status, stage, summary, started_at, finished_at FROM runs
           WHERE user_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1""", (user_id,)
    ).fetchone()
    return (row[0], row[1], row[2], row[3], json.loads(row[4]), row[5], row[6]) if row else None


def latest_check(conn: sqlite3.Connection, user_id: int) -> tuple[str, str | None, dict, str, str | None] | None:
    row = conn.execute(
        """SELECT status, stage, summary, started_at, finished_at FROM runs
           WHERE user_id = ? AND kind = 'check' ORDER BY started_at DESC LIMIT 1""", (user_id,)
    ).fetchone()
    return (row[0], row[1], json.loads(row[2]), row[3], row[4]) if row else None


def recent_events(conn: sqlite3.Connection, user_id: int, limit: int) -> list[tuple[str, str, str, str]]:
    return conn.execute(
        "SELECT at, agent, type, message FROM events WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)
    ).fetchall()


def set_job_status(conn: sqlite3.Connection, user_id: int, fingerprint: str, status: JobStatus) -> None:
    with conn:
        conn.execute(
            "UPDATE jobs SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE user_id = ? AND fingerprint = ?",
            (status, user_id, fingerprint),
        )


Stage = Literal["applied", "interviewing", "offer", "rejected", "withdrawn", "archived"]


def set_stage(conn: sqlite3.Connection, user_id: int, fingerprint: str, stage: Stage) -> None:
    with conn:
        conn.execute(
            "UPDATE applications SET stage = ?, updated_at = CURRENT_TIMESTAMP WHERE user_id = ? AND fingerprint = ?",
            (stage, user_id, fingerprint),
        )


def save_application(conn: sqlite3.Connection, user_id: int, fingerprint: str, job: Job) -> None:
    with conn:
        conn.execute(
            """INSERT INTO applications (user_id, fingerprint, company, title, url, stage, applied_at)
               VALUES (?, ?, ?, ?, ?, 'applied', CURRENT_TIMESTAMP)
               ON CONFLICT(user_id, fingerprint) DO UPDATE SET
                   stage = 'applied', applied_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
               WHERE applications.applied_at IS NULL""",
            (user_id, fingerprint, job.company, job.title, job.url),
        )
    set_job_status(conn, user_id, fingerprint, "applied")


def local_midnight(tz: ZoneInfo) -> str:
    """Today's local midnight as a UTC SQLite timestamp."""
    midnight = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def applied_today(conn: sqlite3.Connection, user_id: int, tz: ZoneInfo) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM applications WHERE user_id = ? AND applied_at >= ?", (user_id, local_midnight(tz))
    ).fetchone()[0]


def tailored_today(conn: sqlite3.Connection, user_id: int, tz: ZoneInfo) -> int:
    return conn.execute(
        """SELECT COUNT(*) FROM runs
           WHERE user_id = ? AND kind = 'tailor' AND status != 'failed' AND started_at >= ?""",
        (user_id, local_midnight(tz)),
    ).fetchone()[0]


def finished_checks(conn: sqlite3.Connection, user_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM runs WHERE user_id = ? AND kind = 'check' AND status = 'completed'", (user_id,)
    ).fetchone()[0]


def start_run(conn: sqlite3.Connection, user_id: int, kind: Literal["check", "tailor"], stage: str) -> str:
    run_id = f"{kind}-{datetime.now():%Y%m%d-%H%M%S-%f}-{user_id}"
    with conn:
        conn.execute(
            "INSERT INTO runs (id, user_id, kind, stage) VALUES (?, ?, ?, ?)",
            (run_id, user_id, kind, stage),
        )
    return run_id


def update_run(
    conn: sqlite3.Connection,
    run_id: str,
    *,
    stage: str | None = None,
    status: RunStatus | None = None,
    counts: dict | None = None,
) -> None:
    row = conn.execute("SELECT summary FROM runs WHERE id = ?", (run_id,)).fetchone()
    summary = {**json.loads(row[0]), **(counts or {})}
    with conn:
        conn.execute(
            "UPDATE runs SET stage = COALESCE(?, stage), status = COALESCE(?, status), summary = ? WHERE id = ?",
            (stage, status, json.dumps(summary), run_id),
        )


def finish_run(
    conn: sqlite3.Connection,
    run_id: str,
    status: Literal["completed", "failed"] = "completed",
) -> None:
    with conn:
        conn.execute(
            "UPDATE runs SET status = ?, finished_at = CURRENT_TIMESTAMP WHERE id = ?",
            (status, run_id),
        )


def log_event(
    conn: sqlite3.Connection,
    user_id: int,
    agent: Agent,
    event_type: EventType,
    message: str,
    *,
    run_id: str | None = None,
    target: str | None = None,
    fingerprint: str | None = None,
    detail: dict | None = None,
) -> None:
    with conn:
        conn.execute(
            """INSERT INTO events (user_id, run_id, agent, type, target, message, fingerprint, detail)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, run_id, agent, event_type, target, message, fingerprint, json.dumps(detail or {})),
        )


def save_document(conn: sqlite3.Connection, user_id: int, path: Path) -> None:
    """Store the approved file's path and hash."""
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with conn:
        conn.execute(
            """INSERT INTO documents (user_id, kind, format, storage_key, sha256)
               VALUES (?, 'resume', 'pdf', ?, ?)
               ON CONFLICT(storage_key) DO UPDATE SET sha256 = excluded.sha256, saved_at = CURRENT_TIMESTAMP""",
            (user_id, str(path), digest),
        )


def save_answer(conn: sqlite3.Connection, user_id: int, fingerprint: str, question: dict, reply: str) -> None:
    with conn:
        conn.execute(
            """INSERT INTO answers (user_id, fingerprint, kind, about, entry_id, line, ask, reply)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, fingerprint, question["kind"], question["about"], question.get("entry_id"),
             question.get("line"), question["ask"], reply),
        )


def load_answers(conn: sqlite3.Connection, user_id: int, fingerprint: str | None = None,
                 since: str | None = None) -> list[tuple[str, str, str | None, str | None, str, str]]:
    """Saved answers, oldest first."""
    sql = "SELECT kind, about, entry_id, line, ask, reply FROM answers WHERE user_id = ?"
    args: list = [user_id]
    if fingerprint is not None:
        sql += " AND fingerprint = ?"
        args.append(fingerprint)
    if since is not None:
        sql += " AND at >= ?"
        args.append(since)
    return conn.execute(sql + " ORDER BY id", args).fetchall()


def waiting_runs(conn: sqlite3.Connection, user_id: int) -> list[tuple[str, str, str, list[dict]]]:
    """Tailor runs waiting on answers, newest first."""
    rows = conn.execute(
        """SELECT id, started_at, summary FROM runs
           WHERE user_id = ? AND kind = 'tailor' AND status = 'waiting' ORDER BY started_at DESC""", (user_id,)
    ).fetchall()
    found = []
    for run_id, started_at, summary in rows:
        counts = json.loads(summary)
        found.append((run_id, started_at, counts.get("fingerprint", ""), counts.get("questions", [])))
    return found


STALE_RUN_MINUTES = 30  # older "running" tailors count as crashed


def active_tailors(conn: sqlite3.Connection, user_id: int) -> dict[str, str]:
    """fingerprint -> 'running' or 'waiting' for tailors in progress."""
    rows = conn.execute(
        """SELECT status, summary FROM runs
           WHERE user_id = ? AND kind = 'tailor'
             AND (status = 'waiting' OR (status = 'running' AND started_at >= datetime('now', ?)))""",
        (user_id, f"-{STALE_RUN_MINUTES} minutes"),
    ).fetchall()
    found: dict[str, str] = {}
    for status, summary in rows:
        fingerprint = json.loads(summary).get("fingerprint")
        if fingerprint and fingerprint not in found:
            found[fingerprint] = status
    return found


def waiting_run(conn: sqlite3.Connection, user_id: int,
                fingerprint: str) -> tuple[str, str, list[dict]] | None:
    """Newest waiting run for this job."""
    for run_id, started_at, found, questions in waiting_runs(conn, user_id):
        if found == fingerprint:
            return run_id, started_at, questions
    return None


def load_research(conn: sqlite3.Connection, company: str, days: int) -> str | None:
    row = conn.execute(
        "SELECT data FROM research WHERE company = ? AND saved_at >= datetime('now', ?)", (company, f"-{days} days")
    ).fetchone()
    return row[0] if row else None


def save_research(conn: sqlite3.Connection, company: str, data: str) -> None:
    with conn:
        conn.execute(
            """INSERT INTO research (company, data) VALUES (?, ?)
               ON CONFLICT(company) DO UPDATE SET data = excluded.data, saved_at = CURRENT_TIMESTAMP""",
            (company, data),
        )


def cleanup(conn: sqlite3.Connection, days: int = 30) -> None:
    cutoff = f"-{days} days"
    with conn:
        conn.execute(
            """UPDATE jobs SET data = '{}', analysis = '{}', updated_at = CURRENT_TIMESTAMP
               WHERE status NOT IN ('tailored', 'applied') AND data != '{}' AND first_seen_at < datetime('now', ?)""",
            (cutoff,),
        )
        conn.execute("DELETE FROM events WHERE at < datetime('now', ?)", (cutoff,))


OutreachStatus = Literal["draft", "sent", "replied", "skipped"]
Channel = Literal["linkedin_note", "email_draft"]


def save_lead(conn: sqlite3.Connection, user_id: int, fingerprint: str, company: str, lead: Lead,
              verified_on: str | None) -> int | None:
    """Save a lead; None if already saved."""
    with conn:
        cursor = conn.execute(
            """INSERT INTO outreach_leads (user_id, fingerprint, company, person_name, role_title, lead_type,
                   source_url, why, linkedin_url, public_email, email_source_url, email_verified_on)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (user_id, fingerprint, person_name) DO NOTHING""",
            (user_id, fingerprint, company, lead.name, lead.role, lead.lead_type, lead.source_url, lead.why,
             lead.linkedin_url, lead.public_email, lead.email_source_url, verified_on))
    return cursor.lastrowid if cursor.rowcount else None


def save_draft(conn: sqlite3.Connection, user_id: int, lead_id: int, channel: Channel, body: str,
               subject: str = "") -> int:
    """Save a draft; an email draft needs a published address."""
    if channel == "email_draft":
        row = conn.execute("SELECT public_email, email_source_url FROM outreach_leads WHERE id = ? AND user_id = ?",
                           (lead_id, user_id)).fetchone()
        if not row or not row[0] or not row[1]:
            raise ValueError("an email draft needs a public email and the page it was published on")
    with conn:
        cursor = conn.execute("INSERT INTO outreach_drafts (user_id, lead_id, channel, subject, body) "
                              "VALUES (?, ?, ?, ?, ?)", (user_id, lead_id, channel, subject, body))
    return cursor.lastrowid


def lead_names(conn: sqlite3.Connection, user_id: int, fingerprint: str) -> set[str]:
    rows = conn.execute("SELECT person_name FROM outreach_leads WHERE user_id = ? AND fingerprint = ?",
                        (user_id, fingerprint)).fetchall()
    return {row[0] for row in rows}


class SavedDraft(BaseModel):
    id: int
    channel: Channel
    subject: str
    body: str
    status: OutreachStatus


class SavedLead(BaseModel):
    id: int
    fingerprint: str
    company: str
    name: str
    role: str
    lead_type: str
    source_url: str
    why: str
    linkedin_url: str | None
    public_email: str | None
    email_source_url: str | None
    email_verified_on: str | None
    drafts: list[SavedDraft] = []


def load_outreach(conn: sqlite3.Connection, user_id: int) -> list[SavedLead]:
    """Every lead with its drafts, newest first."""
    leads = [SavedLead(id=r[0], fingerprint=r[1], company=r[2], name=r[3], role=r[4], lead_type=r[5],
                       source_url=r[6], why=r[7], linkedin_url=r[8], public_email=r[9], email_source_url=r[10],
                       email_verified_on=r[11])
             for r in conn.execute(
                 """SELECT id, fingerprint, company, person_name, role_title, lead_type, source_url, why, linkedin_url,
                           public_email, email_source_url, email_verified_on
                    FROM outreach_leads WHERE user_id = ? ORDER BY id DESC""", (user_id,))]
    by_id = {lead.id: lead for lead in leads}
    for lead_id, draft_id, channel, subject, body, status in conn.execute(
            "SELECT lead_id, id, channel, subject, body, status FROM outreach_drafts WHERE user_id = ? ORDER BY id",
            (user_id,)):
        if lead_id in by_id:
            by_id[lead_id].drafts.append(SavedDraft(id=draft_id, channel=channel, subject=subject, body=body,
                                                    status=status))
    return leads


def notes_sent_this_month(conn: sqlite3.Connection, user_id: int, tz: ZoneInfo) -> int:
    start = datetime.now(tz).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return conn.execute(
        """SELECT COUNT(*) FROM outreach_drafts
           WHERE user_id = ? AND channel = 'linkedin_note' AND status IN ('sent', 'replied') AND updated_at >= ?""",
        (user_id, start.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")),
    ).fetchone()[0]


def set_draft_status(conn: sqlite3.Connection, user_id: int, draft_id: int, status: OutreachStatus) -> bool:
    with conn:
        cursor = conn.execute("UPDATE outreach_drafts SET status = ?, updated_at = CURRENT_TIMESTAMP "
                              "WHERE id = ? AND user_id = ?", (status, draft_id, user_id))
    return cursor.rowcount == 1



STARTUP_PREFIX = "startup|"


class SavedStartup(BaseModel):
    key: str
    name: str
    website: str
    about: str
    source: Literal["yc", "yours"]
    tags: list[str]
    yc_url: str | None
    company_email: str | None
    email_source_url: str | None
    email_verified_on: str | None
    searched_at: str


def save_startup(conn: sqlite3.Connection, user_id: int, startup: SavedStartup) -> bool:
    """Save a startup; False if already saved."""
    with conn:
        cursor = conn.execute(
            """INSERT INTO startups (user_id, key, name, website, about, source, tags, yc_url, company_email,
                   email_source_url, email_verified_on)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (user_id, key) DO NOTHING""",
            (user_id, startup.key, startup.name, startup.website, startup.about, startup.source,
             json.dumps(startup.tags), startup.yc_url, startup.company_email, startup.email_source_url,
             startup.email_verified_on))
    return cursor.rowcount == 1


def load_startups(conn: sqlite3.Connection, user_id: int) -> list[SavedStartup]:
    rows = conn.execute(
        """SELECT key, name, website, about, source, tags, yc_url, company_email, email_source_url,
                  email_verified_on, searched_at
           FROM startups WHERE user_id = ? ORDER BY searched_at DESC, rowid DESC""", (user_id,)).fetchall()
    return [SavedStartup(key=r[0], name=r[1], website=r[2], about=r[3], source=r[4], tags=json.loads(r[5]),
                         yc_url=r[6], company_email=r[7], email_source_url=r[8], email_verified_on=r[9],
                         searched_at=r[10]) for r in rows]


def contacted_companies(conn: sqlite3.Connection, user_id: int) -> set[str]:
    """Company names already searched, applied to or contacted."""
    rows = conn.execute(
        """SELECT name FROM startups WHERE user_id = ?
           UNION SELECT company FROM applications WHERE user_id = ?
           UNION SELECT company FROM outreach_leads WHERE user_id = ?""", (user_id, user_id, user_id)).fetchall()
    return {" ".join(row[0].lower().split()) for row in rows}
