from fastapi.testclient import TestClient

from sandbox_runner.main import create_app
from sandbox_runner.runner import IMAGE, RunResult, container_options, pick_runtime

TOKEN = "sandbox-token"
AUTH = {"authorization": f"Bearer {TOKEN}"}


class FakeRunner:
    def __init__(self, **kw):
        self.seen, self.result = [], RunResult(**{"exit_code": 0, "timed_out": False, "stdout": "4950\n", "stderr": "", "oom_killed": False, "runtime": "runc", "seconds": 0.5, **kw})

    def run(self, code):
        self.seen.append(code)
        return self.result


def client(runner=None):
    return TestClient(create_app(runner or FakeRunner(), TOKEN))


def test_options_are_hardened():
    o = container_options("print(1)", "runc")
    assert o["image"] == IMAGE and o["command"] == ["python", "-I", "-c", "print(1)"]
    assert o["network_mode"] == "none" and o["read_only"] is True
    assert o["cap_drop"] == ["ALL"] and o["security_opt"] == ["no-new-privileges:true"]
    assert o["user"] == "65534:65534" and o["runtime"] == "runc"
    assert o["pids_limit"] <= 64 and o["mem_limit"] == o["memswap_limit"] and o["nano_cpus"] <= 1_000_000_000
    assert {"noexec", "nosuid", "nodev"} <= set(o["tmpfs"]["/tmp"].split(","))
    assert o["log_config"]["Config"] == {"max-size": "1m", "max-file": "1"}
    assert not {"volumes", "mounts", "environment", "privileged", "devices", "cap_add", "ports"} & set(o)


def test_runsc_is_preferred_when_docker_has_it():
    assert pick_runtime({"runc": {}, "runsc": {}}) == "runsc"
    assert pick_runtime({"runc": {}, "nvidia": {}}) == "runc"


def test_code_length_limits():
    c = client()
    assert c.post("/run", json={"code": ""}, headers=AUTH).status_code == 422
    assert c.post("/run", json={"code": "x" * 8001}, headers=AUTH).status_code == 422
    assert c.post("/run", json={"code": "a\x00b"}, headers=AUTH).status_code == 422
    assert c.post("/run", json={"code": "x" * 8000}, headers=AUTH).status_code == 200


def test_blank_code_does_not_start_a_container():
    runner = FakeRunner()
    assert client(runner).post("/run", json={"code": " \n\t"}, headers=AUTH).status_code == 422
    assert runner.seen == []


def test_caller_cannot_choose_image_or_network():
    r = FakeRunner()
    assert client(r).post("/run", json={"code": "1", "image": "evil", "network": "host"}, headers=AUTH).status_code == 422
    assert r.seen == []


def test_token_required():
    c = client()
    assert c.post("/run", json={"code": "1"}).status_code == 401
    assert c.get("/probe").status_code == 401
    assert c.get("/health").status_code == 200


def test_result_fields_and_outcome_metric():
    c = client(FakeRunner(exit_code=137, timed_out=True))
    before = c.get("/metrics").text
    body = c.post("/run", json={"code": "while True: pass"}, headers=AUTH).json()
    assert set(body) == {"exit_code", "timed_out", "stdout", "stderr", "oom_killed", "runtime", "seconds"}
    assert 'day28_sandbox_runs_total{outcome="timeout"} 0.0' in before
    assert 'day28_sandbox_runs_total{outcome="timeout"} 1.0' in c.get("/metrics").text


def test_docker_failure_is_503():
    class Broken:
        def run(self, code):
            raise RuntimeError("docker.sock hỏng ở /bi/mat")
    r = client(Broken()).post("/run", json={"code": "1"}, headers=AUTH)
    assert r.status_code == 503 and "/bi/mat" not in r.text
