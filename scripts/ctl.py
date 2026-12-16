"""Điều khiển cả hệ: python -m scripts.ctl up|stop|status|reseed|reset. Makefile gọi vào đây. Chỉ dùng thư viện chuẩn."""
import argparse
import os
import subprocess
import sys
import time

from scripts import fetch_model, init_env

CORE = ["postgres", "kafka", "minio", "qdrant", "vllm-embedding", "litellm"]
AIRFLOW = ["airflow", "airflow-scheduler"]
AGENTS = ["mcp-data", "mcp-knowledge", "mcp-actions", "research-agent", "sandbox-runner", "agent-api"]
OBSERVABILITY = ["clickhouse", "redis", "langfuse-web", "langfuse-worker", "prometheus", "grafana"]
ALL = [*CORE, "connect", "pipeline", *AIRFLOW, *AGENTS, *OBSERVABILITY]
URLS = {"agent-api": "http://127.0.0.1:28101/docs", "airflow": "http://127.0.0.1:28102", "minio": "http://127.0.0.1:28104", "grafana": "http://127.0.0.1:28105",
        "prometheus": "http://127.0.0.1:28106", "litellm": "http://127.0.0.1:28108/ui", "langfuse-web": "http://127.0.0.1:28109"}


def step(text: str) -> None:
    print(f"\n==> {text}", flush=True)


def prepare() -> None:
    """Mọi thứ phải có trước khi đụng tới container. Sai thì dừng ngay, kèm cách sửa."""
    if os.environ.get("LOCAL_LLM") != "1":
        init_env.ensure_llm(init_env.ROOT / ".env", init_env.ROOT / ".llm.env")
    info = subprocess.run(["docker", "info", "--format", "{{.MemTotal}}"], capture_output=True, text=True)
    if info.returncode or not info.stdout.strip().isdigit():
        raise SystemExit("Docker chưa chạy. Hãy mở Docker Desktop (hoặc dịch vụ docker) rồi chạy lại.")
    if (gib := int(info.stdout) / 2**30) < 11.5:
        print(f"CẢNH BÁO: Docker chỉ có {gib:.1f} GiB RAM, hệ cần khoảng 12 GiB.")
    created = init_env.ensure(init_env.ROOT / ".env", init_env.ROOT / ".env.example", init_env.volume_exists(init_env.PG_VOLUME))
    print(f".env: sinh mới {len(created)} giá trị")


def wait_data(timeout: int = 600) -> None:
    """Gold đã công bố phải khớp Postgres (có gold_version thôi chưa đủ), và Qdrant phải đủ tài liệu."""
    from scripts.verify import gold_matches_source, qdrant_count
    documents = len(list((init_env.ROOT / "data" / "documents").glob("*.json")))
    deadline = time.monotonic() + timeout
    while True:
        gold, points = gold_matches_source(), qdrant_count()
        if gold and points >= documents:
            print(f"Gold khớp Postgres; Qdrant có {points} tài liệu")
            return
        if time.monotonic() > deadline:
            raise SystemExit(f"Dữ liệu chưa sẵn sàng sau {timeout} giây: Gold khớp nguồn = {bool(gold)}, Qdrant {points}/{documents}. Xem Airflow tại {URLS['airflow']}")
        time.sleep(5)


def up() -> None:
    start = time.monotonic()
    step("Chuẩn bị .env, .llm.env và mô hình embedding")
    prepare()
    fetch_model.main()
    from scripts import bootstrap  # nạp sau khi .env đã có
    from scripts.stack import LOCAL, compose
    if LOCAL:
        fetch_model.qwen()
    from scripts.wait_ready import wait

    def bring_up(*services: str) -> None:
        compose("up", "-d", "--no-deps", *services, quiet=False)

    def once(service: str) -> None:
        compose("run", "--rm", "--no-deps", "-T", service, quiet=False)

    step("Build image")
    compose("build", quiet=False)
    compose("build", "sandbox-image", quiet=False)
    if LOCAL:
        step("Mô hình Qwen trên GPU của máy")
        bring_up("qwen")
        wait(["qwen"])
    else:
        compose("rm", "-sf", "qwen")  # quay về nhà cung cấp thì trả lại GPU
    step("Core: CSDL, hàng đợi, lưu trữ, embedding, gateway")
    bring_up(*CORE)
    wait(CORE)
    bootstrap.ensure_keys()  # trước pipeline, nếu không bước embed đầu tiên nhận 401
    step("Dữ liệu: seed, CDC, pipeline, Airflow")
    once("seed")
    bring_up("connect", "pipeline")
    wait(["connect", "pipeline"])
    once("register-cdc")
    once("airflow-init")
    bring_up(*AIRFLOW)
    step("Agent và quan sát")
    bring_up(*AGENTS, *OBSERVABILITY)
    wait(ALL)
    step("Chờ dữ liệu đi hết CDC -> Gold -> Qdrant")
    wait_data()
    print(f"\nSẵn sàng: {len(ALL)} container healthy sau {time.monotonic() - start:.0f} giây.")
    for name, url in URLS.items():
        print(f"  {name:<13} {url}")


def status() -> int:
    from scripts.wait_ready import states
    now = states()
    for s in ALL:
        print(f"  {s:<18} {now.get(s, 'chưa tạo'):<12} {URLS.get(s, '')}")
    healthy = sum(now.get(s) == "healthy" for s in ALL)
    print(f"{healthy}/{len(ALL)} healthy")
    return 0 if healthy == len(ALL) else 1


def reseed(seed: int) -> None:
    from scripts.stack import compose
    step(f"Thay toàn bộ dữ liệu mẫu bằng seed {seed}")
    compose("run", "--rm", "--no-deps", "-T", "seed", "python", "-m", "pipeline.seed.load", "--seed", str(seed), "--replace", quiet=False)
    wait_data()


def reset(confirm: bool) -> None:
    if not confirm:
        raise SystemExit("Lệnh này XÓA TOÀN BỘ dữ liệu (mọi volume của vin-day28). Chắc chắn thì chạy: make reset CONFIRM=1")
    from scripts.stack import compose
    compose("down", "--volumes", "--remove-orphans", quiet=False)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["up", "stop", "status", "reseed", "reset"])
    p.add_argument("--seed", type=int, default=28)
    p.add_argument("--confirm", default="")
    a = p.parse_args()
    if a.command == "up":
        up()
    elif a.command == "status":
        raise SystemExit(status())
    elif a.command == "reseed":
        reseed(a.seed)
    elif a.command == "reset":
        reset(a.confirm == "1")
    else:
        from scripts.stack import compose
        compose("stop", quiet=False)
