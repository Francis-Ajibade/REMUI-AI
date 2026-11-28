"""Reviewer node: one structured review per round."""

from langchain_core.messages import SystemMessage

from pipeline.graph.llm import chat_model, user_message
from pipeline.graph.prompts.review import SYSTEM
from pipeline.graph.schemas import Review
from pipeline.master import Master
from pipeline.settings import Env


def build_reviewer(env: Env):
    return chat_model(env, env.reviewer_model).with_structured_output(Review, method="json_schema")


async def review(reviewer, model: str, master: Master, review_text: str) -> Review:
    return await reviewer.ainvoke([SystemMessage(content=SYSTEM), user_message(master, model, review_text)])
