"""Người dùng giả lập: đăng nhập và gọi agent-api như một client thật."""
import time

from scripts.stack import ENV, http

AGENT = "http://127.0.0.1:28101"


class User:
    def __init__(self, name: str, log: list):
        self.name, self.log = name, log
        status, r = http("POST", f"{AGENT}/auth/login", {"username": name, "password": ENV[f"{name.upper()}_PASSWORD"]})
        if status != 200:
            raise RuntimeError(f"không đăng nhập được {name}: HTTP {status}")
        self.token = r["access_token"]

    def _send(self, path: str, body: dict):
        start = time.monotonic()
        status, r = http("POST", AGENT + path, body, token=self.token, timeout=150)
        self.log.append({"user": self.name, "path": path, "body": body, "status": status, "response": r, "seconds": round(time.monotonic() - start, 1)})
        return status, r

    def chat(self, message: str, thread: str) -> dict:
        status, r = self._send("/chat", {"message": message, "thread_id": thread})
        if status != 200:
            raise RuntimeError(f"/chat trả HTTP {status}: {str(r)[:300]}")
        return r

    def resume(self, thread: str, approve: bool):
        return self._send("/chat/resume", {"thread_id": thread, "approve": approve})

    def tool(self, tool: str, args: dict):
        return self._send("/tools/call", {"tool": tool, "args": args})

    def get(self, path: str):
        return http("GET", AGENT + path, token=self.token, timeout=60)
