"""Sự kiện OpenLineage (RunEvent) cho mỗi bước, ghi thành JSON trong lineage/YYYYMMDD/."""
import itertools
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from .store import Store

NAMESPACE = "vin-day28"
_SCHEMA = "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent"
_counter = itertools.count()


class Run:
    def __init__(self, store: Store, step: str, run_id: str):
        self.store, self.step, self.airflow_run_id = store, step, run_id
        self.id = str(uuid.uuid4())
        self.inputs: list[dict] = []
        self.outputs: list[dict] = []
        self.started = datetime.now(timezone.utc)
        self.emitted_start = False

    def read(self, table: str, version: int | None = None) -> None:
        self.inputs.append(_dataset(table, version))

    def wrote(self, table: str, rows: int, version: int | None = None) -> None:
        self.outputs.append({**_dataset(table, version), "outputFacets": {"outputStatistics": {"rowCount": rows}}})

    def start(self) -> None:
        if not self.emitted_start:
            self.emitted_start = True
            self._emit("START", self.started)

    def finish(self, kind: str, error: str | None = None) -> None:
        self.start()
        self._emit(kind, datetime.now(timezone.utc), error)

    def _emit(self, kind: str, at: datetime, error: str | None = None) -> None:
        facets = {"airflow": {"run_id": self.airflow_run_id}}
        if error:
            facets["errorMessage"] = {"message": error[:500], "programmingLanguage": "python"}
        event = {
            "eventType": kind, "eventTime": at.isoformat(), "producer": NAMESPACE, "schemaURL": _SCHEMA,
            "run": {"runId": self.id, "facets": facets}, "job": {"namespace": NAMESPACE, "name": self.step},
            "inputs": self.inputs if kind != "START" else [], "outputs": self.outputs if kind != "START" else [],
        }
        order = f"{next(_counter) % 10**6:06d}"
        self.store.write_json(f"lineage/{at:%Y%m%d}/{at:%H%M%S%f}-{order}-{self.step}-{kind}.json", event)


def _dataset(table: str, version: int | None) -> dict:
    facets = {} if version is None else {"version": {"datasetVersion": str(version)}}
    return {"namespace": "s3://lake", "name": table, "facets": facets}


@contextmanager
def run(store: Store, step: str, run_id: str, lazy: bool = False):
    """`lazy`: lượt không có việc gì thì không ghi sự kiện, để nhịp mỗi phút không làm loãng lineage."""
    r = Run(store, step, run_id)
    if not lazy:
        r.start()
    try:
        yield r
    except Exception as e:
        r.finish("FAIL", f"{type(e).__name__}: {e}")
        raise
    if not lazy or r.outputs:
        r.finish("COMPLETE")


def events(store: Store, limit: int) -> list[dict]:
    """Các sự kiện mới nhất, mới nhất đứng đầu."""
    found: list[str] = []
    for day in store.list_dirs("lineage"):
        found += store.list_json(day)
        if len(found) >= limit:
            break
    return [store.read_json(p) for p in found[:limit]]
