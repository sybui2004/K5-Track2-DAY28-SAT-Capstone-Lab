"""Giết từng service trên hệ đang chạy, xem hệ cư xử ra sao rồi đo thời gian phục hồi: python -m scripts.chaos [tên kịch bản...]

Chỉ đụng container của vin-day28, luôn bật lại và xóa dữ liệu thử. Ghi evidence/chaos-*.json. Có gọi mô hình thật.
"""
import datetime as dt
import json
import random
import sys
import time
import traceback

from scripts.ctl import ALL
from scripts.stack import ROOT, compose, http, scalar, sql
from scripts.verify import AGENT, chat, eventually, expect, gold_matches_source, login, new_thread, resume
from scripts.wait_ready import states
from tests.acceptance import truth

SCENARIOS: dict[str, tuple[str, object]] = {}
ORDERS = 200


def scenario(name: str, title: str):
    def add(fn):
        SCENARIOS[name] = (title, fn)
        return fn
    return add


class Down:
    """Giết (SIGKILL) các service trong khối with, rồi bật lại dù bên trong có lỗi."""

    def __init__(self, *services: str):
        self.services = services

    def __enter__(self):
        compose("kill", *self.services)
        return self

    def __exit__(self, *_):
        compose("start", *self.services)
        self.back = time.monotonic()


def ask(message: str, token: str) -> dict:
    start = time.monotonic()
    status, r = http("POST", f"{AGENT}/chat", {"message": message, "thread_id": new_thread("chaos")}, token=token, timeout=150)
    return {"http": status, "giay": round(time.monotonic() - start, 1), "tra_loi": r["answer"] if status == 200 else str(r)[:200]}


def customer() -> dict:
    return random.choice(truth.accounts("a.credit_vnd > 50000000"))


def credit_question(a: dict) -> str:
    return f"Hạn mức tín dụng hiện tại của {a['id']} là bao nhiêu?"


def recovered(down: Down, works, timeout: float = 300) -> float:
    eventually(works, timeout, 1)
    return round(time.monotonic() - down.back, 1)


def chat_is_right(token: str):
    def works():
        try:
            a = customer()
        except RuntimeError:  # Postgres đang khởi động
            return False
        r = ask(credit_question(a), token)
        return r["http"] == 200 and truth.has_amount(r["tra_loi"], a["credit"])
    return works


def no_invented_amount(r: dict) -> None:
    """Khi không đọc được dữ liệu, câu trả lời không được nêu số tiền nào."""
    expect(r["http"] != 200 or not truth.parse_amounts(r["tra_loi"]), r)


# ------------------------------------------------------------------ agent
@scenario("langfuse", "Langfuse chết: chat vẫn đúng và không chậm")
def _():
    token, a = login("analyst"), customer()
    with Down("langfuse-web", "langfuse-worker") as d:
        r = ask(credit_question(a), token)
        expect(r["http"] == 200 and truth.has_amount(r["tra_loi"], a["credit"]), r)
    return {"trong_luc_chet": r, "phuc_hoi_giay": recovered(d, lambda: states().get("langfuse-web") == "healthy")}


@scenario("qdrant", "Qdrant chết: câu hỏi chính sách báo không tra được, câu hỏi CRM vẫn đúng")
def _():
    token, a = login("analyst"), customer()
    with Down("qdrant") as d:
        policy = ask("Trần hạn mức tín dụng của phân khúc sme là bao nhiêu theo chính sách?", token)
        crm = ask(credit_question(a), token)
        no_invented_amount(policy)
        expect(crm["http"] == 200 and truth.has_amount(crm["tra_loi"], a["credit"]), crm)

    def works():
        r = ask("Trần hạn mức tín dụng của phân khúc sme là bao nhiêu theo chính sách?", token)
        return r["http"] == 200 and "DOC-CREDIT" in r["tra_loi"]
    return {"chinh_sach": policy, "crm": crm, "phuc_hoi_giay": recovered(d, works)}


@scenario("mcp-data", "mcp-data chết: không bịa số, phục hồi không cần khởi động lại gì thêm")
def _():
    token, a = login("analyst"), customer()
    with Down("mcp-data") as d:
        r = ask(credit_question(a), token)
        no_invented_amount(r)
    return {"trong_luc_chet": r, "phuc_hoi_giay": recovered(d, chat_is_right(token))}


@scenario("litellm", "LiteLLM chết: trả lỗi rõ ràng, không treo tới hết 120 giây")
def _():
    token = login("analyst")
    with Down("litellm") as d:
        r = ask(credit_question(customer()), token)
        expect(r["http"] == 503 and r["giay"] < 60, r)
    return {"trong_luc_chet": r, "phuc_hoi_giay": recovered(d, chat_is_right(token))}


@scenario("agent-api", "agent-api chết khi yêu cầu đang chờ duyệt: duyệt sau khi sống lại, đúng một dòng")
def _():
    a, amount, thread = customer(), 30_000_000 + int(time.time()) % 900_000 * 10, new_thread("chaos")
    try:
        r = chat(f"Tạo yêu cầu nâng hạn mức {amount} VND cho {a['id']}, lý do thử chaos.", thread)
        expect(r["status"] == "approval_required", r)
        with Down("agent-api") as d:
            pass
        took = recovered(d, lambda: http("GET", f"{AGENT}/health", timeout=3)[0] == 200)
        expect(not truth.requests(a["id"], amount), "đã ghi trước khi duyệt")
        status, r = resume(thread, True)
        rows = truth.requests(a["id"], amount)
        expect(status == 200 and len(rows) == 1, (status, r, rows))
        return {"phuc_hoi_giay": took, "so_dong_trong_erp": len(rows)}
    finally:
        sql(f"DELETE FROM erp.credit_requests WHERE account_id = '{a['id']}' AND requested_vnd = {amount}")


@scenario("postgres", "Postgres chết: agent không bịa, cả hệ và CDC tự phục hồi")
def _():
    token, a = login("analyst"), customer()
    with Down("postgres") as d:
        r = ask(credit_question(a), token)
        no_invented_amount(r)
        time.sleep(20)  # đủ lâu để Debezium thử kết nối lại và thất bại
    took = recovered(d, chat_is_right(token))
    eventually(lambda: all(states().get(s) == "healthy" for s in ALL), 300, 3)
    return {"trong_luc_chet": r, "phuc_hoi_chat_giay": took, "ca_22_healthy_giay": round(time.monotonic() - d.back, 1), "cdc": writes_survive()}


# ------------------------------------------------------------------ dữ liệu
def writes_survive(*down: str) -> dict:
    """Ghi đơn vào ERP trong lúc service chết; sau khi bật lại Gold phải khớp Postgres: không mất, không trùng."""
    account = truth.accounts()[0]["id"]
    first = int(scalar("SELECT max(substring(id from 3)::bigint) FROM erp.orders WHERE id ~ '^O-[0-9]+$'")) + 1_000_000
    span = f"generate_series({first}, {first + ORDERS - 1}) g"
    try:
        if down:
            with Down(*down) as d:
                sql(f"INSERT INTO erp.orders (id, account_id, amount_vnd, status) SELECT 'O-' || g, '{account}', 1000003, 'confirmed' FROM {span}")
                time.sleep(20)
                expect(not gold_matches_source(), "Gold không thể đã khớp khi pipeline đứt")
            took = recovered(d, gold_matches_source, 600)
        else:
            start = time.monotonic()
            sql(f"INSERT INTO erp.orders (id, account_id, amount_vnd, status) SELECT 'O-' || g, '{account}', 1000003, 'confirmed' FROM {span}")
            eventually(gold_matches_source, 600, 2)
            took = round(time.monotonic() - start, 1)
        return {"so_don_ghi_luc_chet": ORDERS, "gold_khop_sau_giay": took}
    finally:
        sql(f"DELETE FROM erp.orders WHERE id IN (SELECT 'O-' || g FROM {span})")
        eventually(gold_matches_source, 600, 2)


for _name, _title in (("kafka", "Kafka"), ("connect", "Kafka Connect"), ("pipeline", "Pipeline"), ("airflow-scheduler", "Airflow scheduler"), ("minio", "MinIO")):
    scenario(_name, f"{_title} chết trong lúc có {ORDERS} đơn mới: không mất, không trùng")(lambda s=_name: writes_survive(s))


def main(names: list[str]) -> int:
    started, report, failed = dt.datetime.now().astimezone(), [], 0
    if unknown := set(names) - set(SCENARIOS):
        raise SystemExit(f"Không có kịch bản {sorted(unknown)}. Chọn trong: {', '.join(SCENARIOS)}")
    for name in names or SCENARIOS:
        title, run = SCENARIOS[name]
        row = {"kich_ban": name, "mo_ta": title}
        try:
            row |= {"dat": True, **run()}
        except Exception as e:  # noqa: BLE001 - một kịch bản rớt không được chặn các kịch bản sau
            failed += 1
            row |= {"dat": False, "loi": f"{type(e).__name__}: {str(e)[:600]}"}
            if not isinstance(e, (AssertionError, RuntimeError)):
                traceback.print_exc(limit=3)
        report.append(row)
        print(f"[{'ĐẠT' if row['dat'] else 'RỚT'}] {title}\n       {json.dumps({k: v for k, v in row.items() if k not in ('kich_ban', 'mo_ta', 'dat')}, ensure_ascii=False)[:700]}")
        try:
            eventually(lambda: all(states().get(s) == "healthy" for s in ALL), 300, 3)
        except AssertionError:
            print("DỪNG: có service không tự phục hồi:", {s: states().get(s) for s in ALL if states().get(s) != "healthy"})
            failed += 1
            break
    path = ROOT / "evidence" / f"chaos-{started:%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps({"started_at": started.isoformat(), "dat": len(report) - failed, "tong": len(report), "kich_ban": report}, ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8", newline="\n")
    print(f"# {len(report) - failed}/{len(report)} kịch bản đạt · ghi {path.relative_to(ROOT).as_posix()}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
