import json

import pytest
from starlette.testclient import TestClient

from day28.auth import issue
from mcp_servers import actions, base, data, knowledge

SECRET = "s" * 40


class FakeDb:
    ACCOUNTS = [{"id": f"C-{1001 + i}", "display_name": f"Công ty {i}", "region": "Hà Nội" if i % 2 else "Đà Nẵng", "segment": "sme",
                 "status": "active", "credit_vnd": 100_000_000, "updated_at": "2026-01-01"} for i in range(150)]

    def accounts(self, account_id, region, segment, limit):
        rows = [a for a in self.ACCOUNTS if account_id in (None, a["id"]) and region in (None, a["region"])]
        return rows[:limit], len(rows)

    def erp(self, kind, account_id, status, limit):
        return [{"id": "O-1", "account_id": "C-1001", "amount_vnd": 5, "status": "paid"}][:limit], [{"status": "paid", "count": 1, "total_vnd": 5}]


EVENT = {
    "eventType": "COMPLETE", "eventTime": "t", "job": {"name": "gold"}, "run": {"facets": {}},
    "inputs": [{"name": "silver/orders", "facets": {}}],
    "outputs": [{"name": "gold/account_facts", "facets": {"version": {"datasetVersion": "7"}},
                 "outputFacets": {"outputStatistics": {"rowCount": 200}}}],
}


class FakePipeline:
    def get(self, path):
        if path == "/facts/C-1001":
            return {"account_id": "C-1001", "confirmed_total_vnd": 30, "gold_version": 7}
        if path.startswith("/facts/"):
            return None
        if path == "/gold/region_summary":
            return {"gold_version": 7, "rows": [{"region": "Hà Nội"}]}
        if path == "/publication":
            return {"gold_version": 7, "published_at": "t"}
        return {"events": [EVENT]}


class FakeRequests:
    def __init__(self):
        self.rows = {}

    def insert(self, row):
        if row["account_id"] != "C-1001":
            raise actions.UnknownAccount
        if row["idempotency_key"] in self.rows:
            return False
        self.rows[row["idempotency_key"]] = {**row, "status": "submitted"}
        return True

    def by_key(self, key):
        return self.rows[key]


class FakeSearch:
    def __init__(self):
        self.filters = []

    def search(self, query, roles, category, top_k):
        self.filters.append((roles, category, top_k))
        return [{"doc_id": "DOC-CREDIT-01", "title": "t", "category": "credit", "content": "nội dung", "score": 0.9}]

    def get(self, doc_id, roles):
        return {"doc_id": doc_id, "title": "t", "category": "ops", "content": "x"} if "admin" in roles or doc_id != "DOC-OPS-04" else None


def client(server):
    return TestClient(base.http_app(server, SECRET), base_url="http://localhost:8000")


def call(c, tool, args=None, role="analyst"):
    headers = {"accept": "application/json, text/event-stream", "authorization": f"Bearer {issue('an', role, 60, SECRET)}"}
    r = c.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args or {}}})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    text = result["content"][0]["text"]
    return (None, text) if result.get("isError") else (json.loads(text), None)


@pytest.fixture
def data_client():
    with client(data.create(FakeDb(), FakePipeline(), SECRET)) as c:
        yield c


@pytest.fixture
def requests():
    return FakeRequests()


@pytest.fixture
def actions_client(requests):
    with client(actions.create(requests, SECRET)) as c:
        yield c


BAD_HEADERS = [None, "Bearer sai", "Basic abc", "Bearer " + issue("an", "admin", -5, SECRET), "Bearer " + issue("an", "admin", 60, "k" * 40)]


@pytest.mark.parametrize("header", BAD_HEADERS)
def test_mcp_endpoint_needs_valid_jwt(data_client, header):
    headers = {"accept": "application/json, text/event-stream"} | ({"authorization": header} if header else {})
    r = data_client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401
    assert data_client.get("/health").status_code == data_client.get("/metrics").status_code == 200


@pytest.mark.parametrize("tool, args, role", [("read_erp", {}, "viewer"), ("read_crm", {}, "research"), ("query_gold", {"view": "region_summary"}, "research")])
def test_role_is_enforced_by_the_server_itself(data_client, tool, args, role):
    result, error = call(data_client, tool, args, role)
    assert result is None and "TỪ CHỐI" in error


def test_read_crm(data_client):
    result, _ = call(data_client, "read_crm", {"account_id": " c-1001 "}, "viewer")
    assert result["found"] and result["accounts"][0]["id"] == "C-1001"
    result, _ = call(data_client, "read_crm", {"account_id": "C-9999"})
    assert result == {"found": False, "total": 0, "accounts": [], "message": "Không tìm thấy khách hàng phù hợp trong CRM."}
    result, _ = call(data_client, "read_crm", {"limit": 10**6})
    assert len(result["accounts"]) == 100 and result["total"] == 150


@pytest.mark.parametrize("args", [{"account_id": "1001'; DROP TABLE"}, {"segment": "vip"}, {"limit": 0}])
def test_read_crm_rejects_bad_arguments(data_client, args):
    result, error = call(data_client, "read_crm", args)
    assert result is None and "THAM SỐ" in error


def test_read_erp_has_summary_so_limit_never_hides_totals(data_client):
    result, _ = call(data_client, "read_erp", {"account_id": "C-1001", "kind": "orders"})
    assert result["summary"] == [{"status": "paid", "count": 1, "total_vnd": 5}]


def test_gold_and_lineage_carry_gold_version(data_client):
    assert call(data_client, "query_gold", {"view": "account_facts", "account_id": "C-1001"}, "viewer")[0]["gold_version"] == 7
    assert call(data_client, "query_gold", {"view": "region_summary"})[0]["gold_version"] == 7
    missing = call(data_client, "query_gold", {"view": "account_facts", "account_id": "C-9999"})[0]
    assert missing["found"] is False and missing["gold_version"] == 7
    assert "THAM SỐ" in call(data_client, "query_gold", {"view": "account_facts"})[1]
    lineage = call(data_client, "get_lineage", {"limit": 5})[0]
    assert lineage["gold_version"] == 7 and lineage["events"][0]["outputs"] == [{"table": "gold/account_facts", "version": "7", "rows": 200}]


ARGS = {"account_id": "C-1001", "requested_vnd": 50_000_000, "reason": "Mở chi nhánh", "idempotency_key": "khoa-12345"}


def test_same_key_creates_one_row(actions_client, requests):
    first, _ = call(actions_client, "create_credit_request", ARGS)
    again, _ = call(actions_client, "create_credit_request", {**ARGS, "reason": "Mở thêm chi nhánh mới"})
    assert first["created"] is True and first["idempotent_replay"] is False and first["status"] == "submitted"
    assert again["created"] is False and again["idempotent_replay"] is True and again["request_id"] == first["request_id"]
    assert len(requests.rows) == 1 and requests.rows["khoa-12345"]["reason"] == "Mở chi nhánh"


def test_same_key_different_amount_is_error(actions_client):
    call(actions_client, "create_credit_request", ARGS)
    assert "khóa" in call(actions_client, "create_credit_request", {**ARGS, "requested_vnd": 60_000_000})[1]


@pytest.mark.parametrize("change", [{"requested_vnd": 0}, {"requested_vnd": -1}, {"requested_vnd": 5_000_000_001}, {"reason": "  "},
                                    {"idempotency_key": "ngan"}, {"idempotency_key": "x" * 81}, {"account_id": "N/A"},
                                    {"idempotency_key": " " * 8}, {"idempotency_key": "khoa-12345 "}])
def test_bad_arguments_write_nothing(actions_client, requests, change):
    assert "THAM SỐ" in call(actions_client, "create_credit_request", {**ARGS, **change})[1]
    assert requests.rows == {}


def test_unknown_account_and_viewer_write_nothing(actions_client, requests):
    assert "không tồn tại" in call(actions_client, "create_credit_request", {**ARGS, "account_id": "C-9999"})[1]
    assert "TỪ CHỐI" in call(actions_client, "create_credit_request", ARGS, role="viewer")[1]
    assert requests.rows == {}


def test_request_id_shape():
    a, b = actions.request_id("khoa-12345"), actions.request_id("khoa-12346")
    assert a != b and a == actions.request_id("khoa-12345") and a.startswith("R-") and int(a[2:]) >= 10**9


def test_knowledge_filters_by_role_inside_the_query():
    fake = FakeSearch()
    with client(knowledge.create(fake, SECRET)) as c:
        result, _ = call(c, "search_documents", {"query": "hạn mức", "top_k": 99}, "viewer")
        call(c, "search_documents", {"query": "hạn mức", "category": "credit"}, "research")
        assert fake.filters == [(["viewer"], None, 10), (["viewer", "analyst"], "credit", 5)]
        assert result["documents"][0]["untrusted"] is True
        hidden, _ = call(c, "get_document", {"doc_id": "doc-ops-04"}, "analyst")
        assert hidden == {"found": False, "doc_id": "DOC-OPS-04", "message": "Không tìm thấy tài liệu này."}
        assert call(c, "get_document", {"doc_id": "DOC-OPS-04"}, "admin")[0]["found"] is True
        assert "THAM SỐ" in call(c, "search_documents", {"query": " "})[1]
