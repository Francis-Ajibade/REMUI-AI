"""Companies: one entry per employer, with its section."""

from collections import Counter

from pydantic import BaseModel

from pipeline.advisor import Section, cities_of, company_words, is_listed
from pipeline.analyzer import JobAnalysis
from pipeline.db import Preferences, SavedCompany
from pipeline.rank import words
from pipeline.sources.job import Job

SECTIONS: tuple[Section, ...] = ("dream", "target", "local", "remote")
# generic words: a name made only of these never merges others in
GENERIC = {"corporate", "services", "service", "shared", "solutions", "group", "systems", "technologies",
           "technology", "consulting", "international", "global", "digital", "software", "health", "canada",
           "the", "of", "and", "&", "inc", "company", "partners", "holdings", "enterprises", "labs"}


def company_key(name: str) -> str:
    """Normalized company name: legal endings dropped, word order ignored."""
    return " ".join(sorted(company_words(name))) or name.strip().lower()


def auto_merge(keys: list[str]) -> dict[str, str]:
    """Map each key to its company; multi-word, non-generic names absorb longer variants."""
    sets = {key: set(key.split()) for key in keys}
    roots = sorted((k for k in keys if len(sets[k]) >= 2 and sets[k] - GENERIC), key=lambda k: (len(sets[k]), k))
    out = {}
    for key in keys:
        out[key] = next((root for root in roots if root != key and sets[root] < sets[key]), key)
    return out


def final_key(key: str, saved: dict[str, SavedCompany]) -> str:
    """Follow manual merges to the final key."""
    seen = {key}
    while (into := saved.get(key, SavedCompany()).merged_into) and into not in seen:
        seen.add(into)
        key = into
    return key


Role = tuple[str, Job, JobAnalysis]


class Company(BaseModel, arbitrary_types_allowed=True):
    key: str
    name: str
    names: list[str]
    section: Section
    moved: bool  # section set by Move
    roles: list[Role]


def pick_section(names: list[str], roles: list[Role], prefs: Preferences, saved: SavedCompany | None) -> Section:
    if saved and saved.section in SECTIONS:
        return saved.section  # type: ignore[return-value]
    if any(is_listed(name, prefs.reach) for name in names):
        return "dream"
    if any(is_listed(name, prefs.target) for name in names):
        return "target"
    return "local" if any(cities_of(job, prefs) for _, job, _ in roles) else "remote"


def group_companies(jobs: list[Role], prefs: Preferences, saved: dict[str, SavedCompany]) -> dict[str, Company]:
    """Group eligible roles by company; a repeated title counts once."""
    raw = {company_key(job.company) for _, job, _ in jobs}
    auto = auto_merge(sorted(raw))
    groups: dict[str, list[Role]] = {}
    merged_in: set[str] = set()  # names joined by a manual merge
    for role in jobs:
        own = auto[company_key(role[1].company)]
        key = final_key(own, saved)
        groups.setdefault(key, []).append(role)
        if key != own:
            merged_in.add(role[1].company)
    out = {}
    for key, roles in groups.items():
        seen: set[frozenset[str]] = set()
        distinct = []
        for role in roles:
            title = frozenset(words(role[1].title))
            if title not in seen:
                seen.add(title)
                distinct.append(role)
        counts = Counter(job.company for _, job, _ in roles)
        names = sorted(counts, key=lambda n: (n in merged_in, -counts[n], len(n)))
        out[key] = Company(key=key, name=names[0], names=names,
                           section=pick_section(names, distinct, prefs, saved.get(key)),
                           moved=bool(saved.get(key) and saved[key].section), roles=distinct)
    return out
