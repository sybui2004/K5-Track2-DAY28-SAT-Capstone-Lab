"""Một lượt hội thoại = một trace "agent-chat" trong Langfuse, có span cho mô hình và từng công cụ."""
import logging
import re

from langfuse import Langfuse
from langfuse.langchain import CallbackHandler
from opentelemetry.sdk.trace import TracerProvider

from day28.trace import use_traceparent

log = logging.getLogger("agent_api")
_PATTERNS = re.compile(r"(sk-|pk-)[A-Za-z0-9_-]{12,}|eyJ[\w-]+\.[\w-]+\.[\w-]+")


def masker(secrets: list[str]):
    """Che các bí mật đã biết và mọi chuỗi trông như khóa hoặc JWT trước khi dữ liệu rời khỏi tiến trình."""
    known = [s for s in secrets if len(s) >= 8]

    def mask(data=None, **_):
        if isinstance(data, str):
            for s in known:
                data = data.replace(s, "[đã che]")
            return _PATTERNS.sub("[đã che]", data)
        if isinstance(data, dict):
            return {k: mask(v) for k, v in data.items()}
        if isinstance(data, (list, tuple)):
            return [mask(v) for v in data]
        if data is None or isinstance(data, (int, float, bool)):
            return data
        return mask(data.model_dump() if hasattr(data, "model_dump") else str(data))
    return mask


def observer(public_key: str, secret_key: str, base_url: str, hide: list[str]):
    """Trả hàm bọc một lượt. Gửi trace chạy nền, nên Langfuse chết cũng không làm hỏng hay chậm câu trả lời."""
    # Provider riêng: nếu dùng provider toàn cục, span HTTP của FastAPI (/health, /auth/login) cũng bị gửi lên Langfuse.
    client = Langfuse(public_key=public_key, secret_key=secret_key, base_url=base_url, timeout=5,
                      mask=masker([secret_key, *hide]), tracer_provider=TracerProvider())

    async def observe(go, claims, session_id: str, shown: str) -> dict:
        with client.start_as_current_span(name="agent-chat", input=shown) as span:
            span.update_trace(name="agent-chat", session_id=session_id, user_id=claims.sub, tags=[claims.role], input=shown)
            # LiteLLM đọc traceparent nên phần nó gửi lên Langfuse nằm cùng trace với lượt này.
            with use_traceparent(f"00-{span.trace_id}-{span.id}-01"):
                result = await go([CallbackHandler(public_key=public_key)])
            span.update(output=result)
            span.update_trace(output=result["answer"], metadata={"status": result["status"], "denied_tools": result["denied_tools"]})
            return result
    return observe
