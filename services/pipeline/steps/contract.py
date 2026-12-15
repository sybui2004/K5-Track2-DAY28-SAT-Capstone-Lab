"""Hợp đồng dữ liệu trên Silver. Vi phạm thì ném ContractViolation và không cho công bố."""
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import yaml

from .. import lineage, progress
from ..store import Store, safe_name


class ContractViolation(Exception):
    def __init__(self, failed: list[dict]):
        self.failed = failed
        super().__init__("Vi phạm hợp đồng dữ liệu: " + ", ".join(f"{f['check']} ({f['violations']} dòng)" for f in failed))


def run(store: Store, spec_path: Path, group: str, run_id: str) -> dict:
    with lineage.run(store, "contract" if group == "cdc" else f"{group}_contract", run_id) as ln:
        state = store.read_json(f"manifests/silver-{group}.json")
        if state is None:
            raise RuntimeError("chưa có Silver để kiểm")
        datasets = [d for d in yaml.safe_load(Path(spec_path).read_text(encoding="utf-8"))["schema"] if d["group"] == group]
        failed, checks = [], 0
        with duckdb.connect() as db:
            for name, version in state["silver_versions"].items():
                db.register(name, store.read(f"silver/{name}", version))
                ln.read(f"silver/{name}", version)
            for dataset in datasets:
                for check in dataset["quality"]:
                    checks += 1
                    violations = db.execute(check["query"]).fetchone()[0]
                    if violations != check["mustBe"]:
                        sample = [r[0] for r in db.execute(check["sample"]).fetchmany(20)] if "sample" in check else []
                        failed.append({"check": check["id"], "dataset": dataset["name"], "description": check["description"],
                                       "violations": violations, "sample_keys": sample})
        now = datetime.now(timezone.utc)
        report = {"ok": not failed, "run_id": run_id, "checked_at": now.isoformat(), **state, "checks": checks, "failed": failed}
        name = f"{now:%Y%m%dT%H%M%S%f}-{safe_name(run_id)}.json"
        store.write_json(f"contracts/{group}/{name}", report)
        store.write_json(f"contracts/latest-{group}.json", report)
        ln.wrote(f"contracts/{group}", checks)
        if failed:
            store.write_json(f"contracts/quarantine/{group}/{name}", report)
            # Lô này đã có kết luận: không chạy lại mỗi phút, chờ nguồn được sửa (sẽ có sự kiện mới).
            progress.settle(store, group, state["bronze_version"])
            raise ContractViolation(failed)
    return {"ok": True, "changed": True, "checks": checks}
