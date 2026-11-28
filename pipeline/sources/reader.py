import httpx

READER = "https://r.jina.ai/"


async def read_page(client: httpx.AsyncClient, url: str) -> str:
    response = await client.get(READER + url)
    response.raise_for_status()
    return response.text.strip()
