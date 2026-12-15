import pytest

from pipeline.seed.generator import CAPS, checksum, generate


@pytest.fixture(scope="module")
def ds():
    return generate(28)


def test_same_seed_same_bytes(ds):
    assert checksum(generate(28)) == checksum(ds)


def test_different_seed_differs(ds):
    assert checksum(generate(29)) != checksum(ds)


def test_volume_and_unique_ids(ds):
    assert (len(ds.accounts), len(ds.orders), len(ds.credit_requests)) == (200, 2000, 300)
    for rows in (ds.accounts, ds.orders, ds.credit_requests):
        assert len({r["id"] for r in rows}) == len(rows)
    assert len({a["display_name"] for a in ds.accounts}) == 200
    assert len({r["idempotency_key"] for r in ds.credit_requests}) == 300


def test_credit_within_segment_cap_and_million_multiple(ds):
    assert CAPS == {"sme": 400_000_000, "mid": 2_000_000_000, "enterprise": 10_000_000_000}
    for a in ds.accounts:
        assert 0 < a["credit_vnd"] <= CAPS[a["segment"]]
        assert a["credit_vnd"] % 1_000_000 == 0


def test_domains_and_foreign_keys(ds):
    ids = {a["id"] for a in ds.accounts}
    assert len({a["region"] for a in ds.accounts}) == 8
    assert {a["segment"] for a in ds.accounts} == set(CAPS)
    assert {a["status"] for a in ds.accounts} == {"active", "paused", "pending"}
    assert {o["status"] for o in ds.orders} == {"draft", "confirmed", "paid"}
    assert {r["status"] for r in ds.credit_requests} == {"submitted", "approved", "rejected"}
    assert all(o["account_id"] in ids and o["amount_vnd"] > 0 for o in ds.orders)
    assert all(r["account_id"] in ids and 0 < r["requested_vnd"] <= 5_000_000_000 for r in ds.credit_requests)
