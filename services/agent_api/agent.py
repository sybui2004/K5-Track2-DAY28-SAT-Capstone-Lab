"""Dựng agent cho một request: công cụ theo vai trò, lọc công cụ ghi theo ý định người dùng, nhớ bằng checkpointer."""
from langchain.agents import create_agent
from langchain.agents.middleware import ModelRequest, wrap_model_call, wrap_tool_call
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import BaseTool

from day28.auth import Claims
from day28.roles import can

from .hitl import NAME as WRITE
from .hitl import accounts_in, current_turn, names_amount, user_text
from .prompt import system_prompt
from .tools import Backends, load_tools


def visible_tools(tools: list[BaseTool], messages, role: str) -> list[BaseTool]:
    """Công cụ ghi chỉ hiện ra khi chính người dùng đã nêu mã khách và số tiền.

    Tài liệu độc không kích hoạt được thao tác ghi, vì mô hình còn không thấy công cụ. Với vai trò không có quyền
    thì chỉ cần mã khách: gọi vào cũng chỉ nhận câu từ chối, và lần từ chối đó được ghi nhận.
    """
    text = user_text(messages)
    ready = bool(accounts_in(text)) and (names_amount(text) or not can(WRITE, role))
    return [t for t in tools if t.name != WRITE or ready]


MAX_SAME_CALL = 2


@wrap_tool_call
async def stop_repeats(request, handler):
    """Mô hình đôi khi lặp y nguyên một lời gọi hỏng cho tới khi hết số bước. Lần thứ ba trở đi thì trả lời thay."""
    call = request.tool_call
    turn = current_turn(request.state["messages"])
    same = sum(c["name"] == call["name"] and c["args"] == call["args"] and c["id"] != call["id"]
               for m in turn if isinstance(m, AIMessage) for c in m.tool_calls)
    if same >= MAX_SAME_CALL:
        return ToolMessage(f"ĐỪNG GỌI LẠI: {call['name']} đã chạy {same} lần với đúng các tham số này và kết quả không đổi. "
                           "Hãy đổi tham số, hoặc trả lời bằng dữ liệu đã có và nói rõ phần còn thiếu.", tool_call_id=call["id"], name=call["name"])
    return await handler(request)


async def build(claims: Claims, jwt: str, thread_key: str, checkpointer, model, backends: Backends):
    tools = await load_tools(claims, jwt, thread_key, backends)

    @wrap_model_call
    async def offer_tools(request: ModelRequest, handler):
        return await handler(request.override(tools=visible_tools(tools, request.state["messages"], claims.role)))

    return create_agent(model, tools, system_prompt=system_prompt(claims.role), middleware=[offer_tools, stop_repeats], checkpointer=checkpointer)
