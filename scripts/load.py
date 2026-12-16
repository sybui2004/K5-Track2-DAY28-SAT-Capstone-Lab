"""Thử tải có số đo trên hệ đang chạy: python -m scripts.load. Ghi evidence/load-*.json. Có gọi mô hình thật (khoảng 0,01 USD)."""
import datetime as dt
import json
import math
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from scripts.stack import ROOT, http, scalar, sql
from scripts.verify import AGENT, eventually, gold_matches_source, login, new_thread
from tests.acceptance import truth

CHAT_LEVELS, TOOL_LEVELS = (1, 5, 10, 20), (1, 10, 50)
ORDERS = 5000


def percentile(values: list[float], q: float) -> float:
    """Phân vị theo hạng gần nhất: luôn trả một giá trị đã đo thật."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * q / 100) - 1)]


def summarize(level: int, rows: list[dict], wall: float) -> dict:
    ok = [r for r in rows if r["status"] == 200]
    seconds = [r["seconds"] for r in ok] or [0]
    return {"dong_thoi": level, "so_request": len(rows), "loi": len(rows) - len(ok), "tra_loi_sai": sum(not r["right"] for r in ok),
            "p50": round(percentile(seconds, 50), 2), "p95": round(percentile(seconds, 95), 2), "max": round(max(seconds), 2),
            "request_moi_giay": round(len(rows) / wall, 2)}


def fire(level: int, count: int, one) -> dict:
    def timed(i):
        start = time.monotonic()
        status, right = one(i)
        return {"status": status, "right": right, "seconds": time.monotonic() - start}
    start = time.monotonic()
    with ThreadPoolExecutor(level) as pool:
        rows = list(pool.map(timed, range(count)))
    result = summarize(level, rows, time.monotonic() - start)
    print("   ", result)
    return result


def chats(accounts: list[dict], token: str) -> list[dict]:
    def one(_i):
        a = random.choice(accounts)
        status, r = http("POST", f"{AGENT}/chat", {"message": f"Hạn mức tín dụng hiện tại của {a['id']} là bao nhiêu?", "thread_id": new_thread("load")}, token=token, timeout=150)
        return status, status == 200 and truth.has_amount(r["answer"], a["credit"])
    return [fire(n, max(10, 2 * n), one) for n in CHAT_LEVELS]


def tools(accounts: list[dict], token: str) -> list[dict]:
    def one(_i):
        a = random.choice(accounts)
        status, r = http("POST", f"{AGENT}/tools/call", {"tool": "read_crm", "args": {"account_id": a["id"]}}, token=token, timeout=60)
        return status, status == 200 and str(a["credit"]) in json.dumps(r)
    return [fire(n, 200 if n > 1 else 50, one) for n in TOOL_LEVELS]


def same_key(account: str, token: str) -> dict:
    """20 request cùng khóa idempotency bắn cùng lúc chỉ được sinh một dòng."""
    key, amount = f"load-{time.time_ns()}", random.randrange(10_000_000, 90_000_000, 1000) + 7
    args = {"account_id": account, "requested_vnd": amount, "reason": "thử tải", "idempotency_key": key}
    try:
        with ThreadPoolExecutor(20) as pool:
            got = list(pool.map(lambda _i: http("POST", f"{AGENT}/tools/call", {"tool": "create_credit_request", "args": args}, token=token, timeout=60), range(20)))
        rows = truth.requests(account, amount)
        result = {"request": 20, "http_200": sum(s == 200 for s, _ in got), "so_dong_trong_erp": len(rows)}
    finally:
        sql(f"DELETE FROM erp.credit_requests WHERE account_id = '{account}' AND requested_vnd = {amount} AND reason = 'thử tải'")
    print("   ", result)
    return result


def burst(account: str) -> dict:
    """Dồn một lúc nhiều đơn vào ERP, đo tới khi Gold khớp Postgres, rồi xóa và đo lại."""
    first = int(scalar("SELECT max(substring(id from 3)::bigint) FROM erp.orders WHERE id ~ '^O-[0-9]+$'")) + 1_000_000
    mine = f"id IN (SELECT 'O-' || g FROM generate_series({first}, {first + ORDERS - 1}) g)"

    def settle(query: str) -> float:
        start = time.monotonic()
        sql(query)
        eventually(gold_matches_source, 600, 2)
        return round(time.monotonic() - start, 1)
    try:
        columns = f"SELECT 'O-' || g, '{account}', 1000000, 'confirmed' FROM generate_series({first}, {first + ORDERS - 1}) g"
        added = settle(f"INSERT INTO erp.orders (id, account_id, amount_vnd, status) {columns}")
    finally:
        removed = settle(f"DELETE FROM erp.orders WHERE {mine}")
    result = {"so_don": ORDERS, "giay_toi_khi_gold_khop_sau_khi_them": added, "giay_toi_khi_gold_khop_sau_khi_xoa": removed}
    print("   ", result)
    return result


def main() -> None:
    started = dt.datetime.now().astimezone()
    accounts, token = truth.accounts(), login("analyst")
    report = {"started_at": started.isoformat()}
    for name, title, run in (
        ("tools", "/tools/call read_crm, không qua mô hình", lambda: tools(accounts, token)),
        ("same_key", "20 request tạo yêu cầu cùng khóa, cùng lúc", lambda: same_key(accounts[0]["id"], token)),
        ("chat", "/chat, mô hình thật", lambda: chats(accounts, token)),
        ("cdc", f"dồn {ORDERS} đơn qua CDC tới Gold", lambda: burst(accounts[0]["id"])),
    ):
        print(f"\n==> {title}")
        report[name] = run()
    path = ROOT / "evidence" / f"load-{started:%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"\n# ghi {path.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    sys.exit(main())
