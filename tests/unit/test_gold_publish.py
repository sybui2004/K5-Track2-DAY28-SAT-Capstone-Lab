from pathlib import Path

import pytest

from pipeline.steps import bronze, contract, gold, publish, silver
from pipeline.serving import facts, publication

SPEC = Path(__file__).parents[2] / "contracts" / "silver.yaml"


def run_all(store, source, sink, run="r"):
    changed = bronze.run(store, source, run)["changed"]
    if changed:
        silver.run(store, run)
        contract.run(store, SPEC, "cdc", run)
        gold.run(store, run)
        publish.run(store, sink, run)
    return changed


def test_confirmed_total_counts_confirmed_and_paid_only(store, source, sink):
    run_all(store, source, sink)
    f = facts(store, "C-1001")
    assert (f["confirmed_orders"], f["confirmed_total_vnd"], f["open_requests"]) == (2, 30_000_000, 1)
    g = facts(store, "C-1002")
    assert (g["confirmed_orders"], g["confirmed_total_vnd"], g["open_requests"]) == (0, 0, 0)
    assert facts(store, "C-9999") is None


def test_region_summary_totals_match(store, source, sink):
    run_all(store, source, sink)
    rows = {r["region"]: r for r in store.read("gold/region_summary").to_pylist()}
    assert rows["Hà Nội"]["confirmed_total_vnd"] == 30_000_000 and rows["Đà Nẵng"]["accounts"] == 1


def test_gold_refuses_unchecked_silver(store, source, sink):
    run_all(store, source, sink)
    version = store.version("gold/account_facts")
    source.account("C-1001", credit=5_000_000)
    bronze.run(store, source, "r2")
    silver.run(store, "r2")
    with pytest.raises(gold.NotApproved):
        gold.run(store, "r2")
    assert store.version("gold/account_facts") == version


def test_violation_keeps_published_version_then_recovers(store, source, sink):
    run_all(store, source, sink)
    before = publication(store)
    source.account("C-1001", credit=9_000_000_000)
    with pytest.raises(contract.ContractViolation):
        run_all(store, source, sink, "r2")
    with pytest.raises(gold.NotApproved):
        gold.run(store, "r2")
    assert publication(store) == before and facts(store, "C-1001")["credit_vnd"] == 100_000_000
    source.account("C-1001", credit=90_000_000)
    run_all(store, source, sink, "r3")
    assert publication(store)["gold_version"] > before["gold_version"]
    assert facts(store, "C-1001")["credit_vnd"] == 90_000_000


def test_facts_reads_published_not_latest_version(store, source, sink):
    run_all(store, source, sink)
    old = publication(store)["gold_version"]
    source.account("C-1001", credit=7_000_000)
    bronze.run(store, source, "r2"); silver.run(store, "r2"); contract.run(store, SPEC, "cdc", "r2"); gold.run(store, "r2")
    f = facts(store, "C-1001")
    assert (f["credit_vnd"], f["gold_version"]) == (100_000_000, old)


def test_deleted_account_leaves_gold_and_serving(store, source, sink):
    run_all(store, source, sink)
    for table, key in (("erp.orders", "O-1"), ("erp.orders", "O-2"), ("erp.orders", "O-3"), ("erp.credit_requests", "R-1"),
                       ("erp.credit_requests", "R-2"), ("crm.accounts", "C-1001")):
        source.put(table, key, op="d")
    source.order("O-10", "C-1002")
    source.request("R-10", "C-1002")
    run_all(store, source, sink, "r2")
    assert facts(store, "C-1001") is None and sink.rows.keys() == {"C-1002"}


def test_replay_keeps_gold_version(store, source, sink):
    run_all(store, source, sink)
    version = publication(store)["gold_version"]
    assert run_all(store, source, sink, "r2") is False
    silver.run(store, "r3"); contract.run(store, SPEC, "cdc", "r3"); gold.run(store, "r3"); publish.run(store, sink, "r3")
    assert publication(store)["gold_version"] == version


def test_crash_after_bronze_is_picked_up_next_run(store, source, sink, monkeypatch):
    monkeypatch.setattr(store, "overwrite_if_changed", lambda *a: (_ for _ in ()).throw(OSError("mất kết nối")))
    with pytest.raises(OSError):
        run_all(store, source, sink)
    monkeypatch.undo()
    assert run_all(store, source, sink, "r2") is True      # không có sự kiện mới nhưng vẫn phải chạy tiếp
    assert run_all(store, source, sink, "r3") is False


def test_event_arriving_mid_run_is_not_marked_settled(store, source, sink):
    bronze.run(store, source, "r1")
    silver.run(store, "r1")
    source.account("C-1001", credit=8_000_000)
    bronze.run(store, source, "r1b")
    contract.run(store, SPEC, "cdc", "r1"); gold.run(store, "r1"); publish.run(store, sink, "r1")
    assert run_all(store, source, sink, "r2") is True
    assert facts(store, "C-1001")["credit_vnd"] == 8_000_000


def test_settled_violation_does_not_rerun(store, source, sink):
    source.account("C-1001", credit=9_000_000_000)
    with pytest.raises(contract.ContractViolation):
        run_all(store, source, sink)
    assert run_all(store, source, sink, "r2") is False


def test_crash_between_serving_and_manifest_republishes(store, source, sink, monkeypatch):
    write = store.write_json
    monkeypatch.setattr(store, "write_json", lambda p, o: (_ for _ in ()).throw(OSError()) if p == "manifests/latest.json" else write(p, o))
    with pytest.raises(OSError):
        run_all(store, source, sink)
    monkeypatch.undo()
    assert run_all(store, source, sink, "r2") is True
    assert publication(store)["gold_version"] == 1 and sink.calls == 2
