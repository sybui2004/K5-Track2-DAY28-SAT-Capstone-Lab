import os
import shutil
import subprocess
from pathlib import Path

import pytest

RULES = Path(__file__).resolve().parents[2] / "infra" / "prometheus"


@pytest.mark.skipif(not shutil.which("docker"), reason="cần Docker để chạy promtool")
def test_slo_rules():
    r = subprocess.run(["docker", "run", "--rm", "-v", f"{RULES}:/p:ro", "--entrypoint", "promtool", "prom/prometheus:v3.5.0", "test", "rules", "/p/tests/slo_test.yaml"],
                       capture_output=True, text=True, encoding="utf-8", env={**os.environ, "MSYS_NO_PATHCONV": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
