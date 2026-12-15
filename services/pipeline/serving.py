"""Đọc Gold theo đúng version đã công bố, không theo version mới nhất."""
from .store import Store

MANIFEST = "manifests/latest.json"


def publication(store: Store) -> dict | None:
    return store.read_json(MANIFEST)


def published_rows(store: Store, table: str = "account_facts") -> tuple[list[dict], int | None]:
    p = publication(store)
    if p is None:
        return [], None
    version = p["gold_version" if table == "account_facts" else "region_summary_version"]
    return store.read(f"gold/{table}", version).to_pylist(), p["gold_version"]


def facts(store: Store, account_id: str) -> dict | None:
    rows, version = published_rows(store)
    return next(({**r, "gold_version": version} for r in rows if r["account_id"] == account_id), None)
