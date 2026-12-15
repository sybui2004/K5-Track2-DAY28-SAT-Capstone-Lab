from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

from pipeline.main import Deps, create_app

SPEC = Path(__file__).parents[2] / "contracts" / "silver.yaml"
AUTH = {"authorization": "Bearer t0ken"}


def make(store, source, sink, tmp_path):
    from test_docs_steps import FakeEmbedder, FakeIndex
    return TestClient(create_app(Deps(store=store, source=source, sink=sink, index=FakeIndex(), embedder=FakeEmbedder(),
                                      contract_path=SPEC, documents=tmp_path / "documents", token="t0ken")))


@pytest.fixture
def client(store, source, sink, tmp_path):
    (tmp_path / "documents").mkdir()
    return make(store, source, sink, tmp_path)


def step(client, name):
    return client.post(f"/steps/{name}", json={"airflow_run_id": "manual__1"}, headers=AUTH)


def run_all(client):
    for name in ("bronze", "silver", "contract", "gold", "publish"):
        r = step(client, name)
        assert r.status_code == 200, r.text
        assert isinstance(r.json()["changed"], bool)


def test_token_required_everywhere_but_ops(client):
    for path in ("/publication", "/facts/C-1001", "/gold/region_summary", "/tables", "/lineage/events"):
        assert client.get(path).status_code == 401
    assert client.post("/steps/bronze", json={}).status_code == 401
    assert client.post("/steps/bronze", json={}, headers={"authorization": "Bearer sai"}).status_code == 401
    assert client.get("/health").status_code == client.get("/metrics").status_code == 200


def test_full_run_and_reads(client):
    assert client.get("/publication", headers=AUTH).status_code == 404
    run_all(client)
    assert step(client, "bronze").json()["changed"] is False
    p = client.get("/publication", headers=AUTH).json()
    f = client.get("/facts/C-1001", headers=AUTH).json()
    assert f["gold_version"] == p["gold_version"] and f["confirmed_total_vnd"] == 30_000_000
    assert client.get("/facts/C-9999", headers=AUTH).status_code == 404
    assert len(client.get("/gold/region_summary", headers=AUTH).json()["rows"]) == 2
    tables = client.get("/tables", headers=AUTH).json()
    assert tables["bronze/cdc"]["rows"] == 7 and "gold/account_facts" in tables
    assert len(client.get("/lineage/events?limit=3", headers=AUTH).json()["events"]) == 3


def test_violation_is_422_with_details_and_gold_is_409(client, source):
    source.account("C-1001", credit=9_000_000_000)
    step(client, "bronze"), step(client, "silver")
    r = step(client, "contract")
    assert r.status_code == 422
    assert r.json()["failed"][0]["sample_keys"] == ["C-1001"] and r.json()["message"]
    assert step(client, "gold").status_code == 409
    assert REGISTRY.get_sample_value("day28_pipeline_contract_ok", {"group": "cdc"}) == 0
    assert REGISTRY.get_sample_value("day28_pipeline_steps_total", {"step": "contract", "outcome": "failed"}) >= 1


def test_unknown_step_404_and_crash_500_without_internals(client, source, monkeypatch):
    assert step(client, "xoa").status_code == 404
    monkeypatch.setattr(source, "read", lambda _: (_ for _ in ()).throw(OSError("mat-khau-bi-mat")))
    r = step(client, "bronze")
    assert r.status_code == 500 and "mat-khau" not in r.text


def test_gauges_restored_after_restart(client, store, source, sink, tmp_path):
    run_all(client)
    REGISTRY.get_sample_value("day28_pipeline_gold_version")
    from pipeline import metrics
    metrics.GOLD_VERSION.set(0)
    make(store, source, sink, tmp_path)
    assert REGISTRY.get_sample_value("day28_pipeline_gold_version") == 1
    assert REGISTRY.get_sample_value("day28_pipeline_published_seconds") > 1_700_000_000
