"""agent-api: cổng vào duy nhất của người dùng. Mọi đường dẫn theo docs/API-SPEC.md."""
import hmac
import json
import logging
import os
import uuid
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from day28.auth import AuthError, Claims, Forbidden, bearer, issue, verify
from day28.http import add_ops_routes
from day28.roles import APPROVER_ROLES, TOOL_ROLES, can

from .tools import DENIED, LOCAL, Backends
from .turns import ModelUnavailable, NothingPending, NotFound, TooLong, Turns

log = logging.getLogger("agent_api")
TOKEN_TTL = 8 * 3600
ThreadId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


class Login(BaseModel):
    username: str
    password: str


class Chat(BaseModel):
    message: str = Field(min_length=1, max_length=8000, pattern=r"\S")
    thread_id: ThreadId | None = None


class Resume(BaseModel):
    thread_id: ThreadId
    approve: bool = Field(strict=True)


class ToolCall(BaseModel):
    tool: str
    args: dict[str, Any] = {}


def create_app(*, secret: str, users: dict[str, tuple[str, str]], backends: Backends, model, open_saver, timeout: float = 120, observe=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with open_saver() as saver:
            app.state.turns = Turns(backends, model, saver, timeout, observe)
            yield

    app = FastAPI(title="agent-api", lifespan=lifespan)
    add_ops_routes(app)

    def caller(request: Request) -> tuple[Claims, str]:
        try:
            token = bearer(request.headers.get("authorization"))
            return verify(token, secret), token
        except AuthError as e:
            raise HTTPException(401, str(e), {"www-authenticate": "Bearer"}) from None
        except Forbidden as e:
            raise HTTPException(403, str(e)) from None

    Caller = Annotated[tuple[Claims, str], Depends(caller)]

    async def answer(work):
        try:
            return await work
        except NotFound:
            raise HTTPException(404, "không tìm thấy hội thoại này") from None
        except NothingPending:
            raise HTTPException(409, "hội thoại này không có yêu cầu nào đang chờ duyệt") from None
        except TooLong as e:
            raise HTTPException(504, str(e)) from None
        except ModelUnavailable as e:
            raise HTTPException(503, str(e)) from None

    @app.post("/auth/login")
    def login(body: Login):
        password, role = users.get(body.username, ("", ""))
        # So sánh cả khi không có người dùng này, để thời gian trả lời không lộ tên tài khoản.
        ok = hmac.compare_digest(body.password.encode(), password.encode())
        if not ok or not password:
            raise HTTPException(401, "sai tên đăng nhập hoặc mật khẩu")
        return {"access_token": issue(body.username, role, TOKEN_TTL, secret), "token_type": "bearer", "role": role}

    @app.post("/chat")
    async def chat(body: Chat, who: Caller):
        return await answer(app.state.turns.chat(*who, body.thread_id or uuid.uuid4().hex, body.message))

    def approver(who: Caller):
        if who[0].role not in APPROVER_ROLES:  # chạy trước khi đọc body và thread
            raise HTTPException(403, "chỉ analyst hoặc admin được duyệt yêu cầu")
        return who

    @app.post("/chat/resume")
    async def resume(who: Annotated[tuple[Claims, str], Depends(approver)], body: Resume):
        return await answer(app.state.turns.resume(*who, body.thread_id, body.approve))

    @app.get("/threads/{thread_id}")
    async def thread(thread_id: str, who: Caller):
        return await answer(app.state.turns.thread(who[0], thread_id))

    @app.post("/tools/call")
    async def call_tool(body: ToolCall, who: Caller):
        claims, jwt = who
        if body.tool not in TOOL_ROLES:
            raise HTTPException(404, f"không có công cụ {body.tool}")
        if not can(body.tool, claims.role):
            DENIED.labels(body.tool, claims.role).inc()
            raise HTTPException(403, f"vai trò {claims.role} không được dùng công cụ {body.tool}")
        if body.tool in LOCAL:
            needed = LOCAL[body.tool][1]["required"][0]
            value = body.args.get(needed)
            if not isinstance(value, str) or not value.strip():
                raise HTTPException(422, f"thiếu tham số {needed}")
        try:
            if body.tool == "run_python":
                result = await backends.sandbox.run(value)
            elif body.tool == "ask_research_agent":
                result = await backends.research.ask(value)
            else:
                text, failed = await backends.gateway.call(body.tool, body.args, jwt)
                if failed:
                    raise HTTPException(403 if "TỪ CHỐI" in text else 400, text[:1000])
                result = json.loads(text)
        except HTTPException:
            raise
        except Exception:
            log.exception("công cụ %s lỗi", body.tool)
            raise HTTPException(502, f"công cụ {body.tool} đang gặp sự cố") from None
        return {"tool": body.tool, "result": result}

    @app.get("/sandbox/probe")
    async def probe(_who: Caller):
        try:
            return await backends.sandbox.probe()
        except Exception:
            log.exception("không probe được sandbox")
            raise HTTPException(502, "sandbox đang gặp sự cố") from None

    return app


def from_env():
    import httpx
    from langchain_openai import ChatOpenAI
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    from .gateway import McpGateway, Research, Sandbox
    from .tracing import observer
    from day28.trace import HOOKS

    e = os.environ

    @asynccontextmanager
    async def open_saver():
        async with AsyncConnectionPool(e["CHECKPOINT_DSN"], min_size=1, max_size=10, open=False, check=AsyncConnectionPool.check_connection,
                                       kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}) as pool:
            saver = AsyncPostgresSaver(pool)
            await saver.setup()
            yield saver

    # max_tokens lớn: mô hình suy luận tiêu token ẩn trước khi viết câu trả lời.
    model = ChatOpenAI(model="llm", base_url=f"{e['LITELLM_URL']}/v1", api_key=e["LITELLM_KEY"], temperature=0, max_tokens=8000, timeout=90, max_retries=1,
                       http_async_client=httpx.AsyncClient(timeout=90, event_hooks=HOOKS))
    backends = Backends(McpGateway(e["LITELLM_URL"], e["LITELLM_KEY"]), Sandbox(e["SANDBOX_URL"], e["SANDBOX_TOKEN"]), Research(e["RESEARCH_URL"], e["A2A_TOKEN"]))
    users = {name: (e[f"{name.upper()}_PASSWORD"], name) for name in ("analyst", "viewer")}
    observe = observer(e["LANGFUSE_PUBLIC_KEY"], e["LANGFUSE_SECRET_KEY"], e["LANGFUSE_URL"],
                       hide=[v for k, v in e.items() if k.endswith(("_PASSWORD", "_SECRET", "_TOKEN", "_KEY"))])
    return create_app(secret=e["JWT_SECRET"], users=users, backends=backends, model=model, open_saver=open_saver, observe=observe)


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for noisy in ("httpx", "httpx2", "mcp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    uvicorn.run(from_env(), host="0.0.0.0", port=8000, access_log=False)
