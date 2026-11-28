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
    stack: list[str] = []
    bullets: list[Bullet] = []


class Education(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    degree: str
    institution: str
    location: str
    dates: str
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


def all_ids(master: Master) -> list[str]:
    ids = [e.id for e in master.education]
    for entry in [*master.experience, *master.projects]:
        ids.append(entry.id)
        ids.extend(b.id for b in entry.bullets)
    ids += [s.id for s in master.skills]
    ids += [c.id for c in master.certifications]
    ids += [lang.id for lang in master.profile.spoken_languages]
    return ids


def load_master(path: Path = Path("data/master.yaml")) -> Master:
    master = Master(**yaml.safe_load(path.read_text()))
    dupes = [i for i, n in Counter(all_ids(master)).items() if n > 1]
    if dupes:
        raise ValueError(f"Duplicate IDs in master file: {dupes}")
    return master


def evidence_ids(master: Master) -> set[str]:
    return set(all_ids(master))
