"""Gọi MCP qua LiteLLM /mcp. Khóa gateway và JWT người gọi đi ở hai header riêng; từng MCP server tự kiểm JWT."""
from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from day28.trace import HOOKS


@asynccontextmanager
async def session(litellm_url: str, litellm_key: str, jwt: str, servers: list[str], transport=None):
    headers = {"x-litellm-api-key": f"Bearer {litellm_key}", **{f"x-mcp-{s}-authorization": f"Bearer {jwt}" for s in servers}}
    async with (
        httpx.AsyncClient(headers=headers, timeout=30, transport=transport, event_hooks=HOOKS) as http,
        streamable_http_client(f"{litellm_url}/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write) as s,
    ):
        await s.initialize()
        yield s


def text_of(result) -> str:
    return "\n".join(c.text for c in result.content if getattr(c, "text", None))
