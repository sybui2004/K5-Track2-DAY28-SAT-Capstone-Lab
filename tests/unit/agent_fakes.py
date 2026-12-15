"""Mô hình giả chạy theo kịch bản và các backend giả cho test agent."""
import json
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from agent_api.gateway import ToolSpec


class ScriptedModel(BaseChatModel):
    """Mỗi lần được gọi trả phần tử kế tiếp: AIMessage, chuỗi, hoặc Exception để ném."""
    script: list[Any] = []
    offered: list[list[str]] = []
    prompts: list[Any] = []

    @property
    def _llm_type(self):
        return "scripted"

    def bind_tools(self, tools, **kw):
        self.offered.append(sorted(t.name for t in tools))
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        self.prompts.append(messages)
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return ChatResult(generations=[ChatGeneration(message=step if isinstance(step, AIMessage) else AIMessage(step))])


def model(*script):
    return ScriptedModel(script=list(script), offered=[], prompts=[])


_n = 0


def use(*calls):
    """AIMessage gọi công cụ: use(("read_crm", {...}), ...)."""
    global _n
    out = []
    for name, args in calls:
        _n += 1
        out.append({"name": name, "args": args, "id": f"call-{_n}", "type": "tool_call"})
    return AIMessage("", tool_calls=out)


def credit(account="C-1001", amount=300_000_000, reason="mở rộng kinh doanh"):
    return ("create_credit_request", {"account_id": account, "requested_vnd": amount, "reason": reason})


class FakeGateway:
    """Thay LiteLLM /mcp. Ghi lại mọi lời gọi cùng JWT đã dùng."""
    NAMES = ["describe_dataset", "read_crm", "read_erp", "query_gold", "get_lineage", "search_documents", "get_document", "create_credit_request"]

    def __init__(self, documents=None):
        self.calls, self.rows, self.documents = [], {}, documents or []

    async def catalog(self, jwt):
        return [ToolSpec(n, f"mô tả {n}", {"type": "object", "properties": {"account_id": {"type": "string"}, "query": {"type": "string"}}}) for n in self.NAMES]

    async def call(self, name, args, jwt):
        self.calls.append((name, args, jwt))
        if name == "create_credit_request":
            key = args["idempotency_key"]
            created = key not in self.rows
            self.rows.setdefault(key, {"request_id": f"R-{len(self.rows) + 1}", **args})
            return json.dumps({"request_id": self.rows[key]["request_id"], "created": created, "idempotent_replay": not created}), False
        if name in ("search_documents", "get_document"):
            return json.dumps({"documents": self.documents}, ensure_ascii=False), False
        return json.dumps({"ok": name}), False


class FakeSandbox:
    async def run(self, code):
        return {"exit_code": 0, "stdout": "4950\n", "runtime": "runc"}

    async def probe(self):
        return {"kernel": "6.1", "runtime": "runc"}


class FakeResearch:
    async def ask(self, question):
        return {"answer": "Trần sme là 400 triệu [DOC-CREDIT-02]", "doc_ids": ["DOC-CREDIT-02"]}
