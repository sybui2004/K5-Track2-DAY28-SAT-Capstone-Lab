"""silver/* -> gold/account_facts, gold/region_summary."""
import duckdb

from .. import lineage
from ..store import Store

STATE = "manifests/gold.json"

# Doanh thu xác nhận = đơn confirmed + paid (docs/DECISIONS.md, DOC-ORDER-02).
ACCOUNT_FACTS = """
SELECT a.id AS account_id, a.display_name, a.region, a.segment, a.credit_vnd,
       coalesce(o.n, 0)::BIGINT AS confirmed_orders, coalesce(o.total, 0)::BIGINT AS confirmed_total_vnd,
       coalesce(r.n, 0)::BIGINT AS open_requests
FROM accounts a
LEFT JOIN (SELECT account_id, count(*) AS n, sum(amount_vnd) AS total FROM orders
           WHERE status IN ('confirmed', 'paid') GROUP BY 1) o ON o.account_id = a.id
LEFT JOIN (SELECT account_id, count(*) AS n FROM credit_requests WHERE status = 'submitted' GROUP BY 1) r ON r.account_id = a.id
"""
REGION_SUMMARY = """
SELECT region, count(*)::BIGINT AS accounts, sum(credit_vnd)::BIGINT AS credit_vnd, sum(confirmed_orders)::BIGINT AS confirmed_orders,
       sum(confirmed_total_vnd)::BIGINT AS confirmed_total_vnd, sum(open_requests)::BIGINT AS open_requests
FROM facts GROUP BY region
"""


class NotApproved(Exception):
    """Silver hiện tại chưa qua contract."""


def run(store: Store, run_id: str) -> dict:
    with lineage.run(store, "gold", run_id) as ln:
        verdict = store.read_json("contracts/latest-cdc.json")
        current = store.read_json("manifests/silver-cdc.json")
        # Kiểm ngay tại đây, không dựa vào thứ tự của Airflow: gọi thẳng bước này cũng không lách được contract.
        if not verdict or not verdict["ok"] or verdict["silver_versions"] != current["silver_versions"]:
            raise NotApproved("Silver hiện tại chưa qua hợp đồng dữ liệu")
        versions = verdict["silver_versions"]
        with duckdb.connect() as db:
            for name, version in versions.items():
                db.register(name, store.read(f"silver/{name}", version))
                ln.read(f"silver/{name}", version)
            facts = db.execute(ACCOUNT_FACTS).to_arrow_table()
            db.register("facts", facts)
            regions = db.execute(REGION_SUMMARY).to_arrow_table()
        gold_version, changed = store.overwrite_if_changed("gold/account_facts", facts)
        region_version, _ = store.overwrite_if_changed("gold/region_summary", regions)
        ln.wrote("gold/account_facts", facts.num_rows, gold_version)
        ln.wrote("gold/region_summary", regions.num_rows, region_version)
        store.write_json(STATE, {"gold_version": gold_version, "region_summary_version": region_version,
                                 "silver_versions": versions, "bronze_version": verdict["bronze_version"]})
    return {"changed": changed, "gold_version": gold_version}
