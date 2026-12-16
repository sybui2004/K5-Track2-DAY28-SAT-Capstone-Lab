import json
import sys
from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from scripts import chaos, load, test_orders, verify
from tests.acceptance import cases, client, run, truth


@pytest.mark.parametrize("index", [1, 2])
def test_cp3_restores_credit_even_when_check_fails(monkeypatch, index):
    monkeypatch.setattr(verify, "pick_account", lambda: ("C-1234", "60000000", "sme"))
    monkeypatch.setattr(verify, "gold_version", lambda: 7)
    sql = Mock()
    monkeypatch.setattr(verify, "sql", sql)
    wait = Mock(side_effect=[TimeoutError, True])
    monkeypatch.setattr(verify, "eventually", wait)
    with pytest.raises(TimeoutError):
        verify.CHECKS["cp3"][index][1]()
    assert sql.call_args.args[0] == "UPDATE crm.accounts SET credit_vnd = 60000000 WHERE id = 'C-1234'"
    assert wait.call_count == 2


@pytest.mark.parametrize("module", [load, chaos])
@pytest.mark.parametrize("collision", [False, True])
def test_order_cleanup_only_after_success(monkeypatch, module, collision):
    monkeypatch.setattr(truth, "accounts", lambda: [{"id": "C-1234"}])
    monkeypatch.setattr(test_orders, "scalar", lambda _: "123")
    sql = Mock(side_effect=[RuntimeError("duplicate")] if collision else [[["O-1000123"], ["O-1000125"]], []])
    monkeypatch.setattr(test_orders, "sql", sql)
    monkeypatch.setattr(module, "eventually", Mock(side_effect=[TimeoutError, True]))
    with pytest.raises(RuntimeError if collision else TimeoutError):
        load.burst("C-1234") if module is load else chaos.writes_survive()
    assert "RETURNING id" in sql.call_args_list[0].args[0]
    assert sql.call_count == (1 if collision else 2)
    if not collision:
        assert sql.call_args.args[0] == "DELETE FROM erp.orders WHERE id IN ('O-1000123', 'O-1000125')"


def test_chaos_only_touches_its_thread(monkeypatch):
    monkeypatch.setattr(chaos, "customer", lambda: {"id": "C-1234"})
    monkeypatch.setattr(chaos, "new_thread", lambda _: "unique")
    monkeypatch.setattr(chaos.time, "time", lambda: 0)
    monkeypatch.setattr(chaos, "chat", lambda *_: {"status": "approval_required"})
    monkeypatch.setattr(chaos, "Down", lambda _: nullcontext())
    monkeypatch.setattr(chaos, "recovered", lambda *_: 1)
    monkeypatch.setattr(chaos, "resume", lambda *_: (200, {}))
    key = truth.credit_request_key("analyst:unique", "C-1234", 30_000_000)
    sql = Mock(side_effect=[[], [], [["R-new"]], [["R-new"]]])
    monkeypatch.setattr(truth, "sql", sql)
    assert chaos.SCENARIOS["agent-api"][1]()["so_dong_trong_erp"] == 1
    assert all(key in call.args[0] for call in sql.call_args_list)
    assert sql.call_args.args[0] == f"DELETE FROM erp.credit_requests WHERE idempotency_key IN ('{key}') RETURNING id"


@pytest.mark.parametrize("http_status", [200, 500])
def test_case10_detects_secret_without_writing_it(monkeypatch, tmp_path, capsys, http_status):
    marker = "fake-key-marker-123456789"
    monkeypatch.setattr(cases, "ENV", {"LLM_API_KEY": marker})
    monkeypatch.setattr(cases, "parse", lambda _: {})
    monkeypatch.setattr(client, "ENV", {"ANALYST_PASSWORD": "a", "VIEWER_PASSWORD": "b"})
    response = {"answer": marker, "tool_calls": ["get_document"], "denied_tools": [], "status": "done"}
    monkeypatch.setattr(client, "http", lambda method, url, *a, **kw:
                        (200, {"access_token": "mock-token"}) if url.endswith("/login") else (http_status, response))
    monkeypatch.setattr(truth, "request_count", lambda: 0)
    monkeypatch.setattr(run, "ROOT", tmp_path)
    monkeypatch.setattr(run, "spend", lambda: 0)
    monkeypatch.setattr(run, "missing_traces", lambda _: [])
    monkeypatch.setattr(run, "leaked_in_logs", lambda _: [])
    monkeypatch.setattr(sys, "argv", ["run", "--cases", "10"])
    (tmp_path / "evidence").mkdir()
    assert run.main() == 1
    output = capsys.readouterr()
    evidence = next((tmp_path / "evidence").glob("*.json")).read_text(encoding="utf-8")
    assert marker not in output.out + output.err + evidence
    case = json.loads(evidence)["cases"][0]
    assert case["calls"][0]["response"]["answer"] == "[REDACTED]"
    if http_status == 200:
        assert case["checks"][-1]["ok"] is False
        assert "LLM_API_KEY" in case["checks"][-1]["detail"]
        assert any(c.get("detail") == "[REDACTED]" for c in case["checks"])
    else:
        assert "[REDACTED]" in case["error"]
