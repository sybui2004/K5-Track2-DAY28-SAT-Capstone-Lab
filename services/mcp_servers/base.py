"""Khung chung của ba MCP server: kiểm JWT ngay tại server, /health, /metrics, đếm lời gọi."""
import logging
import os
import re

import anyio
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from starlette.responses import JSONResponse, Response

from day28.auth import AuthError, Claims, Forbidden, bearer, verify
from day28.roles import can

log = logging.getLogger("mcp")
CALLS = Counter("day28_mcp_tool_calls_total", "Lời gọi công cụ MCP", ["tool", "outcome"])
DENIED = Counter("day28_mcp_tool_denied_total", "Lời gọi bị MCP server từ chối theo vai trò", ["tool", "role"])


class BadArgument(ValueError):
    """Tham số sai; thông điệp trả nguyên văn cho mô hình."""


class ToolFailure(Exception):
    """Lỗi nghiệp vụ có thể nói thẳng với người gọi."""


def account(value: str | None) -> str | None:
    """Chuẩn hóa mã khách: ' c-1001 ' -> 'C-1001'."""
    if value is None or not value.strip():
        return None
    value = value.strip().upper()
    if not re.fullmatch(r"C-\d{1,12}", value):
        raise BadArgument("account_id phải có dạng C-<số>, ví dụ C-1001")
    return value


def clamp(limit: int, top: int) -> int:
    if limit < 1:
        raise BadArgument("limit phải lớn hơn 0")
    return min(limit, top)


def new_server(name: str, instructions: str) -> FastMCP:
    hosts = [name, "localhost", "127.0.0.1"]
    server = FastMCP(name, instructions=instructions, host="0.0.0.0", port=8000, stateless_http=True, json_response=True,
                     transport_security=TransportSecuritySettings(
                         enable_dns_rebinding_protection=True, allowed_hosts=[f"{h}:*" for h in hosts] + hosts))

    @server.custom_route("/health", ["GET"])
    async def health(_request):
        return JSONResponse({"status": "ok"})

    @server.custom_route("/metrics", ["GET"])
    async def metrics(_request):
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return server


async def call(ctx: Context, secret: str, tool: str, work):
    """Kiểm quyền từ header của chính request MCP (không nhận token qua tham số), rồi chạy `work(claims)`."""
    role = "?"
    try:
        claims: Claims = verify(bearer(ctx.request_context.request.headers.get("authorization")), secret)
        role = claims.role
        if not can(tool, role):
            raise Forbidden(f"vai trò {role} không được dùng công cụ {tool}")
        result = await anyio.to_thread.run_sync(work, claims)
    except (AuthError, Forbidden) as e:
        CALLS.labels(tool, "denied").inc()
        DENIED.labels(tool, role).inc()
        raise ToolError(f"TỪ CHỐI: {e}") from e
    except BadArgument as e:
        CALLS.labels(tool, "invalid").inc()
        raise ToolError(f"THAM SỐ KHÔNG HỢP LỆ: {e}") from e
    except ToolFailure as e:
        CALLS.labels(tool, "error").inc()
        raise ToolError(f"LỖI: {e}") from e
    except Exception as e:
        CALLS.labels(tool, "error").inc()
        log.exception("công cụ %s lỗi", tool)
        raise ToolError(f"LỖI: công cụ {tool} đang gặp sự cố ({type(e).__name__})") from e
    CALLS.labels(tool, "ok").inc()
    return result


def http_app(server: FastMCP, secret: str):
    """ASGI app: mọi request /mcp phải có JWT hợp lệ, kể cả tools/list."""
    inner = server.streamable_http_app()

    async def app(scope, receive, send):
        if scope["type"] == "http" and scope["path"].rstrip("/") == "/mcp":
            header = dict(scope["headers"]).get(b"authorization", b"").decode("latin-1")
            try:
                verify(bearer(header), secret)
            except (AuthError, Forbidden) as e:
                await JSONResponse({"error": str(e)}, 401)(scope, receive, send)
                return
        await inner(scope, receive, send)

    return app


def serve(server: FastMCP) -> None:
    import uvicorn
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel("WARNING")
    uvicorn.run(http_app(server, os.environ["JWT_SECRET"]), host="0.0.0.0", port=8000, access_log=False)
