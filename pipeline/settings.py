from datetime import time
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import BaseModel, ConfigDict, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from pipeline.onboarding import COMPANY_TYPES


class Env(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    telegram_bot_token: SecretStr
    telegram_user_id: int
    anthropic_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    analyzer_model: str = "claude-haiku-5-5"
    writer_model: str = "claude-sonnet-5-5"
    reviewer_model: str = "google/gemini-4-argon"
    researcher_model: str = "claude-haiku-5-5"
    jsearch_api_key: SecretStr | None = None
    tavily_api_key: SecretStr | None = None
    output_dir: Path = Path("~/Documents/Applications")


class Caps(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rounds_per_job: int = 2
    tailored_per_day: int = 10
    startups_per_day: int = 5
    linkedin_notes_per_month: int = 3


class Schedule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timezone: str = "America/Halifax"
    checks: list[time] = [time(8), time(12), time(17)]
    poll_minutes: int = 10
    startup_search: time = time(8, 30)

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError:
            raise ValueError(f"unknown timezone {value!r}, use a name like 'America/Halifax'")
        return value


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_posted_days: int = 31
    pause_between_companies_seconds: float = 1.5
    research_cache_days: int = 30


class Company(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    board: Literal["greenhouse", "lever", "ashby"]
    slug: str
    company_type: str
    note: str = ""

    @field_validator("company_type")
    @classmethod
    def known_company_type(cls, value: str) -> str:
        if value not in COMPANY_TYPES:
            raise ValueError(f"company_type must be one of {COMPANY_TYPES}, got {value!r}")
        return value


class GithubFeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    url: str
    format: Literal["simplify_json", "markdown_table"]


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    caps: Caps = Caps()
    schedule: Schedule = Schedule()
    search: Search = Search()
    watchlist: list[Company] = []
    github_feeds: list[GithubFeed] = []


def load_config(path: Path = Path("config.yaml")) -> Config:
    return Config(**yaml.safe_load(path.read_text()))
