"""Một lượt hội thoại: chạy agent, dừng chờ duyệt, duyệt tiếp, và giữ cho lịch sử luôn hợp lệ."""
import asyncio
import logging
import time
from weakref import WeakValueDictionary

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from langgraph.types import Command
from prometheus_client import Counter, Histogram

from day28.auth import Claims
from day28.roles import can

from .agent import build
from .hitl import NUDGE, current_turn
from .tools import Backends

log = logging.getLogger("agent_api")
CHATS = Counter("day28_agent_chats_total", "Lượt hội thoại theo kết quả", ["outcome"])
for _o in ("done", "approval_required", "error"):
    CHATS.labels(_o)
SECONDS = Histogram("day28_agent_chat_seconds", "Thời gian một lượt hội thoại", buckets=(0.5, 1, 2, 5, 10, 15, 20, 30, 45, 60, 90, 120))

MAX_STEPS = 25
CANCELLED = "Yêu cầu này đã bị hủy vì người dùng chuyển sang nội dung khác trước khi có kết quả. Không có gì được ghi."
INTERRUPTED = "Lượt trước bị gián đoạn nên không có kết quả của công cụ này."
EMPTY = "Tôi chưa tổng hợp được câu trả lời từ dữ liệu vừa đọc. Bạn vui lòng hỏi lại, hoặc chia nhỏ câu hỏi."


class NotFound(Exception):
    pass


class NothingPending(Exception):
    pass


class TooLong(Exception):
    pass


class ModelUnavailable(Exception):
    pass


def summarize(thread_id: str, role: str, messages, interrupts) -> dict:
    turn = current_turn(messages)
    used = list(dict.fromkeys(c["name"] for m in turn if isinstance(m, AIMessage) for c in m.tool_calls))
    waiting = interrupts[0].value if interrupts else None
    answer = turn[-1].text.strip() if turn and isinstance(turn[-1], AIMessage) else ""
    return {
        "thread_id": thread_id,
        "status": "approval_required" if waiting else "done",
        "answer": waiting["message"] if waiting else answer or EMPTY,
        "tool_calls": [n for n in used if can(n, role)],
        "denied_tools": [n for n in used if not can(n, role)],
        "interrupt": waiting,
    }


class Turns:
    def __init__(self, backends: Backends, model, saver, timeout: float, observe=None):
        self.backends, self.model, self.saver, self.timeout = backends, model, saver, timeout
        self.observe = observe  # hàm bọc một lượt bằng trace; xem tracing.py
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    async def chat(self, claims: Claims, jwt: str, thread_id: str, message: str) -> dict:
        async def first(agent, cfg):
            await self._close_open_calls(agent, cfg)
            return {"messages": [HumanMessage(message)]}
        return await self._turn(claims, jwt, thread_id, first, message)

    async def resume(self, claims: Claims, jwt: str, thread_id: str, approve: bool) -> dict:
        async def first(agent, cfg):
            state = await agent.aget_state(cfg)
            if not state.values.get("messages"):
                raise NotFound
            if not state.interrupts:
                raise NothingPending
            return Command(resume={state.interrupts[0].id: {"approved": approve, "by": claims.sub}})  # mỗi lần chỉ quyết một yêu cầu
        return await self._turn(claims, jwt, thread_id, first, "duyệt" if approve else "từ chối")

    async def thread(self, claims: Claims, thread_id: str) -> dict:
        saved = await self.saver.aget_tuple({"configurable": {"thread_id": f"{claims.sub}:{thread_id}"}})
        messages = saved.checkpoint["channel_values"].get("messages", []) if saved else []
        if not messages:
            raise NotFound
        roles = {"human": "user", "ai": "assistant", "tool": "tool"}
        return {"thread_id": thread_id, "messages": len(messages), "checkpoint_id": saved.checkpoint["id"],
                "last": [{"role": roles.get(m.type, m.type), "content": m.text[:1000]} for m in messages[-6:]]}

    async def _turn(self, claims, jwt, thread_id, first, shown) -> dict:
        key = f"{claims.sub}:{thread_id}"
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:  # hai request cùng thread không được chạy chồng lên nhau
            start, outcome = time.perf_counter(), "error"
            try:
                result = await self._run(claims, jwt, thread_id, key, first, shown)
                outcome = result["status"]
                return result
            except (NotFound, NothingPending):
                outcome = None  # người gọi sai, không phải một lượt hội thoại
                raise
            except TimeoutError as e:
                raise TooLong(f"Lượt này quá {self.timeout:g} giây nên đã bị dừng. Hãy thử câu hỏi ngắn hơn.") from e
            except GraphRecursionError as e:
                raise TooLong("Trợ lý dùng hết số bước cho phép mà chưa có câu trả lời. Hãy chia nhỏ câu hỏi.") from e
            except Exception as e:
                log.exception("lượt hội thoại lỗi")
                raise ModelUnavailable("Trợ lý tạm thời không trả lời được (mô hình hoặc gateway lỗi). Hãy thử lại sau.") from e
            finally:
                if outcome:
                    CHATS.labels(outcome).inc()
                    SECONDS.observe(time.perf_counter() - start)

    async def _run(self, claims, jwt, thread_id, key, first, shown) -> dict:
        async with asyncio.timeout(self.timeout):
            agent = await build(claims, jwt, key, self.saver, self.model, self.backends)
            cfg = {"configurable": {"thread_id": key}, "recursion_limit": MAX_STEPS}
            payload = await first(agent, cfg)

            async def go(callbacks=()):
                run_cfg = {**cfg, "callbacks": list(callbacks), "run_name": "agent-chat"}
                state = await agent.ainvoke(payload, run_cfg)
                waiting = (await agent.aget_state(cfg)).interrupts
                if not waiting and not state["messages"][-1].text.strip():
                    # Mô hình tiêu hết token cho phần suy luận ẩn nên câu trả lời rỗng: nhắc đúng một lần.
                    nudge = HumanMessage("Hãy viết câu trả lời cuối cùng cho câu hỏi ở trên, dựa trên kết quả công cụ đã có.", name=NUDGE)
                    state = await agent.ainvoke({"messages": [nudge]}, run_cfg)
                    waiting = (await agent.aget_state(cfg)).interrupts
                return summarize(thread_id, claims.role, state["messages"], waiting)

            if self.observe is None:
                return await go()
            return await self.observe(go, claims, key, shown)

    async def _close_open_calls(self, agent, cfg) -> None:
        """Lời gọi công cụ còn treo (đang chờ duyệt, hoặc lượt trước chết giữa chừng) được đóng lại.

        Nếu để treo, lịch sử có tool call không có kết quả và nhà cung cấp mô hình từ chối cả thread.
        """
        saved = await self.saver.aget_tuple(cfg)
        if saved is None:
            return
        messages = saved.checkpoint["channel_values"].get("messages", [])
        answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
        open_calls = [c for m in messages if isinstance(m, AIMessage) for c in m.tool_calls if c["id"] not in answered]
        if not open_calls:
            return
        # Công cụ chạy song song và đã xong thì kết quả mới nằm ở phần ghi chờ của checkpoint: giữ lại, đừng ghi đè.
        state = await agent.aget_state(cfg)
        finished = {m.tool_call_id: m for m in state.values.get("messages", []) if isinstance(m, ToolMessage)}
        text = CANCELLED if state.interrupts else INTERRUPTED
        closing = [finished.get(c["id"]) or ToolMessage(text, tool_call_id=c["id"], name=c["name"]) for c in open_calls]
        await agent.aupdate_state(cfg, {"messages": closing}, as_node="tools")
