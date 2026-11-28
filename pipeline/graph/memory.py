"""Answers already given, so no run asks again."""

import re

from pipeline.graph.schemas import Answer, Question

PLACEHOLDER = "type"  # placeholder from an old Telegram button, not an answer
DECLINED = ("no", "learning")


def topic(about: str) -> frozenset[str]:
    """A question's subject as a set of words."""
    return frozenset(re.findall(r"[a-z0-9+#.]+", about.lower()))


def usable(answers: list[Answer]) -> list[Answer]:
    return [a for a in answers if a.reply.strip().lower() != PLACEHOLDER]


def known_answers(answers: list[Answer], this_job: list[Answer]) -> list[Answer]:
    """Latest answer per topic from other jobs."""
    own = {topic(a.question.about) for a in this_job}
    latest: dict[frozenset[str], Answer] = {}
    for answer in usable(answers):  # oldest first so later answers win
        key = topic(answer.question.about)
        if answer.reply not in DECLINED and key not in own:
            latest[key] = answer
    return list(latest.values())


def unasked(questions: list[Question], answered: list[Answer]) -> list[Question]:
    """Drop questions on topics already answered."""
    done = {topic(a.question.about) for a in answered}
    return [q for q in questions if topic(q.about) not in done]
