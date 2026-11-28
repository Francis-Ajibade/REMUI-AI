"""Model name -> chat model. Claude via Anthropic, others via OpenRouter."""

from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI

from pipeline.graph.prompts.analyze import master_block
from pipeline.master import Master
from pipeline.settings import Env

OPENROUTER = "https://openrouter.ai/api/v1"


def is_claude(model: str) -> bool:
    return model.startswith("claude-")


def chat_model(env: Env, model: str, timeout: int = 180):
    if is_claude(model):
        return ChatAnthropic(model=model, api_key=env.anthropic_api_key, max_tokens=16000,
                             max_retries=3, timeout=timeout)
    return ChatOpenAI(model=model, api_key=env.openrouter_api_key, base_url=OPENROUTER, max_tokens=16000,
                      max_retries=3, timeout=timeout)


def user_message(master: Master, model: str, text: str) -> HumanMessage:
    master_part = {"type": "text", "text": master_block(master)}
    if is_claude(model):
        master_part["cache_control"] = {"type": "ephemeral"}  # Claude only; other models cache on their own
    return HumanMessage(content=[master_part, {"type": "text", "text": text}])
