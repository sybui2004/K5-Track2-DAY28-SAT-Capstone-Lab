"""gold -> serving.account_features (Postgres) và manifests/latest.json."""
import time
from datetime import datetime, timezone
from typing import Protocol

import pyarrow.compute as pc

from .. import lineage, progress
from ..serving import MANIFEST
from ..store import Store
from .gold import STATE


class ServingSink(Protocol):
    def replace(self, rows: list[dict], gold_version: int) -> None: ...


class PostgresSink:
    COLUMNS = ["account_id", "credit_vnd", "confirmed_orders", "confirmed_total_vnd", "open_requests"]

    def __init__(self, dsn: str):
        self.dsn = dsn

    def replace(self, rows: list[dict], gold_version: int) -> None:
        import psycopg
        updates = ", ".join(f"{c} = excluded.{c}" for c in self.COLUMNS[1:] + ["gold_version"])
        with psycopg.connect(self.dsn) as conn, conn.cursor() as cur:  # một transaction
            cur.execute("DELETE FROM serving.account_features WHERE NOT (account_id = ANY(%s))", [[r["account_id"] for r in rows]])
            cur.executemany(
                f"INSERT INTO serving.account_features ({', '.join(self.COLUMNS)}, gold_version) VALUES (%s, %s, %s, %s, %s, %s) "
                f"ON CONFLICT (account_id) DO UPDATE SET {updates}, updated_at = now()",
                [[r[c] for c in self.COLUMNS] + [gold_version] for r in rows])


def _differs(state: dict, manifest: dict) -> bool:
    return any(manifest.get(k) != state[k] for k in ("gold_version", "region_summary_version"))


def resume(store: Store, sink: ServingSink, run_id: str) -> bool:
    """Làm nốt lần công bố dở dang. Gọi trước khi nhận lô mới: lô mới có thể bị contract chặn và không bao giờ tới publish."""
    state = store.read_json(STATE)  # chỉ bước gold ghi, sau khi Silver đã qua contract
    if state is None or not _differs(state, store.read_json(MANIFEST, {})):
        return False
    run(store, sink, run_id)
    return True


def run(store: Store, sink: ServingSink, run_id: str) -> dict:
    with lineage.run(store, "publish", run_id) as ln:
        state = store.read_json(STATE)
        if state is None:
            raise RuntimeError("chưa có Gold để công bố")
        version = state["gold_version"]
        ln.read("gold/account_facts", version)
        changed = _differs(state, store.read_json(MANIFEST, {}))
        if changed:
            rows = store.read("gold/account_facts", version).to_pylist()
            sink.replace(rows, version)
            ln.wrote("serving.account_features", len(rows), version)
            newest = pc.max(store.read("bronze/cdc", state["bronze_version"])["source_ms"]).as_py()
            now = time.time()
            store.write_json(MANIFEST, {
                "gold_version": version, "region_summary_version": state["region_summary_version"],
                "published_at": datetime.fromtimestamp(now, timezone.utc).isoformat(),
                "cdc_delay_seconds": round(max(0.0, now - newest / 1000), 1), "silver_versions": state["silver_versions"]})
        progress.settle(store, "cdc", state["bronze_version"])
    return {"changed": changed, "gold_version": version}
