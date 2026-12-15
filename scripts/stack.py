"""Tiện ích nói chuyện với hệ đang chạy: compose, SQL, HTTP, MCP. Chỉ dùng thư viện chuẩn."""
import base64
import hashlib
import hmac
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from scripts.init_env import ROOT, parse

ENV = parse(ROOT / ".env")
PROFILES = ["core", "data", "agents", "observability", "local-llm"]
LOCAL = os.environ.get("LOCAL_LLM") == "1"  # mô hình chat Qwen trên máy thay cho nhà cung cấp

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)


def compose(*args: str, check: bool = True, stdin: str | None = None, quiet: bool = True) -> str:
    cmd = ["docker", "compose", "-f", "compose.yaml", *(["-f", "compose.local-llm.yaml"] if LOCAL else [])]
    for p in PROFILES:
        cmd += ["--profile", p]
    # Attestation của BuildKit chứa thời điểm build, làm image đổi ID dù mã không đổi và `make up` tạo lại container vô ích.
    env = {**os.environ, "MSYS_NO_PATHCONV": "1", "BUILDX_NO_DEFAULT_ATTESTATIONS": "1"}
    r = subprocess.run(cmd + list(args), cwd=ROOT, env=env, input=stdin, text=True, encoding="utf-8", capture_output=quiet)
    if check and r.returncode:
        raise RuntimeError(f"docker compose {' '.join(args[:4])} lỗi: {(r.stderr or r.stdout or '').strip()[-800:]}")
    return (r.stdout or "").strip() if quiet else ""


def sql(query: str, db: str = "capstone", user: str = "postgres") -> list[list[str]]:
    """Chạy SQL bằng psql trong container. Trả các dòng, mỗi dòng là danh sách chuỗi."""
    out = compose("exec", "-T", "postgres", "psql", "-v", "ON_ERROR_STOP=1", "-X", "-q", "-At", "-F", "\x1f",
                  "-U", user, "-d", db, stdin=query)
    return [line.split("\x1f") for line in out.splitlines() if line]


def scalar(query: str, **kw) -> str:
    return sql(query, **kw)[0][0]


def http(method: str, url: str, body=None, token: str | None = None, headers: dict | None = None, timeout: float = 30):
    """Trả (mã trạng thái, JSON hoặc văn bản). Không ném lỗi với mã 4xx/5xx."""
    h = {"content-type": "application/json", **(headers or {})}
    if token:
        h["authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, h, method=method), timeout=timeout) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        return 0, str(e)
    text = raw.decode("utf-8", "replace")
    try:
        return status, json.loads(text)
    except ValueError:
        return status, text


def mint_jwt(role: str, sub: str = "verify", ttl: int = 300, secret: str | None = None) -> str:
    """JWT HS256 cho script kiểm thử (tương đương day28.auth.issue, nhưng không cần cài gói)."""
    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    now = int(time.time())
    head = b64(b'{"alg":"HS256","typ":"JWT"}')
    body = b64(json.dumps({"iss": "vin-day28", "sub": sub, "role": role, "iat": now, "exp": now + ttl}).encode())
    return f"{head}.{body}." + b64(hmac.new((secret or ENV["JWT_SECRET"]).encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())


def mcp(url: str, method: str, params: dict | None = None, headers: dict | None = None):
    """Một lời gọi JSON-RPC tới MCP server. Trả (mã HTTP, result hoặc lỗi)."""
    status, body = http("POST", url, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                        headers={"accept": "application/json, text/event-stream", **(headers or {})}, timeout=60)
    if isinstance(body, str) and "data:" in body:  # server trả dạng SSE
        body = json.loads(next(l[5:] for l in body.splitlines() if l.startswith("data:")))
    return status, (body.get("result") or body.get("error")) if isinstance(body, dict) and status == 200 else body
