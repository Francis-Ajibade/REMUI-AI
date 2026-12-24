"""Merge a round-2 patch into the previous draft."""

from collections.abc import Iterator

from pipeline.graph.schemas import Draft, Entry, Line, PatchDraft, Resume


def walk(resume: Resume) -> Iterator[tuple[str, str, Entry, Line]]:
    """Every line in document order as (line_id, section, entry, line)."""
    n = 0
    for section, entries in (("EXPERIENCE", resume.experience), ("PROJECTS", resume.projects)):
        for entry in entries:
            for line in entry.lines:
                n += 1
                yield f"L{n}", section, entry, line


def apply_patch(resume: Resume, patch: PatchDraft, jobs: frozenset[str] = frozenset(),
                projects: frozenset[str] = frozenset()) -> Resume:
    new = resume.model_copy(deep=True)
    lines = {lid: (entry, line) for lid, _, entry, line in walk(new)}
    entries = {e.entry_id: e for e in [*new.experience, *new.projects]}
    delete: list[Line] = []
    for change in patch.changes:
        if change.line_id == "new":
            if not (change.text and change.evidence_ids):
                continue
            entry = entries.get(change.entry_id or "")
            if entry is None and change.entry_id in jobs | projects:
                entry = Entry(entry_id=change.entry_id, lines=[])
                entries[change.entry_id] = entry
                (new.experience if change.entry_id in jobs else new.projects).append(entry)
            if entry is not None:
                entry.lines.append(Line(text=change.text, evidence_ids=change.evidence_ids[:2],
                                        priority=change.priority))
        elif change.line_id in lines:
            _, line = lines[change.line_id]
            if not change.text:
                delete.append(line)
                continue
            line.text = change.text
            if change.evidence_ids:
                line.evidence_ids = change.evidence_ids[:2]
    for entry in entries.values():
        entry.lines = [line for line in entry.lines if not any(line is d for d in delete)]
    new.experience = [e for e in new.experience if e.lines]
    new.projects = [e for e in new.projects if e.lines]
    if patch.summary is not None:
        new.summary = patch.summary
    if patch.skills is not None:
        new.skills = patch.skills
    if patch.coursework is not None:
        new.coursework = patch.coursework
    return new


def merge(previous: Draft, patch: PatchDraft, jobs: frozenset[str] = frozenset(),
          projects: frozenset[str] = frozenset()) -> Draft:
    return Draft(keywords=previous.keywords, resume=apply_patch(previous.resume, patch, jobs, projects),
                 questions=previous.questions + patch.questions,
                 additions=previous.additions + patch.additions)
