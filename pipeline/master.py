import re
from collections import Counter
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict


class Bullet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    text: str
    tools: list[str] = []
    approximate: bool = False


class Experience(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    org: str
    dates: str
    location: str | None = None
    bullets: list[Bullet] = []


class Project(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    status: str
    context: str | None = None
    on_hold: bool = False
    stack: list[str] = []
    bullets: list[Bullet] = []


def is_course(project: Project) -> bool:
    return "course" in (project.context or "").lower()


class Education(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    degree: str
    institution: str
    location: str
    dates: str
    extended_dates: str | None = None
    coursework: list[str] = []
    awards: list[str] = []


class Skill(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    level: Literal["hands_on", "familiar", "coursework", "learning"]
    group: Literal["Languages", "Web & APIs", "AI & ML", "Data & Tools", "Practices"] = "Data & Tools"


class Certification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    status: str


class Language(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    level: str


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    legal_name: str
    preferred_name: str
    resume_name: str
    location: str
    email: str
    phone: str | None = None
    links: list[str] = []
    spoken_languages: list[Language] = []


class Master(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile: Profile
    education: list[Education] = []
    experience: list[Experience] = []
    projects: list[Project] = []
    skills: list[Skill] = []
    certifications: list[Certification] = []
    never_claim: list[str] = []


def all_ids(master: Master) -> list[str]:
    ids = [e.id for e in master.education]
    for entry in [*master.experience, *master.projects]:
        ids.append(entry.id)
        ids.extend(b.id for b in entry.bullets)
    ids += [s.id for s in master.skills]
    ids += [c.id for c in master.certifications]
    ids += [lang.id for lang in master.profile.spoken_languages]
    return ids


def held_name(project: Project) -> str:
    return re.split(r"[\s:.]", project.name)[0]  # "Litmus.ai: AI Code ..." -> "Litmus"


def load_master(path: Path = Path("data/master.yaml"), include_on_hold: bool = False) -> Master:
    """Load the master file, leaving out on-hold projects."""
    master = Master(**yaml.safe_load(path.read_text()))
    dupes = [i for i, n in Counter(all_ids(master)).items() if n > 1]
    if dupes:
        raise ValueError(f"Duplicate IDs in master file: {dupes}")
    if include_on_hold:
        return master
    held = [p for p in master.projects if p.on_hold]
    return master.model_copy(update={"projects": [p for p in master.projects if not p.on_hold],
                                     "never_claim": master.never_claim + [held_name(p) for p in held]})


def evidence_ids(master: Master) -> set[str]:
    return set(all_ids(master))
