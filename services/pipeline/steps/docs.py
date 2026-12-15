"""Tài liệu chính sách: thư mục JSON -> bronze/documents -> silver/documents -> Qdrant."""
import hashlib
import json
import logging
from pathlib import Path
from typing import Callable, Protocol

import pyarrow as pa

from .. import lineage, progress
from ..store import Store
from .gold import NotApproved

log = logging.getLogger("pipeline")
GROUP, TABLE, STATE = "docs", "bronze/documents", "manifests/silver-docs.json"
FILES = "manifests/docs-files.json"  # tên file -> mã tài liệu ở lần đọc được gần nhất
FIELDS = ["title", "category", "min_role", "content"]
DIMENSIONS, BATCH = 384, 16
SCHEMA = pa.schema([("seq", pa.int64()), ("doc_id", pa.string()), ("op", pa.string()), ("revision", pa.string()), ("doc_json", pa.string())])


class VectorIndex(Protocol):
    def revisions(self) -> dict[str, str]: ...
    def upsert(self, items: list[tuple[dict, list[float]]]) -> None: ...
    def delete(self, doc_ids: list[str]) -> None: ...


def _latest(store: Store) -> dict[str, dict]:
    """Sự kiện mới nhất của từng tài liệu."""
    if store.version(TABLE) is None:
        return {}
    return {r["doc_id"]: r for r in sorted(store.read(TABLE).to_pylist(), key=lambda r: r["seq"])}


def _load(folder: Path) -> tuple[dict[str, tuple[str, str]], dict[str, str], list[dict]]:
    """Đọc cả thư mục. File không đọc được bị để riêng, không chặn các file còn lại."""
    current, files, bad = {}, {}, []
    for path in sorted(Path(folder).glob("*.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8-sig"))
            doc_id = doc["id"]
            if not isinstance(doc_id, str) or not doc_id:
                raise ValueError("id phải là chuỗi khác rỗng")
            if doc_id in current:
                raise ValueError(f"mã {doc_id} đã có ở một file khác")
        except (ValueError, KeyError, TypeError) as e:
            bad.append({"file": path.name, "reason": f"{type(e).__name__}: {e}"})
            continue
        raw = json.dumps(doc, ensure_ascii=False, sort_keys=True)
        current[doc_id] = (hashlib.sha256(raw.encode()).hexdigest()[:16], raw)
        files[path.name] = doc_id
    return current, files, bad


def bronze(store: Store, folder: Path, run_id: str) -> dict:
    with lineage.run(store, "docs_bronze", run_id, lazy=True) as ln:
        current, files, bad = _load(folder)
        if bad:
            log.warning("tài liệu bị để riêng: %s", bad)
            store.write_json("quarantine/documents-latest.json", {"run_id": run_id, "files": bad})
        # File hỏng không có nghĩa là tài liệu đã bị xóa. Mã nằm trong file nên phải nhớ từ lần đọc được trước đó.
        known = store.read_json(FILES, {})
        files |= {b["file"]: known.get(b["file"], Path(b["file"]).stem) for b in bad}
        unreadable = {files[b["file"]] for b in bad}
        if files != known:
            store.write_json(FILES, files)  # ghi trước Bronze: chết giữa chừng vẫn không quên mã
        latest = _latest(store)
        seq = max((r["seq"] for r in latest.values()), default=0)
        rows = []
        # So với sự kiện MỚI NHẤT chứ không với mọi revision từng thấy: nội dung đổi A -> B -> A vẫn phải nhận.
        for doc_id, (revision, raw) in current.items():
            old = latest.get(doc_id)
            if old is None or old["op"] == "d" or old["revision"] != revision:
                rows.append({"doc_id": doc_id, "op": "u", "revision": revision, "doc_json": raw})
        rows += [{"doc_id": d, "op": "d", "revision": "", "doc_json": None} for d, r in latest.items() if r["op"] != "d" and d not in current and d not in unreadable]
        if rows:
            version = store.append(TABLE, pa.Table.from_pylist([{"seq": seq + i, **r} for i, r in enumerate(rows, 1)], SCHEMA))
            ln.wrote(TABLE, len(rows), version)
    return {"changed": progress.has_backlog(store, GROUP, TABLE), "rows": len(rows), "quarantined_files": bad}


def silver(store: Store, run_id: str) -> dict:
    with lineage.run(store, "docs_silver", run_id) as ln:
        bronze_version = store.version(TABLE)
        ln.read(TABLE, bronze_version)
        rows = []
        for r in _latest(store).values():
            if r["op"] != "d":
                doc = json.loads(r["doc_json"])
                fields = {f: doc.get(f) if isinstance(doc.get(f), str) else None for f in FIELDS}
                rows.append({"doc_id": r["doc_id"], **fields, "revision": r["revision"]})
        data = pa.Table.from_pylist(rows, pa.schema([(c, pa.string()) for c in ["doc_id", *FIELDS, "revision"]]))
        version, changed = store.overwrite_if_changed("silver/documents", data)
        ln.wrote("silver/documents", len(rows), version)
        store.write_json(STATE, {"bronze_version": bronze_version, "silver_versions": {"documents": version}})
    return {"changed": changed, "rows": len(rows)}


def embed(store: Store, index: VectorIndex, embedder: Callable[[list[str]], list[list[float]]], run_id: str) -> dict:
    with lineage.run(store, "docs_embed", run_id) as ln:
        verdict, state = store.read_json("contracts/latest-docs.json"), store.read_json(STATE)
        if not verdict or not verdict["ok"] or verdict["silver_versions"] != state["silver_versions"]:
            raise NotApproved("Silver tài liệu chưa qua hợp đồng dữ liệu")
        version = state["silver_versions"]["documents"]
        ln.read("silver/documents", version)
        docs = {r["doc_id"]: r for r in store.read("silver/documents", version).to_pylist()}
        indexed = index.revisions()
        todo = [d for d in docs.values() if indexed.get(d["doc_id"]) != d["revision"]]
        for i in range(0, len(todo), BATCH):
            batch = todo[i:i + BATCH]
            vectors = embedder([f"{d['title']}\n{d['content']}" for d in batch])
            if len(vectors) != len(batch) or any(len(v) != DIMENSIONS for v in vectors):
                raise ValueError(f"dịch vụ embed phải trả {len(batch)} vector {DIMENSIONS} chiều")
            index.upsert(list(zip(batch, vectors)))
        removed = [d for d in indexed if d not in docs]
        if removed:
            index.delete(removed)
        ln.wrote("qdrant/docs", len(todo))
        progress.settle(store, GROUP, state["bronze_version"])
    return {"changed": bool(todo or removed), "embedded": len(todo), "removed": len(removed)}
