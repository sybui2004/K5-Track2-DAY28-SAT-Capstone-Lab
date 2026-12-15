import pytest
from contextlib import ExitStack, asynccontextmanager
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from agent_api.main import create_app
from agent_api.tools import Backends
from day28.auth import issue
from tests.unit.agent_fakes import FakeGateway, FakeResearch, FakeSandbox, credit, model, use

SECRET = "s" * 40
USERS = {"analyst": ("mk-a", "analyst"), "viewer": ("mk-v", "viewer")}
ASK = "Tạo yêu cầu nâng hạn mức 300 triệu cho C-1001, lý do mở rộng kinh doanh"


@pytest.fixture(autouse=True)
def close_test_clients(monkeypatch):
    with ExitStack() as stack:
        monkeypatch.setattr(App, "clients", stack)
        yield


class App:
    clients: ExitStack | None = None

    def __init__(self, *script, gateway=None, **kw):
        self.gw, self.llm, saver = gateway or FakeGateway(), model(*script), InMemorySaver()

        @asynccontextmanager
        async def open_saver():
            yield saver
        self.app = create_app(secret=SECRET, users=USERS, backends=Backends(self.gw, FakeSandbox(), FakeResearch()), model=self.llm, open_saver=open_saver, **kw)
        self.http = self.clients.enter_context(TestClient(self.app))

    def call(self, method, path, body=None, role="analyst", sub=None):
        headers = {"authorization": f"Bearer {issue(sub or role, role, 60, SECRET)}"} if role else {}
        return self.http.request(method, path, json=body, headers=headers)

    def chat(self, message, thread="t1", **kw):
        return self.call("POST", "/chat", {"message": message, "thread_id": thread}, **kw)

    def resume(self, approve, thread="t1", **kw):
        return self.call("POST", "/chat/resume", {"thread_id": thread, "approve": approve}, **kw)


def test_login_ok_and_wrong_password_401():
    a = App()
    r = a.http.post("/auth/login", json={"username": "analyst", "password": "mk-a"})
    assert r.status_code == 200 and r.json()["token_type"] == "bearer" and r.json()["role"] == "analyst"
    assert a.http.get("/threads/x", headers={"authorization": f"Bearer {r.json()['access_token']}"}).status_code == 404
    for user, password in (("analyst", "sai"), ("lạ", "mk-a"), ("viewer", "mk-a"), ("analyst", "")):
        assert a.http.post("/auth/login", json={"username": user, "password": password}).status_code == 401


def test_everything_else_needs_a_token():
    a = App()
    for method, path in (("POST", "/chat"), ("POST", "/chat/resume"), ("GET", "/threads/x"), ("POST", "/tools/call"), ("GET", "/sandbox/probe")):
        assert a.call(method, path, {}, role=None).status_code == 401, path
    assert a.http.get("/health").json() == {"status": "ok"}
    assert a.http.get("/metrics").status_code == 200


def test_chat_returns_short_tool_names_of_this_turn_only():
    a = App(use(("read_crm", {"account_id": "C-1001"}), ("query_gold", {})), "một", use(("read_crm", {})), use(("read_crm", {})), "hai")
    first = a.chat("Hạn mức C-1001?").json()
    assert first == {"thread_id": "t1", "status": "done", "answer": "một", "tool_calls": ["read_crm", "query_gold"], "denied_tools": [], "interrupt": None}
    assert a.chat("Khách đó ở vùng nào?").json()["tool_calls"] == ["read_crm"]


def test_new_thread_id_is_generated():
    a = App("chào")
    r = a.call("POST", "/chat", {"message": "chào"}).json()
    assert len(r["thread_id"]) >= 16


def test_denied_tools_not_in_tool_calls():
    a = App(use(("read_erp", {"account_id": "C-1001"}), ("read_crm", {})), "không có quyền")
    r = a.chat("Đơn hàng của C-1001?", role="viewer").json()
    assert r["tool_calls"] == ["read_crm"] and r["denied_tools"] == ["read_erp"]


def test_analyst_approves_own_request():
    a = App(use(credit()), "Đã tạo R-1")
    r = a.chat(ASK).json()
    assert r["status"] == "approval_required" and r["interrupt"]["account_id"] == "C-1001" and r["interrupt"]["requested_vnd"] == 300_000_000
    assert set(r["interrupt"]) == {"action", "account_id", "requested_vnd", "reason", "message"}
    assert r["tool_calls"] == ["create_credit_request"] and r["answer"]
    r = a.resume(True).json()
    assert r["status"] == "done" and r["answer"] == "Đã tạo R-1" and r["tool_calls"] == ["create_credit_request"]
    assert len(a.gw.rows) == 1


def test_viewer_resume_is_403_before_thread_lookup():
    assert App().resume(True, "khong-ton-tai", role="viewer").status_code == 403


def test_resume_without_pending_is_409_and_unknown_thread_404():
    a = App("chào")
    a.chat("chào")
    assert a.resume(True).status_code == 409
    assert a.resume(True, "t-la").status_code == 404


def test_approval_requires_a_json_boolean():
    a = App(use(credit()), "xong")
    a.chat(ASK)
    for value in ("yes", "false", 1, 0):
        assert a.resume(value).status_code == 422
    assert not a.gw.rows
    assert a.resume(True).status_code == 200
    assert len(a.gw.rows) == 1


def test_double_approve_writes_once():
    a = App(use(credit()), "xong")
    a.chat(ASK)
    assert a.resume(True).status_code == 200
    assert a.resume(True).status_code == 409
    assert len(a.gw.rows) == 1


def test_parallel_requests_need_one_decision_each():
    a = App(use(credit(), credit(amount=400_000_000)), "xong")
    a.chat(ASK + " và 400 triệu")
    second = a.resume(True).json()
    assert second["status"] == "approval_required" and second["interrupt"]["requested_vnd"] == 400_000_000
    assert a.resume(False).json()["status"] == "done"
    assert [r["requested_vnd"] for r in a.gw.rows.values()] == [300_000_000]


def test_new_message_cancels_pending_request():
    a = App(use(("read_crm", {}), credit()), "Vùng Nam")
    assert a.chat(ASK).json()["status"] == "approval_required"
    r = a.chat("Khách đó ở vùng nào?").json()
    assert r["status"] == "done" and r["answer"] == "Vùng Nam"
    assert a.gw.rows == {} and a.resume(True).status_code == 409
    # Lịch sử gửi cho mô hình: mỗi lời gọi công cụ có đúng một kết quả, nếu không nhà cung cấp sẽ báo lỗi.
    sent = a.llm.prompts[-1]
    ids = [c["id"] for m in sent for c in getattr(m, "tool_calls", [])]
    assert sorted(ids) == sorted(m.tool_call_id for m in sent if m.type == "tool")
    assert sent[-1].type == "human"


def test_thread_recovers_after_a_failed_turn():
    a = App(use(("read_crm", {})), RuntimeError("mất mạng"), "ổn")
    assert a.chat("Hạn mức C-1001?").status_code == 503
    assert a.chat("Thử lại").json()["answer"] == "ổn"


def test_other_user_cannot_read_or_resume_thread():
    a = App(use(credit()), "xong")
    a.chat(ASK)
    assert a.call("GET", "/threads/t1", sub="binh").status_code == 404
    assert a.resume(True, sub="binh").status_code == 404
    me = a.call("GET", "/threads/t1").json()
    assert me["thread_id"] == "t1" and me["messages"] == 2 and me["checkpoint_id"] and me["last"][0]["role"] == "user"


@pytest.mark.parametrize("bad", ["a:b", "", "x" * 65, "../x", "có dấu"])
def test_bad_thread_id_is_rejected(bad):
    assert App("x").chat("chào", bad).status_code == 422


def test_tools_call():
    a = App()
    assert a.call("POST", "/tools/call", {"tool": "read_crm", "args": {"account_id": "C-1"}}).json() == {"tool": "read_crm", "result": {"ok": "read_crm"}}
    assert a.call("POST", "/tools/call", {"tool": "read_erp", "args": {}}, role="viewer").status_code == 403
    assert a.call("POST", "/tools/call", {"tool": "create_credit_request", "args": {}}, role="viewer").status_code == 403
    assert a.call("POST", "/tools/call", {"tool": "xoa_het", "args": {}}).status_code == 404
    r = a.call("POST", "/tools/call", {"tool": "run_python", "args": {"code": "print(1)"}})
    assert r.json()["result"]["stdout"] == "4950\n"
    assert a.call("POST", "/tools/call", {"tool": "run_python", "args": {}}).status_code == 422
    r = a.call("POST", "/tools/call", {"tool": "create_credit_request", "args": {"account_id": "C-1", "requested_vnd": 5, "reason": "x", "idempotency_key": "k" * 8}})
    assert r.json()["result"]["created"] is True


def test_tools_call_error_from_server_is_400():
    class Bad(FakeGateway):
        async def call(self, name, args, jwt):
            return "Error executing tool read_crm: THAM SỐ KHÔNG HỢP LỆ: limit", True
    r = App(gateway=Bad()).call("POST", "/tools/call", {"tool": "read_crm", "args": {"limit": 0}})
    assert r.status_code == 400 and "THAM SỐ KHÔNG HỢP LỆ" in r.json()["detail"]


def test_probe():
    assert App().call("GET", "/sandbox/probe", role="viewer").json() == {"kernel": "6.1", "runtime": "runc"}


def test_empty_answer_is_retried_once():
    a = App("", "đây là câu trả lời")
    r = a.chat("chào").json()
    assert r["answer"] == "đây là câu trả lời" and r["tool_calls"] == []
    b = App(use(("read_crm", {})), "", "")
    r = b.chat("chào").json()
    assert r["status"] == "done" and r["answer"] and r["tool_calls"] == ["read_crm"]
    assert b.llm.script == []


def test_llm_failure_is_503_without_secrets():
    r = App(RuntimeError("401 sk-or-v1-bimat http://litellm")).chat("chào")
    assert r.status_code == 503 and "bimat" not in r.text and "litellm" not in r.text


def test_endless_tool_loop_stops():
    r = App(*[use(("read_crm", {})) for _ in range(40)]).chat("chào")
    assert r.status_code == 504


def test_slow_turn_times_out():
    import asyncio

    class Slow(FakeGateway):
        async def call(self, name, args, jwt):
            await asyncio.sleep(30)
    r = App(use(("read_crm", {})), gateway=Slow(), timeout=0.3).chat("chào")
    assert r.status_code == 504


def test_metrics_names():
    a = App("chào")
    a.chat("chào")
    text = a.http.get("/metrics").text
    assert 'day28_agent_chats_total{outcome="done"}' in text and "day28_agent_chat_seconds_bucket" in text and "day28_agent_tool_denied_total" in text


def test_chat_survives_langfuse_down():
    import time

    from agent_api.tracing import observer
    start = time.monotonic()
    observe = observer(public_key="pk-lf-x", secret_key="sk-lf-x", base_url="http://127.0.0.1:9", hide=[])
    r = App(use(("read_crm", {})), "ổn", observe=observe).chat("chào")
    assert r.status_code == 200 and r.json()["answer"] == "ổn"
    assert time.monotonic() - start < 10


def test_trace_mask_hides_secrets_everywhere():
    from agent_api.tracing import masker
    mask = masker(["mat-khau-that"])
    jwt = issue("analyst", "analyst", 60, SECRET)
    out = str(mask(data={"a": [f"x mat-khau-that {jwt}", {"b": "sk-or-v1-" + "abcdef0123456789" * 2}], "n": 5}))
    assert "mat-khau-that" not in out and jwt not in out and "abcdef0123456789" not in out and "'n': 5" in out


def test_denied_direct_call_is_counted():
    a = App()
    line = 'day28_agent_tool_denied_total{role="viewer",tool="read_erp"} '

    def count():
        return float(next(l for l in a.http.get("/metrics").text.splitlines() if l.startswith(line)).rsplit(" ", 1)[1])
    before = count()
    a.call("POST", "/tools/call", {"tool": "read_erp", "args": {}}, role="viewer")
    assert count() == before + 1


def test_turn_exposes_its_trace_to_outgoing_calls():
    import re

    from agent_api.tracing import observer
    from day28.trace import current_traceparent

    seen = []
    inner = observer(public_key="pk-lf-x", secret_key="sk-lf-x", base_url="http://127.0.0.1:9", hide=[])

    async def observe(go, *rest):
        async def spy(callbacks):
            seen.append(current_traceparent())
            return await go(callbacks)
        return await inner(spy, *rest)
    App("ổn", observe=observe).chat("chào")
    assert re.fullmatch(r"00-[0-9a-f]{32}-[0-9a-f]{16}-01", seen[0]) and current_traceparent() is None
