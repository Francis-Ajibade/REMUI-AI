"""Resume lines -> LaTeX -> PDF, from one fixed template."""

import re
import subprocess
from pathlib import Path

from pypdf import PdfReader

from pipeline.graph.schemas import Addition, Resume
from pipeline.master import Experience, Master, Project, Skill

NAVY = "1F3A5F"
GROUPS = ["Languages", "Web & APIs", "AI & ML", "Data & Tools", "Practices"]
LABELS = {"familiar": " (familiar)", "coursework": " (coursework)"}
STACK_ITEMS = 5
PROVINCES = {"New Brunswick": "NB", "Nova Scotia": "NS", "Prince Edward Island": "PE", "Ontario": "ON",
             "Quebec": "QC", "British Columbia": "BC", "Alberta": "AB", "Manitoba": "MB", "Saskatchewan": "SK",
             "Newfoundland and Labrador": "NL"}

PREAMBLE = r"""\documentclass[10pt,letterpaper]{article}
\usepackage[left=0.55in,right=0.55in,top=0.45in,bottom=0.45in]{geometry}
\usepackage{fontspec}
\setmainfont{texgyreheros}[Extension=.otf,UprightFont=*-regular,BoldFont=*-bold,
  ItalicFont=*-italic,BoldItalicFont=*-bolditalic]
\usepackage[dvipsnames]{xcolor}
\definecolor{accent}{HTML}{%(navy)s}
\usepackage{titlesec}
\usepackage{enumitem}
\usepackage[hidelinks]{hyperref}
\pagestyle{empty}
\setlength{\parindent}{0pt}
\linespread{1.0}
\hyphenpenalty=10000
\exhyphenpenalty=10000
\emergencystretch=2em
\titleformat{\section}{\color{accent}\large\bfseries}{}{0pt}{}[{\color{accent}\titlerule[0.6pt]}]
\titlespacing*{\section}{0pt}{7pt}{3pt}
\setlist[itemize]{label={\small\textbullet},leftmargin=1.4em,itemsep=0pt,topsep=1pt,parsep=0pt,partopsep=0pt}
\newcommand{\entry}[2]{\par\vspace{2pt}\textbf{#1}\hfill #2\par}
\newcommand{\group}[2]{\textbf{#1:} #2\par}
"""


def tex(text: str) -> str:
    """Escape LaTeX special characters."""
    out = text.replace("\\", r"\textbackslash{}")
    out = re.sub(r"([&%$#_{}])", r"\\\1", out)
    out = out.replace("~", r"\textasciitilde{}").replace("^", r"\textasciicircum{}")
    return out.replace(" - ", " – ")  # en dash only (Rule 6)


def short_place(location: str) -> str:
    parts = [p.strip() for p in location.split(",") if p.strip() and p.strip() != "Canada"]
    return ", ".join(PROVINCES.get(p, p) for p in parts)


def project_name(project: Project) -> str:
    return f"{project.name} (in progress)" if project.status == "in_progress" else project.name


def skill_label(skill: Skill) -> str:
    return skill.name + LABELS.get(skill.level, "")


def addition_skill(addition: Addition) -> str:
    # skill additions must be names, not whole answers
    return re.split(r"[.;:(]", addition.text, maxsplit=1)[0].strip()[:40]


def skill_groups(resume: Resume, master: Master, additions: list[Addition]) -> list[tuple[str, list[str]]]:
    known = {s.id: s for s in master.skills}
    extra = {a.id: a for a in additions if a.kind == "skill"}
    grouped: dict[str, list[str]] = {g: [] for g in [*GROUPS, "Learning"]}
    for skill_id in resume.skills:
        if skill_id in known:
            skill = known[skill_id]
            grouped["Learning" if skill.level == "learning" else skill.group].append(skill_label(skill))
        elif skill_id in extra:
            grouped["Data & Tools"].append(addition_skill(extra[skill_id]))
    return [(g, names) for g, names in grouped.items() if names]


def bullets(lines) -> list[str]:
    return [r"\begin{itemize}", *[rf"  \item {tex(line.text)}" for line in lines], r"\end{itemize}"]


def to_latex(resume: Resume, master: Master, additions: list[Addition]) -> str:
    jobs = {job.id: job for job in master.experience}
    jobs |= {a.id: Experience(id=a.id, title=a.title or "", org=a.org or "", dates=a.dates or "")
             for a in additions if a.kind == "experience"}
    projects = {project.id: project for project in master.projects}
    profile = master.profile
    contact = [short_place(profile.location), profile.email, *profile.links]

    out = [PREAMBLE % {"navy": NAVY}, r"\begin{document}", "",
           r"\begin{center}",
           rf"  {{\color{{accent}}\fontsize{{20}}{{24}}\selectfont\bfseries {tex(profile.resume_name)}}}\\[2pt]",
           r"  {\small " + r" \quad|\quad ".join(tex(c) for c in contact if c) + "}",
           r"\end{center}", r"\vspace{-6pt}", ""]

    if resume.summary:
        out += [r"\section*{Summary}", tex(resume.summary), ""]

    out.append(r"\section*{Education}")
    for e in master.education:
        out.append(rf"\entry{{{tex(e.institution)}, {tex(e.degree)}}}{{{tex(e.dates)}}}")
        if e.coursework:
            out.append(rf"\group{{Coursework}}{{{tex(', '.join(e.coursework))}}}")
        for award in e.awards:
            out.append(rf"\group{{Award}}{{{tex(award)}}}")
    out.append("")

    if resume.projects:  # projects first for students
        out.append(r"\section*{Projects}")
        for entry in resume.projects:
            project = projects[entry.entry_id]
            stack = ", ".join(project.stack[:STACK_ITEMS])
            out += [rf"\entry{{{tex(project_name(project))}}}{{{tex(stack)}}}", *bullets(entry.lines)]
        out.append("")

    if resume.experience:
        out.append(r"\section*{Experience}")
        for entry in resume.experience:
            job = jobs[entry.entry_id]
            out += [rf"\entry{{{tex(job.title)}, {tex(job.org)}}}{{{tex(job.dates)}}}", *bullets(entry.lines)]
        out.append("")

    groups = skill_groups(resume, master, additions)
    if groups:
        out.append(r"\section*{Technical Skills}")
        out += [rf"\group{{{tex(name)}}}{{{tex(', '.join(names))}}}" for name, names in groups]
        out.append("")

    out.append(r"\end{document}")
    return "\n".join(out) + "\n"


def render(resume: Resume, master: Master, additions: list[Addition], folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / "resume.tex"
    source.write_text(to_latex(resume, master, additions))
    done = subprocess.run(["tectonic", "--keep-logs", "--outdir", str(folder), str(source)],
                          capture_output=True, text=True, timeout=180)
    if done.returncode != 0:  # keep the log in the folder; raise the error type only
        raise RuntimeError("tectonic could not compile resume.tex (see resume.log)")
    return folder / "resume.pdf"


def keep_version(pdf: Path) -> None:
    """Move the current resume to versions/resume-vN.pdf before replacing it."""
    if not pdf.exists():
        return
    versions = pdf.parent / "versions"
    versions.mkdir(exist_ok=True)
    pdf.rename(versions / f"resume-v{len(list(versions.glob('*.pdf'))) + 1}.pdf")


def without(resume: Resume, drop: tuple[str, int, int]) -> tuple[Resume, str]:
    new = resume.model_copy(deep=True)
    section, entry_i, line_i = drop
    entries = new.experience if section == "experience" else new.projects
    text = entries[entry_i].lines.pop(line_i).text
    new.experience = [e for e in new.experience if e.lines]
    new.projects = [e for e in new.projects if e.lines]
    return new, text


def lowest_priority(resume: Resume) -> tuple[str, int, int] | None:
    found = None
    for section, entries in (("experience", resume.experience), ("projects", resume.projects)):
        for entry_i, entry in enumerate(entries):
            for line_i, line in enumerate(entry.lines):
                if found is None or line.priority <= found[0]:
                    found = (line.priority, section, entry_i, line_i)
    return found[1:] if found else None


def fit_to_page(resume: Resume, master: Master, additions: list[Addition],
                folder: Path) -> tuple[Resume, Path, list[str]]:
    """Drop the lowest-priority line and re-render until it fits one page."""
    dropped: list[str] = []
    pdf = render(resume, master, additions, folder)
    while len(PdfReader(pdf).pages) > 1:
        pick = lowest_priority(resume)
        if pick is None:
            break
        resume, text = without(resume, pick)
        dropped.append(text)
        pdf = render(resume, master, additions, folder)
    return resume, pdf, dropped
