import json

import pytest

from pipeline.source import Event, TOPICS
from pipeline.store import Store


def envelope(row_id, op="u", after=None, ms=1_000):
    key = json.dumps({"id": row_id}).encode()
    body = {"op": op, "after": None if op == "d" else {"id": row_id, **(after or {})}, "source": {"ts_ms": ms}}
    return key, json.dumps(body).encode()


class FakeSource:
    """Kafka giả: mỗi topic là một danh sách (key, value)."""

    def __init__(self):
        self.log = {t: [] for t in TOPICS}

    def put(self, table, row_id, op="u", **after):
        self.log[f"vin.{table}"].append(envelope(row_id, op, after))

    def raw(self, table, key, value):
        self.log[f"vin.{table}"].append((key, value))

    def read(self, next_offsets):
        events = [Event(t, i, k, v) for t, log in self.log.items() for i, (k, v) in enumerate(log) if i >= next_offsets.get(t, 0)]
        return events, {t: len(log) for t, log in self.log.items()}

    def account(self, row_id, credit=100_000_000, segment="sme", status="active", region="Hà Nội", name=None, op="u"):
        self.put("crm.accounts", row_id, op, display_name=name or f"Công ty {row_id}", region=region, segment=segment,
                 status=status, credit_vnd=credit, updated_at="2026-01-01T00:00:00Z")

    def order(self, row_id, account, amount=10_000_000, status="confirmed"):
        self.put("erp.orders", row_id, account_id=account, amount_vnd=amount, status=status, updated_at="2026-01-01T00:00:00Z")

    def request(self, row_id, account, amount=10_000_000, status="submitted"):
        self.put("erp.credit_requests", row_id, account_id=account, requested_vnd=amount, reason="mở rộng", status=status,
                 idempotency_key=f"khoa-{row_id}", updated_at="2026-01-01T00:00:00Z")


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path / "lake"))


@pytest.fixture
def source():
    s = FakeSource()
    s.account("C-1001")
    s.account("C-1002", credit=1_500_000_000, segment="mid", region="Đà Nẵng")
    s.order("O-1", "C-1001", 10_000_000, "confirmed")
    s.order("O-2", "C-1001", 20_000_000, "paid")
    s.order("O-3", "C-1001", 40_000_000, "draft")
    s.request("R-1", "C-1001")
    s.request("R-2", "C-1001", status="approved")
    return s


class FakeSink:
    def __init__(self):
        self.rows, self.calls = {}, 0

    def replace(self, rows, gold_version):
        self.calls += 1
        self.rows = {r["account_id"]: {**r, "gold_version": gold_version} for r in rows}


@pytest.fixture
def sink():
    return FakeSink()
