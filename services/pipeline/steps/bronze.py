"""Kafka -> bronze/cdc: chỉ nối thêm, mỗi sự kiện một dòng, chạy lại không trùng và không mất."""
import json
import re

import pyarrow as pa
import pyarrow.compute as pc

from .. import lineage, progress
from ..source import TOPICS, Event, EventSource
from ..store import Store

GROUP, TABLE, QUARANTINE = "cdc", "bronze/cdc", "quarantine/cdc"
SCHEMA = pa.schema([("topic", pa.string()), ("offset_id", pa.int64()), ("key_id", pa.string()), ("op", pa.string()),
                    ("after_json", pa.string()), ("source_ms", pa.int64())])
BAD_SCHEMA = pa.schema([("topic", pa.string()), ("offset_id", pa.int64()), ("reason", pa.string()), ("raw_key", pa.string()),
                        ("raw_value", pa.string()), ("run_id", pa.string())])


def parse(e: Event) -> dict:
    """Kiểm tra envelope Debezium. Ném ValueError kèm lý do nếu sai."""
    try:
        key = json.loads(e.key or b"null")
        body = json.loads(e.value)
        key_id = key["id"]
        op, after, source_ms = body["op"], body.get("after"), int(body["source"]["ts_ms"])
    except (ValueError, TypeError, KeyError, AttributeError) as err:
        raise ValueError(f"envelope hỏng: {type(err).__name__}") from err
    if not re.fullmatch(TOPICS[e.topic], str(key_id)):
        raise ValueError("khóa sai dạng cho topic này")
    if op not in ("c", "r", "u", "d"):
        raise ValueError(f"op lạ: {op}")
    if op != "d" and (not isinstance(after, dict) or after.get("id") != key_id):
        raise ValueError("after thiếu hoặc không khớp khóa")
    return {"topic": e.topic, "offset_id": e.offset, "key_id": key_id, "op": op, "source_ms": source_ms,
            "after_json": None if op == "d" else json.dumps(after, ensure_ascii=False)}


def _append_new(store: Store, table: str, rows: list[dict], schema: pa.Schema) -> int:
    """Nối các dòng có (topic, offset_id) chưa có trong bảng."""
    if rows and store.version(table) is not None:
        low = min(r["offset_id"] for r in rows)
        old = store.read(table)
        old = old.filter(pc.greater_equal(old["offset_id"], low)).select(["topic", "offset_id"]).to_pylist()
        seen = {(r["topic"], r["offset_id"]) for r in old}
        rows = [r for r in rows if (r["topic"], r["offset_id"]) not in seen]
    if rows:
        store.append(table, pa.Table.from_pylist(rows, schema))
    return len(rows)


def run(store: Store, source: EventSource, run_id: str) -> dict:
    with lineage.run(store, "bronze", run_id, lazy=True) as ln:
        state = progress.load(store, GROUP)
        events, next_offsets = source.read(state.next_offsets)
        good, bad = [], []
        for e in events:
            if e.value is None:  # tombstone
                continue
            try:
                good.append(parse(e))
            except ValueError as err:
                bad.append({"topic": e.topic, "offset_id": e.offset, "reason": str(err), "run_id": run_id,
                            "raw_key": (e.key or b"").decode("utf-8", "replace"),
                            "raw_value": e.value.decode("utf-8", "replace")[:4000]})
        rows = _append_new(store, TABLE, good, SCHEMA)
        quarantined = _append_new(store, QUARANTINE, bad, BAD_SCHEMA)
        if rows:
            ln.wrote(TABLE, rows, store.version(TABLE))
        if quarantined:
            ln.wrote(QUARANTINE, quarantined, store.version(QUARANTINE))
        # Offset chỉ tiến sau khi cả hai bảng đã ghi xong.
        if next_offsets != state.next_offsets:
            state.next_offsets = next_offsets
            progress.save(store, GROUP, state)
    return {"changed": progress.has_backlog(store, GROUP, TABLE), "rows": rows, "quarantined": quarantined}
