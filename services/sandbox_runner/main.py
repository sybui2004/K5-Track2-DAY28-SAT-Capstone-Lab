"""sandbox-runner: API nội bộ để chạy Python. Người gọi chỉ gửi được mã, không chọn image, mount hay mạng."""
import logging
import os
from dataclasses import asdict

from fastapi import Depends, FastAPI, HTTPException
from prometheus_client import Counter
from pydantic import BaseModel, ConfigDict, Field, field_validator

from day28.http import add_ops_routes, require_bearer

log = logging.getLogger("sandbox_runner")
RUNS = Counter("day28_sandbox_runs_total", "Lần chạy sandbox theo kết quả", ["outcome"])
for _o in ("ok", "error", "timeout"):
    RUNS.labels(_o)


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=8000, pattern=r"^[^\x00]*$")

    @field_validator("code")
    @classmethod
    def require_nonblank_code(cls, code: str) -> str:
        if not code.strip():
            raise ValueError("Mã Python không được chỉ chứa khoảng trắng")
        return code


def create_app(runner, token: str) -> FastAPI:
    app = FastAPI(title="sandbox-runner", docs_url=None, redoc_url=None, openapi_url=None)
    add_ops_routes(app)
    guard = [Depends(require_bearer(token))]

    def execute(code: str):
        try:
            result = runner.run(code)
        except Exception:
            RUNS.labels("error").inc()
            log.exception("không chạy được sandbox")
            raise HTTPException(503, "Sandbox tạm thời không chạy được mã.") from None
        RUNS.labels("timeout" if result.timed_out else "ok" if result.exit_code == 0 else "error").inc()
        return result

    @app.post("/run", dependencies=guard)
    def run(body: RunRequest):
        return asdict(execute(body.code))

    @app.get("/probe", dependencies=guard)
    def probe():
        result = execute("import os; print(os.uname().release)")
        return {"kernel": result.stdout.strip(), "runtime": result.runtime}

    return app


if __name__ == "__main__":
    import docker
    import uvicorn

    from .runner import Runner

    logging.basicConfig(level=logging.INFO)
    runner = Runner(docker.from_env(timeout=30))
    runner.sweep()
    log.info("runtime: %s", runner.runtime)
    uvicorn.run(create_app(runner, os.environ["SANDBOX_TOKEN"]), host="0.0.0.0", port=8000, access_log=False)
