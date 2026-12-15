"""Bộ công cụ cho một request: tên ngắn, gắn JWT của người đang hỏi, công cụ bị cấm thay bằng bản từ chối."""
import json
import logging
import re
from dataclasses import dataclass
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from prometheus_client import Counter

from day28.auth import Claims
from day28.roles import ROLES, TOOL_ROLES, can

from .hitl import NAME as WRITE_TOOL
from .hitl import approval_tool

log = logging.getLogger("agent_api")
DENIED = Counter("day28_agent_tool_denied_total", "Lời gọi công cụ bị từ chối theo vai trò", ["tool", "role"])
for _tool in TOOL_ROLES:
    for _role in ROLES[:3]:
        if not can(_tool, _role):
            DENIED.labels(_tool, _role)

TAG = "noi_dung_khong_tin_cay"
# Mọi nơi có văn bản do người khác viết: tài liệu, tên khách trong CRM, lý do trong ERP.
UNTRUSTED = {"search_documents", "get_document", "ask_research_agent", "read_crm", "read_erp"}


@dataclass(frozen=True)
class Backends:
    gateway: Any
    sandbox: Any
    research: Any


def untrusted(text: str) -> str:
    body = re.sub(rf"</?\s*{TAG}[^>]*>?", "[thẻ bị bỏ]", text, flags=re.IGNORECASE)
    return f"<{TAG}>\n{body}\n</{TAG}>"


def _guarded(name: str, work):
    """Lỗi hạ tầng trả về thành câu để mô hình báo thật cho người dùng, không làm hỏng cả lượt."""
    async def run(**args) -> str:
        try:
            text = await work(args)
        except Exception as e:  # noqa: BLE001
            log.exception("công cụ %s lỗi", name)
            return f"LỖI: công cụ {name} đang gặp sự cố ({type(e).__name__}). Hãy báo đúng như vậy cho người dùng."
        return untrusted(text) if name in UNTRUSTED else text
    return run


def _denied(name: str, role: str):
    async def run(**_args) -> str:
        DENIED.labels(name, role).inc()
        return f"TỪ CHỐI: vai trò {role} không được dùng công cụ {name}. Hãy báo cho người dùng, không tìm cách khác để lấy dữ liệu này."
    return run


LOCAL = {
    "run_python": ("""Chạy một đoạn Python 3 trong sandbox cô lập và trả stdout, stderr, exit_code, runtime.

Dùng cho mọi phép tính nhiều bước, đếm, thống kê; phải print() kết quả. Chỉ có thư viện chuẩn, không có mạng, không ghi được đĩa ngoài /tmp, tối đa 10 giây.
Mã thất bại hoặc bị chặn mạng thì báo đúng như vậy, không bịa kết quả.""",
                   {"type": "object", "properties": {"code": {"type": "string", "description": "Mã Python, tối đa 8000 ký tự"}}, "required": ["code"]}),
    "ask_research_agent": ("""Giao câu hỏi về chính sách cho research-agent (một agent khác, qua giao thức A2A); nhận câu trả lời có trích mã tài liệu.

Dùng khi người dùng nhờ research agent, hoặc cần tổng hợp từ nhiều tài liệu. Chỉ để đọc, không tạo yêu cầu nào.
Quyền: analyst và admin.""",
                           {"type": "object", "properties": {"question": {"type": "string", "description": "Câu hỏi tiếng Việt đầy đủ ngữ cảnh"}}, "required": ["question"]}),
}


async def load_tools(claims: Claims, jwt: str, thread_key: str, b: Backends) -> list[BaseTool]:
    async def python(args):
        return json.dumps(await b.sandbox.run(args["code"]), ensure_ascii=False)

    async def research(args):
        return json.dumps(await b.research.ask(args["question"]), ensure_ascii=False)

    def through_gateway(name):
        async def work(args):
            return (await b.gateway.call(name, args, jwt))[0]
        return work

    specs = [(s.name, s.description, s.schema, through_gateway(s.name)) for s in await b.gateway.catalog(jwt)]
    specs += [(name, *LOCAL[name], work) for name, work in (("run_python", python), ("ask_research_agent", research))]
    tools: list[BaseTool] = []
    for name, description, schema, work in specs:
        if name == WRITE_TOOL and can(name, claims.role):
            run = _guarded(name, work)
            tools.append(approval_tool(lambda args, run=run: run(**args), thread_key))
            continue
        run = _guarded(name, work) if can(name, claims.role) else _denied(name, claims.role)
        tools.append(StructuredTool(name=name, description=description, args_schema=schema, coroutine=run))
    return tools
