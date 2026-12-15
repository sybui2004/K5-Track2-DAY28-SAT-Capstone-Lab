"""Route vận hành và xác thực bearer tĩnh giữa các service."""
import hmac

from fastapi import FastAPI, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from .auth import AuthError, bearer


def add_ops_routes(app: FastAPI) -> None:
    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/metrics", include_in_schema=False)
    def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def token_matches(header: str | None, expected: str) -> bool:
    try:
        return bool(expected) and hmac.compare_digest(bearer(header).encode(), expected.encode())
    except AuthError:
        return False


def require_bearer(expected: str):
    """Dependency FastAPI: so token tĩnh trong thời gian hằng."""

    def check(request: Request) -> None:
        if not token_matches(request.headers.get("authorization"), expected):
            raise HTTPException(401, "thiếu hoặc sai token")

    return check
