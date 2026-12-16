"""research-agent: agent card công khai, mọi POST cần A2A_TOKEN."""
import logging
import os

from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill, HTTPAuthSecurityScheme, SecurityRequirement, SecurityScheme, StringList
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from day28.http import add_ops_routes, token_matches
from day28.trace import use_traceparent

from .clients import Knowledge, Llm
from .executor import PolicyResearch

PUBLIC = {"/health", "/metrics", "/.well-known/agent-card.json"}


def agent_card(url: str) -> AgentCard:
    return AgentCard(
        name="research-agent",
        description="Tra cứu chính sách và quy trình nội bộ, trả lời tiếng Việt có trích mã tài liệu.",
        version="1.0.0",
        supported_interfaces=[AgentInterface(url=url, protocol_binding="JSONRPC", protocol_version=v) for v in ("1.0", "0.3")],
        capabilities=AgentCapabilities(streaming=False, push_notifications=False),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain", "application/json"],
        security_schemes={"bearer": SecurityScheme(http_auth_security_scheme=HTTPAuthSecurityScheme(scheme="bearer"))},
        security_requirements=[SecurityRequirement(schemes={"bearer": StringList()})],
        skills=[AgentSkill(
            id="policy-research", name="Tra cứu chính sách",
            description="Tìm trong tài liệu nội bộ, tổng hợp tối đa 5 câu kèm mã [DOC-...].",
            tags=["policy", "research"], examples=["Điều kiện để nâng hạn mức tín dụng là gì?"])],
    )


def create_app(knowledge, llm, token: str, url: str) -> FastAPI:
    app = FastAPI(title="research-agent", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def require_token(request: Request, call_next):
        is_public = request.method == "GET" and request.url.path in PUBLIC
        if not is_public and not token_matches(request.headers.get("authorization"), token):
            return JSONResponse({"detail": "thiếu hoặc sai token"}, 401, {"www-authenticate": "Bearer"})
        with use_traceparent(request.headers.get("traceparent")):
            return await call_next(request)

    add_ops_routes(app)
    card = agent_card(url)
    handler = DefaultRequestHandler(PolicyResearch(knowledge, llm), InMemoryTaskStore(), card)
    app.router.routes += create_agent_card_routes(card) + create_jsonrpc_routes(handler, "/", enable_v0_3_compat=True)
    return app


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    e = os.environ
    uvicorn.run(create_app(Knowledge(e["LITELLM_URL"], e["LITELLM_KEY"], e["JWT_SECRET"]), Llm(e["LITELLM_URL"], e["LITELLM_KEY"]),
                           token=e["A2A_TOKEN"], url=e["A2A_URL"]), host="0.0.0.0", port=8000, access_log=False)
