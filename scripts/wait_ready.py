"""Chờ các service healthy. Không dùng `docker compose up --wait` vì có service chạy một lần rồi thoát."""
import json
import os
import sys
import time

from scripts.stack import compose

TIMEOUT = int(os.environ.get("WAIT_TIMEOUT", "900"))


def states() -> dict[str, str]:
    """Tên service -> healthy | starting | unhealthy | exited(<mã>) ..."""
    out = compose("ps", "-a", "--format", "json")
    rows = json.loads(out) if out.startswith("[") else [json.loads(l) for l in out.splitlines() if l]
    return {r["Service"]: (r.get("Health") or r["State"]) + (f"({r['ExitCode']})" if r["State"] == "exited" else "") for r in rows}


def wait(services: list[str], timeout: int = TIMEOUT) -> None:
    deadline = time.monotonic() + timeout
    crashes = dict.fromkeys(services, 0)
    while True:
        now = states()
        pending = {s: now.get(s, "chưa tạo") for s in services if now.get(s) != "healthy"}
        if not pending:
            return
        for s, state in pending.items():
            crashes[s] += state == "restarting"
        looping = [s for s in pending if crashes[s] >= 10]  # cứ khởi động lại mãi thì chờ thêm cũng vô ích
        if looping or time.monotonic() > deadline:
            for s in looping or pending:
                print(f"--- log {s}\n{compose('logs', '--tail', '30', s, check=False)}")
            raise SystemExit(f"Chưa sẵn sàng: {pending}")
        time.sleep(3)


if __name__ == "__main__":
    wait(sys.argv[1:])
    print("Sẵn sàng:", ", ".join(sys.argv[1:]))
