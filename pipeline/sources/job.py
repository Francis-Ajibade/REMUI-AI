from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class Job(BaseModel):
    source: Literal["greenhouse", "lever", "ashby", "jsearch", "indeed", "linkedin", "glassdoor",
                    "gnb", "github", "manual"]
    source_id: str
    company: str
    company_type: str | None = None
    title: str
    locations: list[str]
    workplace: Literal["Remote", "Hybrid", "On-site"] | None = None
    employment: Literal["Full-time", "Part-time", "Internship", "Co-op", "Contract"] | None = None
    posted_at: datetime | None = None
    url: str
    description: str | None = None
