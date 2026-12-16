"""Chạy một đoạn Python trong container tạm đã cứng hóa, luôn xóa container sau khi chạy."""
import logging
import threading
import time
from dataclasses import dataclass

import requests
from docker.types import LogConfig

log = logging.getLogger("sandbox_runner")

IMAGE = "vin-day28/sandbox"
LABEL = "vin-day28.sandbox"
MAX_STDOUT, MAX_STDERR = 4000, 2000
PARALLEL = 4


@dataclass(frozen=True)
class RunResult:
    exit_code: int
    timed_out: bool
    stdout: str
    stderr: str
    oom_killed: bool
    runtime: str
    seconds: float


def pick_runtime(available: dict) -> str:
    """gVisor nếu Docker có, ngược lại runc (các cờ cứng hóa vẫn giữ nguyên)."""
    return "runsc" if "runsc" in available else "runc"


def container_options(code: str, runtime: str) -> dict:
    return {
        "image": IMAGE,
        "command": ["python", "-I", "-c", code],
        "runtime": runtime,
        "network_mode": "none",
        "read_only": True,
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"],
        "user": "65534:65534",
        "working_dir": "/tmp",
        "pids_limit": 64,
        "mem_limit": "128m",
        "memswap_limit": "128m",  # bằng mem_limit: không được dùng swap
        "nano_cpus": 1_000_000_000,
        "tmpfs": {"/tmp": "rw,noexec,nosuid,nodev,size=16m,mode=1777"},
        "log_config": LogConfig(type="json-file", config={"max-size": "1m", "max-file": "1"}),  # in vô hạn không làm đầy đĩa
        "labels": {LABEL: "1"},
    }


class Runner:
    def __init__(self, client, timeout: float = 10):
        self.docker, self.timeout = client, timeout
        self.runtime = pick_runtime(client.info().get("Runtimes", {}))
        self.slots = threading.BoundedSemaphore(PARALLEL)

    def sweep(self) -> None:
        """Dọn container sót lại nếu lần trước runner chết giữa chừng."""
        for c in self.docker.containers.list(all=True, filters={"label": LABEL}):
            c.remove(force=True)

    def run(self, code: str) -> RunResult:
        if not self.slots.acquire(timeout=20):
            raise RuntimeError("sandbox đang bận")
        try:
            return self._run(code)
        finally:
            self.slots.release()

    def _run(self, code: str) -> RunResult:
        container = self.docker.containers.create(**container_options(code, self.runtime))
        try:
            started, timed_out = time.monotonic(), False
            container.start()
            try:
                container.wait(timeout=self.timeout)
            except (requests.exceptions.ReadTimeout, requests.exceptions.ConnectionError):  # docker-py báo quá hạn bằng một trong hai
                timed_out = True
                try:
                    container.kill()
                except Exception:  # noqa: BLE001 - có thể vừa tự thoát
                    log.info("container đã thoát trước khi bị kill")
                container.wait(timeout=10)
            seconds = round(time.monotonic() - started, 2)
            container.reload()
            state = container.attrs["State"]
            return RunResult(
                exit_code=137 if timed_out else state["ExitCode"],
                timed_out=timed_out,
                stdout=container.logs(stdout=True, stderr=False).decode("utf-8", "replace")[:MAX_STDOUT],
                stderr=container.logs(stdout=False, stderr=True).decode("utf-8", "replace")[-MAX_STDERR:],  # dòng lỗi nằm ở cuối
                oom_killed=bool(state.get("OOMKilled")),
                runtime=container.attrs["HostConfig"]["Runtime"],  # runtime thật, không phải runtime mong muốn
                seconds=seconds,
            )
        finally:
            container.remove(force=True)
