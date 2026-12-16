"""Ba backend của agent: MCP qua LiteLLM, sandbox-runner, research-agent (A2A)."""
import time
import uuid
from dataclasses import dataclass

import httpx

from day28.mcp_client import session, text_of
from day28.trace import HOOKS

SERVERS = ["mcp_data", "mcp_knowledge", "mcp_actions"]
CATALOG_TTL = 300


@dataclass(frozen=True)
class ToolSpec:
    name: str  # tên ngắn: read_crm
    description: str
    schema: dict


def offered(schema: dict) -> dict:
    """Schema đưa cho mô hình: mọi tham số đều bắt buộc, tham số không dùng thì điền null hoặc giá trị mặc định.

    Có nhà cung cấp (đo được ở một nơi phía sau OpenRouter) bỏ hẳn mọi tham số không bắt buộc, nên mô hình lặp mãi một lời gọi thiếu.
    """
    return {**schema, "required": list(schema.get("properties", {}))}


class McpGateway:
    def __init__(self, litellm_url: str, litellm_key: str, transport=None):
        self.url, self.key, self.transport = litellm_url, litellm_key, transport
        self._cache: tuple[float, list[ToolSpec], dict[str, str]] | None = None

    def _session(self, jwt: str):
        return session(self.url, self.key, jwt, SERVERS, self.transport)

    async def catalog(self, jwt: str) -> list[ToolSpec]:
        """Danh sách công cụ giống nhau cho mọi vai trò nên cache chung được. JWT không bao giờ nằm trong cache."""
        if self._cache is None or time.monotonic() - self._cache[0] > CATALOG_TTL:
            async with self._session(jwt) as mcp:
                tools = (await mcp.list_tools()).tools
            if len({t.name.split("-", 1)[0] for t in tools}) < len(SERVERS):
                raise RuntimeError("LiteLLM chưa thấy đủ ba MCP server")  # không cache danh sách thiếu
            full = {t.name.split("-", 1)[1]: t.name for t in tools}
            specs = [ToolSpec(t.name.split("-", 1)[1], t.description or "", offered(t.inputSchema)) for t in tools]
            self._cache = (time.monotonic(), specs, full)
        return self._cache[1]

    async def call(self, name: str, args: dict, jwt: str) -> tuple[str, bool]:
        """Trả (văn bản kết quả, có lỗi không)."""
        await self.catalog(jwt)
        async with self._session(jwt) as mcp:
            result = await mcp.call_tool(self._cache[2][name], args)
        return text_of(result), bool(result.isError)


class Sandbox:
    def __init__(self, url: str, token: str, transport=None):
        self.http = httpx.AsyncClient(base_url=url, headers={"authorization": f"Bearer {token}"}, timeout=45, transport=transport)

    async def run(self, code: str) -> dict:
        r = await self.http.post("/run", json={"code": code})
        if r.status_code == 422:
            return {"error": "Mã phải dài từ 1 đến 8000 ký tự và không được chỉ chứa khoảng trắng."}
        r.raise_for_status()
        return r.json()

    async def probe(self) -> dict:
        r = await self.http.get("/probe")
        r.raise_for_status()
        return r.json()


class Research:
    """Client A2A tối giản: một SendMessage chờ tới khi tác vụ kết thúc."""

    def __init__(self, url: str, token: str, transport=None):
        self.http = httpx.AsyncClient(base_url=url, headers={"authorization": f"Bearer {token}", "a2a-version": "1.0"}, timeout=75, transport=transport, event_hooks=HOOKS)

    async def ask(self, question: str) -> dict:
        r = await self.http.post("/", json={"jsonrpc": "2.0", "id": uuid.uuid4().hex, "method": "SendMessage", "params": {
            "message": {"messageId": uuid.uuid4().hex, "role": "ROLE_USER", "parts": [{"text": question}]}}})
        r.raise_for_status()
        body = r.json()
        if "error" in body:
            return {"error": f"research-agent báo lỗi: {body['error'].get('message', '')[:200]}"}
        task = body["result"]["task"]
        if task["status"]["state"] != "TASK_STATE_COMPLETED":
            parts = task["status"].get("message", {}).get("parts", [])
            return {"error": parts[0].get("text", "") if parts else f"tác vụ kết thúc ở trạng thái {task['status']['state']}"}
        out = {a["name"]: a["parts"][0] for a in task["artifacts"]}
        return {"answer": out["answer"]["text"], "doc_ids": out["sources"]["data"]["doc_ids"]}
