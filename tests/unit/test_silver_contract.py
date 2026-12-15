from pathlib import Path

import pytest

from pipeline import progress
from pipeline.steps import bronze, contract, silver

SPEC = Path(__file__).parents[2] / "contracts" / "silver.yaml"


def ingest(store, source, run="r"):
    bronze.run(store, source, run)
    return silver.run(store, run)


def table(store, name):
    return {r["id"]: r for r in store.read(f"silver/{name}").to_pylist()}


def test_latest_offset_wins_and_delete_removes_row(store, source):
    source.account("C-1001", credit=200_000_000)
    source.put("crm.accounts", "C-1002", op="d")
    ingest(store, source)
    assert table(store, "accounts").keys() == {"C-1001"}
    assert table(store, "accounts")["C-1001"]["credit_vnd"] == 200_000_000


def test_reinsert_after_delete_comes_back(store, source):
    source.put("crm.accounts", "C-1002", op="d")
    source.account("C-1002", credit=1_000_000)
    ingest(store, source)
    assert table(store, "accounts")["C-1002"]["credit_vnd"] == 1_000_000


def test_unchanged_content_keeps_version(store, source):
    first = ingest(store, source)
    assert silver.run(store, "r2")["silver_versions"] == first["silver_versions"]


def test_seed_passes_at_least_15_checks(store):
    from conftest import FakeSource
    from pipeline.seed.generator import generate
    ds, src = generate(28), FakeSource()
    for name, rows in (("crm.accounts", ds.accounts), ("erp.orders", ds.orders), ("erp.credit_requests", ds.credit_requests)):
        for r in rows:
            src.put(name, r["id"], "r", **{k: v for k, v in r.items() if k != "id"})
    ingest(store, src)
    result = contract.run(store, SPEC, "cdc", "r")
    assert result["ok"] and result["checks"] >= 15


VIOLATIONS = {
    "sme_over_cap": (lambda s: s.account("C-1001", credit=401_000_000), "accounts_credit_within_segment_cap"),
    "mid_over_cap": (lambda s: s.account("C-1002", credit=2_001_000_000, segment="mid"), "accounts_credit_within_segment_cap"),
    "enterprise_over_cap": (lambda s: s.account("C-1002", credit=10_001_000_000, segment="enterprise"), "accounts_credit_within_segment_cap"),
    "negative_credit": (lambda s: s.account("C-1001", credit=-1), "accounts_credit_not_negative"),
    "missing_credit": (lambda s: s.account("C-1001", credit=None), "accounts_credit_not_negative"),
    "bad_status": (lambda s: s.account("C-1001", status="vip"), "accounts_status_domain"),
    "bad_segment": (lambda s: s.account("C-1001", segment="micro"), "accounts_segment_domain"),
    "blank_name": (lambda s: s.account("C-1001", name="  "), "accounts_text_not_blank"),
    "orphan_order": (lambda s: s.order("O-9", "C-9999"), "orders_account_exists"),
    "bad_order_status": (lambda s: s.order("O-9", "C-1001", status="lost"), "orders_status_domain"),
    "negative_order": (lambda s: s.order("O-9", "C-1001", amount=-5), "orders_amount_not_negative"),
    "orphan_request": (lambda s: s.request("R-9", "C-9999"), "credit_requests_account_exists"),
    "zero_request": (lambda s: s.request("R-9", "C-1001", amount=0), "credit_requests_amount_positive"),
    "bad_request_status": (lambda s: s.request("R-9", "C-1001", status="maybe"), "credit_requests_status_domain"),
    "duplicate_key": (lambda s: s.put("erp.credit_requests", "R-9", account_id="C-1001", requested_vnd=1, reason="x", status="submitted",
                                      idempotency_key="khoa-R-1", updated_at="x"), "credit_requests_key_unique"),
    "empty_orders": (lambda s: [s.put("erp.orders", o, op="d") for o in ("O-1", "O-2", "O-3")], "orders_not_empty"),
}


@pytest.mark.parametrize("name", VIOLATIONS)
def test_each_violation_is_caught_quarantined_and_settled(store, source, name):
    mutate, check_id = VIOLATIONS[name]
    mutate(source)
    ingest(store, source)
    with pytest.raises(contract.ContractViolation) as err:
        contract.run(store, SPEC, "cdc", "scheduled__2026-01-01T00:00:00+00:00")
    assert check_id in [f["check"] for f in err.value.failed]
    assert store.read_json("contracts/latest-cdc.json")["ok"] is False
    assert len(store.list_json("contracts/quarantine/cdc")) == 1
    assert progress.load(store, "cdc").settled_bronze_version == store.version("bronze/cdc")


def test_report_is_kept_for_every_run(store, source):
    ingest(store, source)
    contract.run(store, SPEC, "cdc", "r1")
    contract.run(store, SPEC, "cdc", "r2")
    assert len(store.list_json("contracts/cdc")) == 2
