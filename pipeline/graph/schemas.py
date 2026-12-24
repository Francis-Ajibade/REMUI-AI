"""Structured outputs for the models."""

from typing import Literal

from pydantic import BaseModel, Field

Priority = Literal[1, 2, 3, 4, 5, 6, 7, 8, 9, 10]


class Line(BaseModel):
    text: str
    evidence_ids: list[str] = Field(min_length=1, max_length=2)
    priority: Priority = 5  # 10 = must keep; lowest goes first to fit one page


class Entry(BaseModel):
    entry_id: str
    lines: list[Line]


class Resume(BaseModel):
    summary: str = ""  # numbers must come from the facts
    experience: list[Entry] = []
    projects: list[Entry] = []
    skills: list[str] = []  # skill or skill-addition IDs, in display order
    coursework: list[str] = []


class Keyword(BaseModel):
    term: str
    reason: str


QuestionKind = Literal["gap", "tool", "metric", "stretch", "disagreement"]


class Question(BaseModel):
    kind: QuestionKind  # gap: skill I may have; tool: tool on this line; metric: missing number;
                                 # stretch: line I must defend; disagreement: Writer vs Reviewer
    about: str
    entry_id: str | None = None
    line: str | None = None
    ask: str


class Answer(BaseModel):  # stored so nothing is asked twice
    question: Question
    reply: str  # have_it / learning / no / yes, or free text


class Addition(BaseModel):
    id: str = ""  # new-1 from the Writer, add-1 once saved
    kind: Literal["tool", "skill", "metric", "bullet", "experience"]
    entry_id: str | None = None  # None for a skill or a new job
    text: str
    tools: list[str] = []
    title: str | None = None  # only for a new experience
    org: str | None = None
    dates: str | None = None
    answer_to: str


class Draft(BaseModel):
    keywords: list[Keyword]
    resume: Resume
    questions: list[Question] = []
    additions: list[Addition] = []  # facts from my latest answers


class Change(BaseModel):
    """One edit to the numbered draft. Lines not listed stay exactly as they are."""

    line_id: str  # "L3", or "new" to add a line
    text: str = ""  # empty deletes the line
    evidence_ids: list[str] = []
    entry_id: str | None = None
    priority: Priority = 5


class PatchDraft(BaseModel):
    """Round 2: only what changes. Code merges it into the previous draft, so untouched lines cannot regress."""

    changes: list[Change] = []
    summary: str | None = None  # None keeps the current one
    skills: list[str] | None = None  # None keeps the current one
    coursework: list[str] | None = None
    questions: list[Question] = []
    additions: list[Addition] = []


CodeKind = Literal["unbacked_line", "invented_number", "em_dash", "copied_bullet", "over_one_page",
                   "missing_keyword", "blocked_term", "too_many_courses"]
ReviewKind = Literal["weak_verb", "no_result", "wrong_emphasis", "forced_keyword", "stretch"]


class Mistake(BaseModel):
    kind: CodeKind | ReviewKind
    line: str
    note: str


class ReviewMistake(Mistake):
    kind: ReviewKind  # judgment calls only; code checks the rest


class MistakeCount(BaseModel):
    kind: CodeKind | ReviewKind
    times: int
    example: Mistake


class Fact(BaseModel):
    fact: str
    source_url: str


class Research(BaseModel):
    summary: str
    facts: list[Fact]


class Review(BaseModel):
    keywords: list[Keyword]
    mistakes: list[ReviewMistake]  # stretch notes become questions for me
    score: int = Field(ge=1, le=10)  # display only, never stops the loop


LeadType = Literal["founder_or_cto", "engineering_manager", "hiring_manager", "engineer", "alumni"]


class Lead(BaseModel):
    name: str
    role: str
    lead_type: LeadType
    source_url: str
    why: str
    linkedin_url: str | None = None
    public_email: str | None = None
    email_source_url: str | None = None


class Leads(BaseModel):
    leads: list[Lead]


class PlaceTag(BaseModel):
    tag: Literal["Canada", "US", "Fully remote"]
    quote: str
    source_url: str


class FoundStartup(BaseModel):
    website: str | None = None
    founders: list[Lead]
    places: list[PlaceTag]


class OutreachDraft(BaseModel):
    linkedin_note: str
    email_subject: str = ""
    email_body: str = ""
    proof_ids: list[str] = []
