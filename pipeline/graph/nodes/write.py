"""Writer nodes: a full draft in round 1, patches after."""

from collections.abc import Callable

from langchain_core.messages import SystemMessage

from pipeline.graph.llm import chat_model, user_message
from pipeline.graph.prompts.write import PATCH_SYSTEM, SYSTEM
from pipeline.graph.schemas import Draft, PatchDraft
from pipeline.master import Master
from pipeline.settings import Env


def build_writer(env: Env):
    return chat_model(env, env.writer_model).with_structured_output(Draft, method="json_schema")


def build_patcher(env: Env):
    return chat_model(env, env.writer_model).with_structured_output(PatchDraft, method="json_schema")


def chunk_text(chunk) -> str:
    """Text of one streamed chunk."""
    content = getattr(chunk, "content", "")
    if isinstance(content, str):
        return content
    return "".join(part.get("text", "") for part in content if isinstance(part, dict))


async def call(runnable, messages, on_text: Callable[[str], None] | None):
    if on_text is None or not hasattr(runnable, "astream_events"):
        return await runnable.ainvoke(messages)
    text, final = "", None
    async for event in runnable.astream_events(messages, version="v2"):
        if event["event"] == "on_chat_model_stream":
            piece = chunk_text(event["data"]["chunk"])
            if piece:
                text += piece
                on_text(text)
        elif event["event"] == "on_parser_end":
            final = event["data"]["output"]
    if final is None:
        raise ValueError("the stream ended without a parsed result")
    return final


async def write(writer, model: str, master: Master, job_text: str, system: str = SYSTEM,
                on_text: Callable[[str], None] | None = None):
    return await call(writer, [SystemMessage(content=system), user_message(master, model, job_text)], on_text)


async def patch(patcher, model: str, master: Master, patch_text: str,
                on_text: Callable[[str], None] | None = None) -> PatchDraft:
    return await write(patcher, model, master, patch_text, system=PATCH_SYSTEM, on_text=on_text)
