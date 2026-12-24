"""Checks on a Writer draft: unsupported lines are removed, gaps become questions."""

import re
from difflib import SequenceMatcher
from pathlib import Path

from pypdf import PdfReader

from pipeline.export import MAX_COURSES, addition_skill
from pipeline.graph.schemas import Addition, CodeKind, Entry, Keyword, Line, Mistake, Question, Resume
from pipeline.master import Bullet, Master

NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
COPY_RATIO = 0.9  # similarity at which a line counts as pasted
KEYWORD_TARGET = 0.8  # keyword share needed to stop


def sources(master: Master, additions: list[Addition]) -> dict[str, dict[str, Bullet]]:
    found = {e.id: {b.id: b for b in e.bullets} for e in [*master.experience, *master.projects]}
    for a in additions:
        target = a.id if a.kind == "experience" else a.entry_id
        if target and a.kind != "skill":
            found.setdefault(target, {})[a.id] = Bullet(id=a.id, text=a.text, tools=a.tools)
    return found


def tool_names(master: Master, additions: list[Addition]) -> set[str]:
    names = {s.name for s in master.skills} | {t for a in additions for t in a.tools}
    for entry in [*master.experience, *master.projects]:
        names |= {t for b in entry.bullets for t in b.tools}
    return names | {t for p in master.projects for t in p.stack}


def names_tool(text: str, tool: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(tool)}(?!\w)", text) is not None


def has_term(text: str, term: str) -> bool:
    return names_tool(text.lower(), term.lower())


def removal(line: Line, bullets: dict[str, Bullet]) -> tuple[CodeKind, str] | None:
    unknown = [i for i in line.evidence_ids if i not in bullets]
    if unknown:
        return "unbacked_line", f"{unknown[0]} is not a bullet or addition for this entry"
    backed = {n for i in line.evidence_ids for n in NUMBER.findall(bullets[i].text)}
    invented = [n for n in NUMBER.findall(line.text) if n not in backed]
    if invented:
        return "invented_number", f"{invented[0]} is not in {', '.join(line.evidence_ids)}; ask for the real number"
    return None


def blocked(text: str, never_claim: list[str]) -> str | None:
    return next((term for term in never_claim if names_tool(text, term)), None)


def unbacked_tools(line: Line, bullets: dict[str, Bullet], stack: set[str], tools: set[str]) -> list[str]:
    cited = [bullets[i] for i in line.evidence_ids]
    allowed = stack | {t for b in cited for t in b.tools}
    source = " ".join(b.text for b in cited)
    return [t for t in sorted(tools) if names_tool(line.text, t) and t not in allowed and not names_tool(source, t)]


def verify(resume: Resume, master: Master, additions: list[Addition]) -> tuple[Resume, list[Mistake], list[Question]]:
    by_entry = sources(master, additions)
    stacks = {p.id: set(p.stack) for p in master.projects}
    tools = tool_names(master, additions)
    removed: list[Mistake] = []
    questions: list[Question] = []

    def check(entry: Entry, section: set[str]) -> Entry | None:
        if entry.entry_id not in section:
            removed.extend(Mistake(kind="unbacked_line", line=line.text,
                                   note=f"{entry.entry_id} is not in this section") for line in entry.lines)
            return None
        bullets = by_entry.get(entry.entry_id, {})
        kept = []
        for line in entry.lines:
            term = blocked(line.text, master.never_claim)
            reason = removal(line, bullets) or (("blocked_term", f"{term} is on the never-claim list") if term else None)
            if reason:
                removed.append(Mistake(kind=reason[0], line=line.text, note=reason[1]))
                continue
            kept.append(line)
            questions.extend(Question(kind="tool", about=t, entry_id=entry.entry_id, line=line.text,
                                      ask=f"Did you use {t} here?")
                             for t in unbacked_tools(line, bullets, stacks.get(entry.entry_id, set()), tools))
        return Entry(entry_id=entry.entry_id, lines=kept) if kept else None

    jobs = {e.id for e in master.experience} | {a.id for a in additions if a.kind == "experience"}
    projects = {p.id for p in master.projects}
    skills = {s.id for s in master.skills} | {a.id for a in additions if a.kind == "skill"}
    removed += [Mistake(kind="unbacked_line", line=s, note=f"{s} is not a skill in master.yaml or your answers")
                for s in resume.skills if s not in skills]
    # check the summary's numbers
    backed = {n for bullets in by_entry.values() for b in bullets.values() for n in NUMBER.findall(b.text)}
    summary_problems = [Mistake(kind="invented_number", line=resume.summary,
                                note=f"{number} is not in the facts; the summary carries no new numbers")
                        for number in NUMBER.findall(resume.summary) if number not in backed]
    if term := blocked(resume.summary, master.never_claim):
        summary_problems.append(Mistake(kind="blocked_term", line=resume.summary,
                                        note=f"{term} is on the never-claim list"))
    removed += summary_problems
    names = {s.id: s.name for s in master.skills} | {a.id: addition_skill(a) for a in additions if a.kind == "skill"}
    shown_skills = []
    for skill_id in resume.skills:
        if skill_id not in skills:
            continue
        if term := blocked(names[skill_id], master.never_claim):
            removed.append(Mistake(kind="blocked_term", line=names[skill_id], note=f"{term} is on the never-claim list"))
            continue
        shown_skills.append(skill_id)
    known_courses = {c for e in master.education for c in e.coursework}
    removed += [Mistake(kind="unbacked_line", line=c, note="not a course in master.yaml")
                for c in resume.coursework if c not in known_courses]
    courses = [c for c in resume.coursework if c in known_courses]
    if len(courses) > MAX_COURSES:
        removed.append(Mistake(kind="too_many_courses", line=", ".join(courses),
                               note=f"{len(courses)} courses; only the first {MAX_COURSES} are shown"))
    clean = Resume(
        summary="" if summary_problems else resume.summary,
        experience=[e for e in (check(e, jobs) for e in resume.experience) if e],
        projects=[e for e in (check(e, projects) for e in resume.projects) if e],
        skills=shown_skills,
        coursework=courses[:MAX_COURSES],
    )
    return clean, removed, questions


def style_check(resume: Resume, master: Master, additions: list[Addition]) -> list[Mistake]:
    texts = {i: b.text.lower() for bullets in sources(master, additions).values() for i, b in bullets.items()}
    found = []
    if "—" in resume.summary:
        found.append(Mistake(kind="em_dash", line=resume.summary, note="use a comma or split the sentence"))
    for entry in [*resume.experience, *resume.projects]:
        for line in entry.lines:
            if "—" in line.text:
                found.append(Mistake(kind="em_dash", line=line.text, note="use a comma or split the sentence"))
            similar = max(((SequenceMatcher(None, line.text.lower(), texts[i]).ratio(), i)
                           for i in line.evidence_ids if i in texts), default=(0.0, ""))
            if similar[0] >= COPY_RATIO:
                found.append(Mistake(kind="copied_bullet", line=line.text,
                                     note=f"{similar[0]:.0%} the same wording as {similar[1]}; change the sentence "
                                          "structure, not just a few words"))
    return found


def shown_text(resume: Resume, master: Master, additions: list[Addition]) -> str:
    jobs = {e.id: f"{e.title} {e.org}" for e in master.experience}
    jobs |= {a.id: f"{a.title or ''} {a.org or ''}" for a in additions if a.kind == "experience"}
    projects = {p.id: p.name for p in master.projects}
    skills = {s.id: s.name for s in master.skills} | {a.id: addition_skill(a) for a in additions if a.kind == "skill"}
    parts = [resume.summary]
    parts += [f"{e.degree} {e.institution} {' '.join(e.coursework)} {' '.join(e.awards)}" for e in master.education]
    parts += [jobs.get(e.entry_id, "") for e in resume.experience]
    parts += [projects.get(e.entry_id, "") for e in resume.projects]
    parts += [line.text for e in [*resume.experience, *resume.projects] for line in e.lines]
    parts += [skills.get(s, "") for s in resume.skills]
    return "\n".join(parts)


def keyword_check(resume: Resume, master: Master, additions: list[Addition],
                  keywords: list[Keyword]) -> tuple[list[str], list[Mistake]]:
    on_page = shown_text(resume, master, additions)
    hits, missing = [], []
    for k in keywords:
        if has_term(on_page, k.term):
            hits.append(k.term)
        else:
            missing.append(Mistake(kind="missing_keyword", line=k.term,
                                   note="not on the resume; work it in where true"))
    return hits, missing


def page_check(pdf: Path) -> list[Mistake]:
    reader = PdfReader(pdf)
    if len(reader.pages) == 1:
        return []
    spill = sum(1 for page in reader.pages[1:] for line in page.extract_text().splitlines() if line.strip())
    return [Mistake(kind="over_one_page", line=pdf.name,
                    note=f"{spill} printed lines spill past page 1; cut or shorten at least that many")]


HARD = {"unbacked_line", "invented_number", "em_dash", "over_one_page", "blocked_term"}


def still_to_fix(problems: list[Mistake], hits: int, total: int) -> list[str]:
    to_fix = [f"{m.kind}: {m.note}" for m in problems if m.kind in HARD]
    if total and hits < KEYWORD_TARGET * total:
        to_fix.append(f"keywords: {hits} of {total} shown")
    return to_fix  # empty means stop

