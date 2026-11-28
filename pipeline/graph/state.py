"""State carried between tailoring steps."""

from typing import TypedDict

from pipeline.analyzer import JobAnalysis
from pipeline.graph.schemas import Answer, Draft, Keyword, Mistake, Question, Research, Resume, Review
from pipeline.sources.job import Job


class JobState(TypedDict, total=False):
    job: Job
    analysis: JobAnalysis
    folder: str
    research: Research | None  # None when research is skipped
    round: int  # hidden from the Reviewer
    draft: Draft
    clean: Resume  # draft after verify
    problems: list[Mistake]
    trimmed: list[str]
    review: Review
    target: list[Keyword]  # round-1 keywords, the fixed target
    to_fix: list[str]  # empty means stop
    keyword_hits: int
    keyword_total: int
    questions: list[Question]
    new_answers: list[Answer]
    declined: list[Answer]  # my "no" and "learning" answers, never claimed
    known: list[Answer]  # my answers from other jobs, used as evidence
    best: Draft
    best_score: list  # [over one page, left to fix], lower is better
    pdf: str
