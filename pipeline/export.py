"""Resume lines -> LaTeX -> PDF, from one fixed template."""

import re
import subprocess
from pathlib import Path

from pypdf import PdfReader

from pipeline.graph.schemas import Addition, Resume
from pipeline.master import Experience, Master, Project, Skill, is_course

GROUPS = ["Languages", "Web & APIs", "AI & ML", "Data & Tools", "Practices"]
LABELS = {"familiar": " (familiar)", "coursework": " (coursework)"}
STACK_ITEMS = 5
MAX_COURSES = 6
PROVINCES = {"New Brunswick": "NB", "Nova Scotia": "NS", "Prince Edward Island": "PE", "Ontario": "ON",
             "Quebec": "QC", "British Columbia": "BC", "Alberta": "AB", "Manitoba": "MB", "Saskatchewan": "SK",
             "Newfoundland and Labrador": "NL"}

# Jake's Resume template (github.com/jakegut/resume, MIT license)
PREAMBLE = r"""\documentclass[letterpaper,11pt]{article}
\usepackage{latexsym}
\usepackage[empty]{fullpage}
\usepackage{titlesec}
\usepackage[usenames,dvipsnames]{color}
\usepackage{enumitem}
\usepackage[hidelinks]{hyperref}
\usepackage{fancyhdr}
\usepackage[english]{babel}
\usepackage{tabularx}
\ifdefined\pdfgentounicode
  \input{glyphtounicode}
  \pdfgentounicode=1
\fi

\pagestyle{fancy}
\fancyhf{}
\fancyfoot{}
\renewcommand{\headrulewidth}{0pt}
\renewcommand{\footrulewidth}{0pt}

\addtolength{\oddsidemargin}{-0.5in}
\addtolength{\evensidemargin}{-0.5in}
\addtolength{\textwidth}{1in}
\addtolength{\topmargin}{-.5in}
\addtolength{\textheight}{1.0in}

\urlstyle{same}
\raggedbottom
\raggedright
\setlength{\tabcolsep}{0in}

\titleformat{\section}{\vspace{-4pt}\scshape\raggedright\large}{}{0em}{}[\color{black}\titlerule \vspace{-5pt}]

\newcommand{\resumeItem}[1]{\item\small{{#1 \vspace{-2pt}}}}
\newcommand{\resumeSubheading}[4]{
  \vspace{-2pt}\item
    \begin{tabular*}{0.97\textwidth}[t]{>{\raggedright\arraybackslash}p{0.74\textwidth}@{\extracolsep{\fill}}r}
      \textbf{#1} & #2 \\
      \textit{\small#3} & \textit{\small #4} \\
    \end{tabular*}\vspace{-7pt}
}
\newcommand{\resumeProjectHeading}[2]{
    \item
    \begin{tabular*}{0.97\textwidth}{>{\raggedright\arraybackslash}p{0.96\textwidth}@{\extracolsep{\fill}}r}
      \small#1 & #2 \\
    \end{tabular*}\vspace{-7pt}
}
\renewcommand\labelitemii{$\vcenter{\hbox{\tiny$\bullet$}}$}
\newcommand{\resumeSubHeadingListStart}{\begin{itemize}[leftmargin=0.15in, label={}]}
\newcommand{\resumeSubHeadingListEnd}{\end{itemize}}
\newcommand{\resumeItemListStart}{\begin{itemize}}
\newcommand{\resumeItemListEnd}{\end{itemize}\vspace{-5pt}}
"""
SEPARATOR = r" \textbar{} "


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


def items(texts: list[str]) -> list[str]:
    return [r"      \resumeItemListStart", *[rf"        \resumeItem{{{t}}}" for t in texts], r"      \resumeItemListEnd"]


def href(link: str) -> str:
    url = link if link.startswith(("http://", "https://", "mailto:")) else f"https://{link}"
    return url.replace("%", r"\%").replace("#", r"\#")


def header(master: Master) -> list[str]:
    profile = master.profile
    contact = [tex(short_place(profile.location)), tex(profile.phone or "")]
    contact.append(rf"\href{{{href('mailto:' + profile.email)}}}{{\underline{{{tex(profile.email)}}}}}")
    contact += [rf"\href{{{href(link)}}}{{\underline{{{tex(link)}}}}}" for link in profile.links]
    return [r"\begin{center}",
            rf"    \textbf{{\Huge \scshape {tex(profile.resume_name)}}} \\ \vspace{{1pt}}",
            r"    \small " + SEPARATOR.join(c for c in contact if c),
            r"\end{center}", ""]


def courses(resume: Resume, known: list[str]) -> list[str]:
    """Pick the courses to show."""
    picked = [c for c in resume.coursework if c in known]
    return (picked or known)[:MAX_COURSES]


def project_block(title: str, entries, projects: dict[str, Project]) -> list[str]:
    out = [rf"\section{{{title}}}", r"  \resumeSubHeadingListStart"]
    for entry in entries:
        project = projects[entry.entry_id]
        stack = tex(", ".join(project.stack[:STACK_ITEMS]))
        name = rf"\textbf{{{tex(project_name(project))}}}" + (SEPARATOR + rf"\emph{{{stack}}}" if stack else "")
        out += [rf"    \resumeProjectHeading{{{name}}}{{}}", *items([tex(line.text) for line in entry.lines])]
    return out + [r"  \resumeSubHeadingListEnd", ""]


def to_latex(resume: Resume, master: Master, additions: list[Addition], extended: bool = False) -> str:
    """Build the LaTeX document."""
    jobs = {job.id: job for job in master.experience}
    jobs |= {a.id: Experience(id=a.id, title=a.title or "", org=a.org or "", dates=a.dates or "")
             for a in additions if a.kind == "experience"}
    projects = {project.id: project for project in master.projects}

    out = [PREAMBLE, r"\begin{document}", "", *header(master)]

    if resume.summary:
        out += [r"\section{Summary}", r"\begin{itemize}[leftmargin=0.15in, label={}]",
                rf"  \small{{\item{{{tex(resume.summary)}}}}}", r"\end{itemize}", ""]

    out += [r"\section{Education}", r"  \resumeSubHeadingListStart"]
    for e in master.education:
        dates = e.extended_dates if extended and e.extended_dates else e.dates
        out.append(rf"    \resumeSubheading{{{tex(e.institution)}}}{{{tex(e.location)}}}"
                   rf"{{{tex(e.degree)}}}{{{tex(dates)}}}")
        extra = [rf"\textbf{{Relevant Coursework}}: {tex(', '.join(courses(resume, e.coursework)))}"] if e.coursework else []
        extra += [rf"\textbf{{Award}}: {tex(award)}" for award in e.awards]
        if extra:
            out += items(extra)
    out += [r"  \resumeSubHeadingListEnd", ""]

    own = [e for e in resume.projects if not is_course(projects[e.entry_id])]
    course = [e for e in resume.projects if is_course(projects[e.entry_id])]
    if own:  # projects first for students
        out += project_block("Projects", own, projects)
    if course:
        out += project_block("Course Projects", course, projects)

    if resume.experience:
        out += [r"\section{Experience}", r"  \resumeSubHeadingListStart"]
        for entry in resume.experience:
            job = jobs[entry.entry_id]
            out += [rf"    \resumeSubheading{{{tex(job.title)}}}{{{tex(job.dates)}}}"
                    rf"{{{tex(job.org)}}}{{{tex(short_place(job.location or ''))}}}",
                    *items([tex(line.text) for line in entry.lines])]
        out += [r"  \resumeSubHeadingListEnd", ""]

    groups = skill_groups(resume, master, additions)
    if groups:
        rows = r" \\ ".join(rf"\textbf{{{tex(name)}}}{{: {tex(', '.join(names))}}}" for name, names in groups)
        out += [r"\section{Technical Skills}", r"\begin{itemize}[leftmargin=0.15in, label={}]",
                rf"  \small{{\item{{{rows}}}}}", r"\end{itemize}", ""]

    out.append(r"\end{document}")
    return "\n".join(out) + "\n"


UNESCAPED_DOLLAR = re.compile(r"(?<!\\)\$")


def document_problems(source: str, master: Master, extended: bool = False) -> list[str]:
    """Check the LaTeX before it compiles."""
    profile, body = master.profile, source.split(r"\begin{document}", 1)[-1]
    problems = []
    if not profile.phone:
        problems.append("no phone number in master.yaml")
    for site in ("linkedin.com", "github.com"):
        if not any(site in link for link in profile.links):
            problems.append(f"no {site} link in master.yaml")
    for label, value in [("phone number", profile.phone), ("email", profile.email), *[("link", l) for l in profile.links]]:
        if value and tex(value) not in body:
            problems.append(f"the {label} is missing from the header")
    if UNESCAPED_DOLLAR.search(body):
        problems.append("an unescaped $ would turn text into LaTeX math")
    for e in master.education:
        if extended and not e.extended_dates:
            problems.append(f"this role needs the extended graduation date but {e.id} has no extended_dates")
        elif tex(e.extended_dates if extended else e.dates) not in body:
            problems.append(f"{e.id}: the graduation date on the page is not the one this role needs")
    return problems


def render(resume: Resume, master: Master, additions: list[Addition], folder: Path, extended: bool = False) -> Path:
    source_text = to_latex(resume, master, additions, extended)
    problems = document_problems(source_text, master, extended)
    if problems:
        raise ValueError("Resume blocked before compiling: " + "; ".join(problems))
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / "resume.tex"
    source.write_text(source_text)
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
            if len(entry.lines) < 2:
                continue
            for line_i, line in enumerate(entry.lines):
                if found is None or line.priority <= found[0]:
                    found = (line.priority, section, entry_i, line_i)
    return found[1:] if found else None


def fit_to_page(resume: Resume, master: Master, additions: list[Addition],
                folder: Path, extended: bool = False) -> tuple[Resume, Path, list[str]]:
    """Drop the lowest-priority line and re-render until it fits one page."""
    dropped: list[str] = []
    pdf = render(resume, master, additions, folder, extended)
    while len(PdfReader(pdf).pages) > 1:
        pick = lowest_priority(resume)
        if pick is None:
            break
        resume, text = without(resume, pick)
        dropped.append(text)
        pdf = render(resume, master, additions, folder, extended)
    return resume, pdf, dropped
