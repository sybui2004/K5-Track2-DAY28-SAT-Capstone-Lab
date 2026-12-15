import json
import pytest

from pipeline import progress
from pipeline.lineage import events
from pipeline.source import DataLoss, check_range, settled_ends
from pipeline.steps import bronze


def rows(store, table="bronze/cdc"):
    return store.read(table).to_pylist() if store.version(table) is not None else []


def test_first_run_then_replay_adds_no_rows(store, source):
    first = bronze.run(store, source, "r1")
    assert first["changed"] and first["rows"] == 7
    before = rows(store)
    assert bronze.run(store, source, "r2")["rows"] == 0
    assert rows(store) == before


@pytest.mark.parametrize("key, value", [
    (b'{"id": "X-1"}', b'{"op":"u","after":{"id":"X-1"},"source":{"ts_ms":1}}'),
    (b'{"id": "O-9"}', b'{"op":"u","after":{"id":"O-9"},"source":{"ts_ms":1}}'),   # đúng dạng nhưng sai topic
    (b'{"id": "C-9"}', b'{"op":"z","after":{"id":"C-9"},"source":{"ts_ms":1}}'),
    (b'{"id": "C-9"}', b'{"op":"u","after":{"id":"C-8"},"source":{"ts_ms":1}}'),
    (b'{"id": "C-9"}', b'{"op":"u","after":null,"source":{"ts_ms":1}}'),
    (b'khong phai json', b'{}'),
    (None, b'{"op":"u"}'),
])
def test_bad_envelope_goes_to_quarantine_once(store, source, key, value):
    source.raw("crm.accounts", key, value)
    r = bronze.run(store, source, "r1")
    assert (r["rows"], r["quarantined"]) == (7, 1)
    assert bronze.run(store, source, "r2")["quarantined"] == 0
    assert len(rows(store, "quarantine/cdc")) == 1


def test_tombstone_is_ignored(store, source):
    source.raw("crm.accounts", b'{"id": "C-1001"}', None)
    r = bronze.run(store, source, "r1")
    assert (r["rows"], r["quarantined"]) == (7, 0)


@pytest.mark.parametrize("crash_on", ["bronze/cdc", "quarantine/cdc", "progress"])
def test_crash_between_writes_loses_and_duplicates_nothing(store, source, monkeypatch, crash_on):
    source.raw("crm.accounts", b"hong", b"{}")
    source.account("C-1003")
    append, save = store.append, progress.save

    def broken_append(table, data):
        if table == crash_on:
            raise OSError("mất kết nối")
        return append(table, data)

    monkeypatch.setattr(store, "append", broken_append)
    if crash_on == "progress":
        monkeypatch.setattr(progress, "save", lambda *a: (_ for _ in ()).throw(OSError("mất kết nối")))
    with pytest.raises(OSError):
        bronze.run(store, source, "r1")
    monkeypatch.setattr(store, "append", append)
    monkeypatch.setattr(progress, "save", save)
    bronze.run(store, source, "r2")
    keys = [(r["topic"], r["offset_id"]) for r in rows(store)]
    assert len(keys) == len(set(keys)) == 8
    assert len(rows(store, "quarantine/cdc")) == 1


def test_gap_or_reset_in_offsets_fails_loudly():
    check_range("t", 10, low=0, high=12)
    check_range("t", 10, low=10, high=10)
    with pytest.raises(DataLoss):
        check_range("t", 10, low=50, high=60)
    with pytest.raises(DataLoss):
        check_range("t", 10, low=0, high=5)


def test_waits_for_topics_to_settle():
    # Đơn hàng tới trước khách của nó: phải chờ topic khách đứng yên rồi mới chốt.
    readings = iter([{"a": 0, "o": 1}, {"a": 1, "o": 1}, {"a": 1, "o": 1}, {"a": 1, "o": 1}, {"a": 1, "o": 1}])
    now = [0.0]
    ends = settled_ends(lambda: next(readings), quiet=1, limit=15, sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0])
    assert ends == {"a": 1, "o": 1}


def test_settling_is_bounded():
    n = iter(range(10_000))
    now = [0.0]
    settled_ends(lambda: {"a": next(n)}, quiet=2, limit=15, sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0])
    assert now[0] <= 16


def test_lineage_records_success_and_failure_but_not_idle_runs(store, source, monkeypatch):
    bronze.run(store, source, "r1")
    assert [e["eventType"] for e in events(store, 10)] == ["COMPLETE", "START"]
    assert events(store, 10)[0]["outputs"][0]["outputFacets"]["outputStatistics"]["rowCount"] == 7
    bronze.run(store, source, "r2")
    assert len(events(store, 10)) == 2
    monkeypatch.setattr(source, "read", lambda _: (_ for _ in ()).throw(DataLoss("mất offset")))
    with pytest.raises(DataLoss):
        bronze.run(store, source, "r3")
    assert events(store, 1)[0]["eventType"] == "FAIL"


def test_topic_not_created_yet_counts_as_empty():
    from confluent_kafka import KafkaError, KafkaException

    from pipeline.source import TOPICS, KafkaSource

    class Consumer:
        def get_watermark_offsets(self, tp, **_kw):
            if tp.topic == "vin.erp.credit_requests":
                raise KafkaException(KafkaError(KafkaError._UNKNOWN_PARTITION))
            return (0, 7)
    s = KafkaSource.__new__(KafkaSource)
    s.consumer = Consumer()
    assert s._ranges() == {t: (0, 0) if t == "vin.erp.credit_requests" else (0, 7) for t in TOPICS}


def test_order_ids_may_contain_letters():
    from pipeline.source import Event
    from pipeline.steps.bronze import parse
    body = {"op": "c", "after": {"id": "O-TEST-1"}, "source": {"ts_ms": 1}}
    assert parse(Event("vin.erp.orders", 0, b'{"id": "O-TEST-1"}', json.dumps(body).encode()))["key_id"] == "O-TEST-1"
