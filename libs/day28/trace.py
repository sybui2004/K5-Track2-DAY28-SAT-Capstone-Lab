"""Chuyển `traceparent` (W3C) qua các service để Langfuse gom cả lượt vào một trace. Không cần thư viện OpenTelemetry."""
import re
from contextlib import contextmanager
from contextvars import ContextVar

_VALID = re.compile(r"00-(?!0{32})[0-9a-f]{32}-(?!0{16})[0-9a-f]{16}-[0-9a-f]{2}")
_current: ContextVar[str | None] = ContextVar("traceparent", default=None)


def current_traceparent() -> str | None:
    return _current.get()


@contextmanager
def use_traceparent(value: str | None):
    """Mọi request httpx gửi trong khối này mang cùng trace. Giá trị sai định dạng thì coi như không có."""
    token = _current.set(value if value and _VALID.fullmatch(value) else None)
    try:
        yield
    finally:
        _current.reset(token)


async def add_traceparent(request) -> None:
    """Event hook cho httpx.AsyncClient."""
    if value := _current.get():
        request.headers["traceparent"] = value


HOOKS = {"request": [add_traceparent]}
