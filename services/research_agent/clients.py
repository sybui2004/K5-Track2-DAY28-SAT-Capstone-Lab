"""Hai thứ research-agent cần từ ngoài: tìm tài liệu (MCP) và mô hình. Cả hai đều đi qua LiteLLM."""
import json

import httpx

from day28.auth import issue
from day28.mcp_client import session, text_of
from day28.trace import HOOKS


class Knowledge:
    def __init__(self, litellm_url: str, litellm_key: str, jwt_secret: str, transport=None):
        self.url, self.key, self.secret, self.transport = litellm_url, litellm_key, jwt_secret, transport

    async def search(self, question: str) -> list[dict]:
        jwt = issue("research-agent", "research", 120, self.secret)
        async with session(self.url, self.key, jwt, ["mcp_knowledge"], self.transport) as mcp:
            result = await mcp.call_tool("mcp_knowledge-search_documents", {"query": question, "top_k": 4})
        if result.isError:
            raise RuntimeError(f"search_documents lỗi: {text_of(result)[:200]}")
        return json.loads(text_of(result))["documents"]


class Llm:
    def __init__(self, litellm_url: str, litellm_key: str, transport=None):
        self.http = httpx.AsyncClient(base_url=litellm_url, headers={"authorization": f"Bearer {litellm_key}"}, timeout=50, transport=transport, event_hooks=HOOKS)

    async def complete(self, system: str, user: str) -> str:
        r = await self.http.post("/v1/chat/completions", json={
            "model": "llm", "temperature": 0, "max_tokens": 4000,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        r.raise_for_status()
        answer = (r.json()["choices"][0]["message"]["content"] or "").strip()
        if not answer:
            raise RuntimeError("mô hình trả câu rỗng")
        return answer
