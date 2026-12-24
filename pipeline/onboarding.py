import re
from typing import Literal

from pydantic import BaseModel

from pipeline.db import Preferences


class Stage(BaseModel):
    number: int
    title: str
    description: str


class Question(BaseModel):
    field: str
    stage: int
    label: str
    text: str
    description: str
    kind: Literal["one", "many"]
    required: bool = True
    options: list[str] = []
    groups: dict[str, list[str]] = {}
    notes: dict[str, str] = {}
    pattern: str | None = None
    format_hint: str = ""
    suggested: list[str] = []


STAGES: list[Stage] = [
    Stage(number=1, title="Career direction",
          description="The roles you want and the kinds of employment you're open to."),
    Stage(number=2, title="Work preferences",
          description="Where you'd like to work, how, and for what kind of company."),
    Stage(number=3, title="Opportunity filters",
          description="What Remui should leave out so you only see jobs that fit."),
    Stage(number=4, title="Your assistant",
          description="How many jobs you want to apply to each day."),
]

STUDENT_ANYWHERE = "Yes, anywhere in Canada"

COMPANY_TYPES = ["Early-stage startups", "Growing companies", "Established organizations",
                 "Large tech companies"]

CAREER_STAGES = ["Student", "Recent graduate", "Career switcher", "Working in tech"]
START_TERMS = ["As soon as possible", "Summer 2027", "Fall 2027", "Winter 2028"]
COMPANY_NAME = r"[\w&' .,()+-]{2,60}"
COMPANY_HINT = "Type a company name between 2 and 60 characters, like 'Shopify' or 'CoLab Software'."

FIELDS = {
    "Software & development": "Software developer, software engineer, web developer, mobile developer, "
                              "full-stack developer",
    "Data & analytics": "Data analyst, data engineer, business intelligence",
    "AI & machine learning": "ML engineer, AI developer, model evaluation",
    "IT & tech support": "Service desk, IT support, systems administrator",
    "Cybersecurity": "Security analyst, SOC analyst, IAM analyst",
    "QA & testing": "QA analyst, test automation",
    "Cloud & DevOps": "Cloud engineer, DevOps engineer, site reliability engineer, infrastructure engineer",
    "Junior developer": "Junior developer, junior software developer, junior web developer, "
                        "associate software developer",
}

AVOID_OPTIONS = {
    "Senior roles": "Senior, lead, staff or principal level, even when the title does not say so",
    "Requires citizenship or permanent residency": "Open only to citizens or permanent residents, including "
                                                   "roles that need SWPP funding eligibility",
    "Requires security clearance": "Needs a government security clearance",
    "Unpaid roles": "Volunteer work or unpaid internships",
    "Requires co-op enrolment": "Must be enrolled in an accredited co-op program, or the term is a mandatory "
                                "8 to 16 months",
    "Requires past internships": "Asks for 2 or more previous software internships as a requirement",
    "GPA minimum": "Sets a minimum GPA of 3.3 or higher",
    "Stack I don't use": "The core required stack is C++, CUDA, Rust, LLVM, Hadoop, Splunk, Snowflake, "
                         "Databricks or ASP.NET WebForms",
}

QUESTIONS: list[Question] = [
    Question(
        field="role_types", stage=1, label="Fields", kind="many",
        text="Which fields do you want to break into?",
        description="Pick broad areas. Remui looks for student and early-career roles in these fields, "
                    "whatever the exact job title is.",
        options=list(FIELDS),
        notes=FIELDS,
        pattern=r"[A-Za-z0-9 &+#./-]{2,40}",
        format_hint="Type another field between 2 and 40 characters, like 'Game development' or "
                    "'Embedded systems'.",
    ),
    Question(
        field="job_types", stage=1, label="Employment", kind="many",
        text="What type of employment are you open to?",
        description="Select every kind of position you'd consider. Remui skips postings that "
                    "don't match.",
        options=["Full-time", "Part-time", "Internship", "Co-op", "Contract"],
        notes={
            "Full-time": "Permanent role with standard hours",
            "Part-time": "Fewer hours each week",
            "Internship": "Short-term professional experience",
            "Co-op": "A work term as part of your studies",
            "Contract": "Fixed-term engagement",
        },
    ),
    Question(
        field="career_stage", stage=1, label="Where you are", kind="one", required=False,
        text="Where are you in your career?",
        description="Helps Remui judge which gaps matter for someone at your stage.",
        options=CAREER_STAGES,
    ),
    Question(
        field="start_term", stage=1, label="Start", kind="one", required=False,
        text="When do you want to start?",
        description="Remui keeps this in mind when it advises you on what to work on first.",
        options=START_TERMS,
    ),
    Question(
        field="reach", stage=1, label="Dream companies", kind="many", required=False,
        text="Which companies are your dream employers?",
        description="Type each company's name. These are your Reach tier: places you'd love to work but "
                    "may not be ready for yet.",
        pattern=COMPANY_NAME,
        format_hint=COMPANY_HINT,
    ),
    Question(
        field="target", stage=1, label="Realistic targets", kind="many", required=False,
        text="Which companies do you really want and could get soon?",
        description="Type each company's name. These are your Target tier. Every other company counts "
                    "as Base.",
        pattern=COMPANY_NAME,
        format_hint=COMPANY_HINT,
    ),
    Question(
        field="startups", stage=1, label="Startups to reach", kind="many", required=False,
        text="Which startups would you like to message, even without an open role?",
        description="Type each startup's name. Remui finds its founders and drafts a note for you to send. "
                    "Small Y Combinator startups in Canada or open to remote work are added on their own.",
        pattern=COMPANY_NAME,
        format_hint=COMPANY_HINT,
    ),
    Question(
        field="locations", stage=2, label="Locations", kind="many",
        text="Where would you like Remui to find opportunities?",
        description="Pick cities or regions, or choose Remote to include remote jobs from anywhere.",
        options=["Saint John, NB", "Fredericton, NB", "Moncton, NB", "Halifax, NS", "Remote (anywhere)"],
        pattern=r"[\w' .,()-]{2,80}",
        format_hint="Search for a city, province or country, like 'Toronto' or 'British Columbia', "
                    "then pick it from the list.",
    ),
    Question(
        field="student_anywhere", stage=2, label="Internships", kind="one", required=False,
        text="Would you move for an internship or co-op?",
        description="Internships and co-ops are often in-office in Toronto, Ottawa, Waterloo or Vancouver. "
                    "Say yes and Remui searches all of Canada for them; other jobs still follow your locations.",
        options=[STUDENT_ANYWHERE, "No, only my locations"],
    ),
    Question(
        field="arrangements", stage=2, label="Work style", kind="many",
        text="How would you prefer to work?",
        description="Remui puts postings that fit your working style first.",
        options=["Remote", "Hybrid", "On-site"],
        notes={
            "Remote": "Work from home or anywhere eligible",
            "Hybrid": "A mix of office and remote days",
            "On-site": "At the company's location each day",
        },
    ),
    Question(
        field="company_types", stage=2, label="Companies", kind="many", required=False,
        text="What kinds of companies interest you?",
        description="Helps Remui prioritize employers you'd enjoy. Skip it if you have no preference.",
        options=COMPANY_TYPES,
        notes={
            "Early-stage startups": "Small teams building something new",
            "Growing companies": "Scaling fast, with room to take on more",
            "Established organizations": "Stable, with structured career paths",
            "Large tech companies": "Big engineering teams and well-known names",
        },
    ),
    Question(
        field="work_authorization", stage=3, label="Sponsorship", kind="one", required=False,
        text="Are you looking for employers that sponsor work permits?",
        description="Remui never hides a job because of this. When a posting says it sponsors work "
                    "permits, its card gets a Sponsors badge.",
        options=["No, I can work without sponsorship", "Yes, I would need sponsorship", "I'm not sure"],
    ),
    Question(
        field="hidden_title_words", stage=3, label="Leave out", kind="many",
        text="Which roles should Remui leave out?",
        description="A quick first check on the job title, before Remui reads the posting. Your "
                    "dealbreakers below are checked against the whole posting.",
        pattern=r"[A-Za-z-]{2,20}",
        suggested=["senior", "sr", "lead", "leadership", "principal"],
        format_hint="Type one word per entry, 2 to 20 letters long, like 'senior' or 'unpaid'. "
                    "Spaces and numbers are not allowed.",
    ),
    Question(
        field="max_years", stage=3, label="Experience", kind="one",
        text="What's the most experience a job can ask for?",
        description="Jobs asking for more years than this are left out. Remui adds this to your "
                    "dealbreakers for you.",
        options=["0", "1", "2", "3", "5", "No limit"],
        suggested=["2"],
    ),
    Question(
        field="avoid", stage=3, label="Dealbreakers", kind="many", required=False,
        text="What should Remui leave out completely?",
        description="Only what you list here can remove a job after Remui reads it. Anything else that "
                    "does not match your answers is ranked lower instead, so you still see it.",
        options=list(AVOID_OPTIONS),
        notes=AVOID_OPTIONS,
        pattern=r"[A-Za-z0-9 $&+#.,/()'-]{2,80}",
        format_hint="Describe what to avoid in 2 to 80 characters, like 'Pay under $20 an hour' or "
                    "'Night shifts'.",
    ),
    Question(
        field="daily_goal", stage=4, label="Daily goal", kind="one",
        text="How many jobs do you want to apply to each day?",
        description="Remui sends cards 10 at a time, every 2 hours, until you reach this many "
                    "applications or run out of matching jobs.",
        options=["5", "10", "20", "30"],
        suggested=["10"],
    ),
]


class Setup(BaseModel):
    stages: list[Stage]
    questions: list[Question]


SETUP = Setup(stages=STAGES, questions=QUESTIONS)


def clean(values: list[str]) -> list[str]:
    return [v.strip() for v in values if v.strip()]


def how_to_answer(q: Question) -> str:
    if q.options and q.pattern:
        return "Tap one of the choices or add your own."
    if q.options:
        return "Tap one of the choices."
    return "Type your answer in the box."


def answer_error(q: Question, values: list[str]) -> str | None:
    values = clean(values)
    if not values:
        if not q.required:
            return None
        return f"Please answer \"{q.text}\" before moving on. {how_to_answer(q)}"
    if q.kind == "one" and len(values) > 1:
        return ("This question takes only one answer, but more than one arrived. "
                "That's a problem on our side, not yours. Reload the page and pick again.")
    for v in values:
        if v in q.options:
            continue
        if q.pattern is None:
            return (f"\"{v}\" isn't one of the current choices. The options may have changed "
                    "since you last saved, so please pick again.")
        if not re.fullmatch(q.pattern, v):
            return f"\"{v}\" doesn't match what this question expects. {q.format_hint}"
    return None


def saved_values(prefs: Preferences, q: Question) -> list[str]:
    value = getattr(prefs, q.field)
    if value is None:
        return []
    return value if isinstance(value, list) else [str(value)]


def first_unanswered(prefs: Preferences) -> tuple[Question, str] | None:
    for q in QUESTIONS:
        error = answer_error(q, saved_values(prefs, q))
        if error:
            return q, error
    return None


class Progress(BaseModel):
    preferences: Preferences
    next_field: str | None
    message: str | None


def progress(prefs: Preferences) -> Progress:
    missing = first_unanswered(prefs)
    if missing is None:
        return Progress(preferences=prefs, next_field=None, message=None)
    q, message = missing
    return Progress(preferences=prefs, next_field=q.field, message=message)


def dealbreakers(preferences: Preferences) -> dict[str, str]:
    items = {name: AVOID_OPTIONS.get(name, "") for name in preferences.avoid}
    if isinstance(preferences.max_years, int):
        items[f"Asks for more than {preferences.max_years} years of experience"] = (
            "Requires more professional experience than this"
        )
    return items
