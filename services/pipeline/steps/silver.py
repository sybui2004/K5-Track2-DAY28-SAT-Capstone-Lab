"""bronze/cdc -> silver/*: bản mới nhất của mỗi khóa."""
import duckdb

from .. import lineage
from ..store import Store

TABLES = {
    "accounts": ("vin.crm.accounts", {"display_name": "VARCHAR", "region": "VARCHAR", "segment": "VARCHAR", "status": "VARCHAR",
                                      "credit_vnd": "BIGINT", "updated_at": "VARCHAR"}),
    "orders": ("vin.erp.orders", {"account_id": "VARCHAR", "amount_vnd": "BIGINT", "status": "VARCHAR", "updated_at": "VARCHAR"}),
    "credit_requests": ("vin.erp.credit_requests", {"account_id": "VARCHAR", "requested_vnd": "BIGINT", "reason": "VARCHAR",
                                                    "status": "VARCHAR", "idempotency_key": "VARCHAR", "updated_at": "VARCHAR"}),
}
STATE = "manifests/silver-cdc.json"


def run(store: Store, run_id: str) -> dict:
    with lineage.run(store, "silver", run_id) as ln:
        bronze_version = store.version("bronze/cdc")
        if bronze_version is None:
            raise RuntimeError("chưa có Bronze")
        bronze = store.read("bronze/cdc", bronze_version)
        ln.read("bronze/cdc", bronze_version)
        versions = {}
        with duckdb.connect() as db:
            db.register("bronze", bronze)
            for name, (topic, columns) in TABLES.items():
                # TRY_CAST: giá trị không ép được thành NULL để contract bắt, thay vì làm sập bước này.
                fields = ", ".join(f"TRY_CAST(after_json->>'$.{c}' AS {t}) AS {c}" for c, t in columns.items())
                data = db.execute(f"""
                    SELECT key_id AS id, {fields} FROM (
                        SELECT *, ROW_NUMBER() OVER (PARTITION BY key_id ORDER BY offset_id DESC) AS rn
                        FROM bronze WHERE topic = ?
                    ) WHERE rn = 1 AND op <> 'd'""", [topic]).to_arrow_table()
                versions[name], _ = store.overwrite_if_changed(f"silver/{name}", data)
                ln.wrote(f"silver/{name}", data.num_rows, versions[name])
        # Nhớ version Bronze đã đọc: sự kiện đến sau đó chưa được coi là đã xử lý.
        store.write_json(STATE, {"bronze_version": bronze_version, "silver_versions": versions})
    return {"changed": True, "bronze_version": bronze_version, "silver_versions": versions}
