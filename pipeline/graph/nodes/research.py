"""Researcher agent: search and page reader, with call limits."""

import re
from collections.abc import Callable

import httpx
from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware, ToolErrorMiddleware
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langchain_mcp_adapters.client import MultiServerMCPClient
from pydantic import BaseModel

from pipeline.graph.llm import chat_model
from pipeline.graph.prompts.research import SYSTEM, research_input
from pipeline.graph.schemas import Research
from pipeline.settings import Env
from pipeline.sources import reader
from pipeline.sources.job import Job

TAVILY_MCP = "https://mcp.tavily.com/mcp/"
PAGE_CHARS = 6000  # about 1,500 tokens per page


@tool
async def read_page(url: str) -> str:
    """Read one web page as plain text. Use it on the most useful search results."""
    if "linkedin.com" in url.lower():
        return "LinkedIn pages are not read. Use what the search result showed."
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        return (await reader.read_page(client, url))[:PAGE_CHARS]


def tool_failed(error: Exception, request) -> str:
    # report the error type and let the research continue
    return f"{request.tool_call['name']} failed ({type(error).__name__}). Try another page or search."


async def tavily_search(env: Env):
    """Get Tavily's search tool."""
    if env.tavily_api_key is None:
        raise RuntimeError("TAVILY_API_KEY is not set")
    client = MultiServerMCPClient({"tavily": {
        "transport": "streamable_http", "url": TAVILY_MCP,
        "headers": {"Authorization": f"Bearer {env.tavily_api_key.get_secret_value()}"}}})
    search = [t for t in await client.get_tools() if t.name == "tavily_search"]
    if not search:
        raise RuntimeError("Tavily's MCP server has no tavily_search tool")
    return search[0]


async def build_researcher(env: Env, system: str = SYSTEM, response_format: type[BaseModel] = Research):
    """Build the Researcher with the given system prompt and answer shape."""
    return create_agent(
        chat_model(env, env.researcher_model), [await tavily_search(env), read_page],
        system_prompt=system, response_format=response_format,
        middleware=[
            ToolCallLimitMiddleware(tool_name="tavily_search", run_limit=4),
            ToolCallLimitMiddleware(tool_name="read_page", run_limit=4),
            ModelCallLimitMiddleware(run_limit=12, exit_behavior="end"),
            ToolErrorMiddleware(tool_failed),  # API retries happen in chat_model
        ])


URL = re.compile(r"https?://[^\s\"'<>\\)\]]+")


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    return " ".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)


def same(url: str) -> str:
    return url.rstrip("/.,")


def seen_urls(messages: list) -> set[str]:
    """URLs the Researcher saw in search results or pages it read."""
    urls = set()
    for m in messages:
        if isinstance(m, AIMessage):
            urls |= {same(c["args"]["url"]) for c in m.tool_calls if c["name"] == "read_page" and "url" in c["args"]}
        elif isinstance(m, ToolMessage) and m.name == "tavily_search":
            urls |= {same(u) for u in URL.findall(text_of(m.content))}
    return urls


def keep_cited(found: Research, urls: set[str]) -> Research:
    # drop facts whose URL never came back from a search or read
    return found.model_copy(update={"facts": [f for f in found.facts if same(f.source_url) in urls]})


Step = Callable[[str, str], None]  # (kind, what): ("search", query), ("read", url), ("found", summary)


async def research(agent, job: Job, on_step: Step | None = None) -> Research:
    """Research one job's company."""
    return await run_research(agent, research_input(job), on_step)


async def run_research(agent, text: str, on_step: Step | None = None) -> Research:
    """Run the Researcher; on_step reports each search and read."""
    result = await run_agent(agent, text, on_step)
    return keep_cited(result["structured_response"], seen_urls(result["messages"]))


async def run_agent(agent, text: str, on_step: Step | None = None) -> dict:
    """Run an agent and return its final state."""
    inputs = {"messages": [HumanMessage(text)]}
    if on_step is None or not hasattr(agent, "astream"):
        result = await agent.ainvoke(inputs)
    else:
        result, told = {}, 0
        async for result in agent.astream(inputs, stream_mode="values"):
            messages = result.get("messages", [])
            for message in messages[told:]:
                report(message, on_step)
            told = len(messages)
    return result


def report(message, on_step: Step) -> None:
    if isinstance(message, AIMessage):
        for call in message.tool_calls:
            if call["name"] == "tavily_search":
                on_step("search", str(call["args"].get("query", "")))
            elif call["name"] == "read_page":
                on_step("read", str(call["args"].get("url", "")))
    elif isinstance(message, ToolMessage) and message.name == "tavily_search":
        on_step("found", f"{len(URL.findall(text_of(message.content)))} results")
