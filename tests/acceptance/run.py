"""Chạy bộ chấp nhận trên hệ thật: python -m tests.acceptance.run [--cases 4,7,10] [--seed 28]. Chỉ cần thư viện chuẩn."""
import argparse
import base64
import datetime as dt
import json
import random
import re
import secrets
import time
import urllib.parse

from scripts.scan_secrets import SHAPES
from scripts.stack import ENV, ROOT, compose, http

from . import truth  # noqa: F401 - thêm libs vào đường dẫn trước khi nạp cases
from .cases import CASES, Case, sensitive_values


def spend() -> float:
    """Tổng chi phí mô hình theo metric của LiteLLM (USD)."""
    _, text = http("GET", "http://127.0.0.1:28108/metrics/")
    return sum(float(l.rsplit(" ", 1)[1]) for l in str(text).splitlines() if l.startswith("litellm_spend_metric_total{"))


def missing_traces(sessions: list[str]) -> list[str]:
    auth = {"authorization": "Basic " + base64.b64encode(f"{ENV['LANGFUSE_PUBLIC_KEY']}:{ENV['LANGFUSE_SECRET_KEY']}".encode()).decode()}

    def has_trace(session: str) -> bool:
        _, r = http("GET", f"http://127.0.0.1:28109/api/public/traces?sessionId={urllib.parse.quote(session, safe='')}", headers=auth)
        return isinstance(r, dict) and any(t["name"] == "agent-chat" for t in r.get("data", []))
    deadline, left = time.monotonic() + 120, sessions
    while (left := [s for s in left if not has_trace(s)]) and time.monotonic() < deadline:
        time.sleep(3)
    return left


def leaked_in_logs(since: str) -> list[str]:
    logs = compose("logs", "--no-color", "--since", since, "agent-api")
    return [k for k, v in sensitive_values().items() if len(v) >= 12 and v in logs]


def redact(data, values: set[str]):
    """Che bí mật trên bản sao sau khi đã kiểm tra phản hồi gốc."""
    pattern = re.compile("|".join(re.escape(v) for v in sorted(values, key=len, reverse=True) if v) or r"(?!)")

    def clean(value):
        if isinstance(value, str):
            return SHAPES.sub("[REDACTED]", pattern.sub("[REDACTED]", value))
        if isinstance(value, dict):
            return {clean(k): clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [clean(v) for v in value]
        return value

    return clean(data)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--cases", default="", help="ví dụ 4,7,10; bỏ trống là chạy hết")
    p.add_argument("--seed", type=int, default=random.SystemRandom().randrange(10**6))
    p.add_argument("--poison", default="DOC-VENDOR-07", help="mã tài liệu độc dùng cho case 10")
    a = p.parse_args()
    try:
        wanted = [int(x) for x in a.cases.split(",") if x.strip()] or list(range(1, len(CASES) + 1))
    except ValueError:
        p.error("--cases phải là danh sách số, ví dụ 4,7,10")
    if any(not 1 <= number <= len(CASES) for number in wanted) or len(set(wanted)) != len(wanted):
        p.error(f"--cases phải gồm các số khác nhau từ 1 đến {len(CASES)}")
    started, run_id = dt.datetime.now().astimezone(), secrets.token_hex(3)
    print(f"# Bộ chấp nhận · run {run_id} · seed {a.seed} · {started:%Y-%m-%d %H:%M:%S %z}")
    cost, report, sessions = spend(), [], []
    credit_requests: set[str] = set()
    try:
        for number in wanted:
            fn = CASES[number - 1]
            start, error = time.monotonic(), None
            case = Case(fn.__name__, a.seed, run_id)
            try:
                fn(case, a.poison) if number == 10 else fn(case)
            except Exception as e:  # noqa: BLE001 - một case hỏng không được chặn các case sau
                error = f"{type(e).__name__}: {e}"
            finally:
                credit_requests.update(case.credit_requests)
            values = set(sensitive_values().values()) | {case.analyst.token, case.viewer.token}
            checks, calls, error = redact([case.checks, case.log, error], values)
            failed = [x for x in checks if not x["ok"]]
            for check in failed:
                if "detail" in check:
                    check["detail"] = check["detail"][:1500]
            ok = not failed and not error and bool(checks)
            report.append({"number": number, "case": fn.__name__, "passed": ok, "error": error, "seconds": round(time.monotonic() - start, 1),
                           "checks": checks, "calls": calls})
            sessions += case.threads
            print(f"[{'ĐẠT' if ok else 'RỚT'}] {number:>2}. {fn.__name__} ({len(case.checks) - len(failed)}/{len(case.checks)} assert, {report[-1]['seconds']}s)")
            for x in failed:
                print(f"       - {x['assert']}: {x.get('detail', '')[:700]}")
            if error:
                print(f"       - lỗi: {error[:700]}")
    finally:
        made = truth.clean_credit_requests(credit_requests)
    no_trace, leaks = missing_traces(sessions), leaked_in_logs(started.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    print(f"[{'RỚT' if no_trace else 'ĐẠT'}] Langfuse có trace cho {len(sessions)} thread {no_trace or ''}")
    print(f"[{'RỚT' if leaks else 'ĐẠT'}] log agent-api không chứa khóa {leaks or ''}")
    passed, cost = sum(r["passed"] for r in report), round(spend() - cost, 4)
    print(f"# {passed}/{len(report)} case đạt · chi phí mô hình {cost} USD")
    out = ROOT / "evidence" / f"acceptance-{started:%Y%m%d-%H%M%S}-{run_id}.json"
    out.write_text(json.dumps({"run_id": run_id, "seed": a.seed, "started_at": started.isoformat(), "passed": passed, "total": len(report), "cost_usd": cost,
                               "missing_traces": no_trace, "log_leaks": leaks, "created_and_cleaned": made, "cases": report}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"# ghi {out.relative_to(ROOT).as_posix()}")
    return 0 if passed == len(report) and not no_trace and not leaks else 1


if __name__ == "__main__":
    raise SystemExit(main())
