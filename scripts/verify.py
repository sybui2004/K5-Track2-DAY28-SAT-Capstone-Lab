"""Kiểm từng chặng trên hệ đang chạy: python -m scripts.verify cp1 [cp2 ...]. Ghi bằng chứng vào evidence/."""
import base64
import datetime as dt
import json
import re
import sys
import time
import traceback
import urllib.parse

from scripts.init_env import parse
from scripts.stack import ENV, LOCAL, ROOT, compose, http, mcp, mint_jwt, scalar, sql

from tests.acceptance.truth import clean_credit_requests, credit_request_key, has_amount

LITELLM = "http://127.0.0.1:28108"
QDRANT = "http://127.0.0.1:28107"
CHECKS: dict[str, list] = {}
EVIDENCE = {"cp1": "cp1-core", "cp2": "cp2-cdc", "cp3": "cp3-lakehouse", "cp4": "cp4-gateway", "cp5": "cp5-agent", "cp6": "cp6-observability"}


def check(cp: str, title: str):
    def add(fn):
        CHECKS.setdefault(cp, []).append((title, fn))
        return fn
    return add


def expect(condition, detail="") -> None:
    if not condition:
        raise AssertionError(detail or "điều kiện không đúng")


def eventually(fn, timeout: float, every: float = 2):
    """Gọi fn tới khi trả giá trị đúng; hết giờ thì báo giá trị cuối."""
    deadline = time.monotonic() + timeout
    while True:
        value = fn()
        if value:
            return value
        if time.monotonic() > deadline:
            raise AssertionError(f"quá {timeout:.0f} giây mà chưa đạt (giá trị cuối: {value!r})")
        time.sleep(every)


# ------------------------------------------------------------------ CP1
@check("cp1", "Postgres sẵn sàng, wal_level=logical, có extension vector")
def _():
    expect(scalar("SHOW wal_level") == "logical")
    expect(scalar("SELECT count(*) FROM pg_extension WHERE extname='vector'") == "1")


@check("cp1", "Đủ 5 database và 7 vai trò")
def _():
    dbs = {r[0] for r in sql("SELECT datname FROM pg_database")}
    expect({"capstone", "airflow", "litellm", "langfuse", "agent"} <= dbs, dbs)
    roles = {r[0] for r in sql("SELECT rolname FROM pg_roles WHERE rolcanlogin AND NOT rolsuper")}
    expect(roles == {"cdc", "ingest", "agent_app", "airflow", "litellm", "langfuse", "agent_state"}, roles)


@check("cp1", "agent_app chỉ đọc, và chỉ INSERT được erp.credit_requests")
def _():
    rows = sql("SELECT table_schema||'.'||table_name, privilege_type FROM information_schema.role_table_grants "
               "WHERE grantee='agent_app' AND privilege_type <> 'SELECT'")
    expect(rows == [["erp.credit_requests", "INSERT"]], rows)


@check("cp1", "Qdrant từ chối khi thiếu api-key, nhận khi có")
def _():
    expect(http("GET", f"{QDRANT}/collections")[0] == 401)
    expect(http("GET", f"{QDRANT}/collections", headers={"api-key": ENV["QDRANT_API_KEY"]})[0] == 200)


@check("cp1", "MinIO có 3 bucket")
def _():
    out = compose("exec", "-T", "minio", "sh", "-c",
                  'mc alias set me http://127.0.0.1:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null && mc ls me')
    expect(all(f"{b}/" in out for b in ("lake", "artifacts", "langfuse")), out)


@check("cp1", "LiteLLM: liveliness OK, khóa sai bị từ chối 401")
def _():
    expect(http("GET", f"{LITELLM}/health/liveliness")[0] == 200)
    body = {"model": "llm", "messages": [{"role": "user", "content": "hi"}]}
    expect(http("POST", f"{LITELLM}/v1/chat/completions", body, token="sk-sai")[0] == 401)


@check("cp1", "Chat qua alias llm trả lời được")
def _():
    marker = f"day28-{time.time_ns()}"
    body = {"model": "llm", "max_tokens": 128, "messages": [{"role": "user", "content": f"Lặp lại nguyên văn mã sau: {marker}"}]}
    status, r = http("POST", f"{LITELLM}/v1/chat/completions", body, token=ENV["LITELLM_KEY_AGENT"], timeout=90)
    expect(status == 200, str(r)[:300])
    text = r["choices"][0]["message"]["content"]
    expect(isinstance(text, str) and marker in text, text)
    print("    ->", text.strip()[:100])


@check("cp1", "embed trả vector 384 chiều; khóa pipeline không gọi được llm")
def _():
    key = ENV["LITELLM_KEY_PIPELINE"]
    status, r = http("POST", f"{LITELLM}/v1/embeddings", {"model": "embed", "input": ["hạn mức tín dụng", "đơn hàng"]}, token=key)
    expect(status == 200, str(r)[:300])
    expect([len(d["embedding"]) for d in r["data"]] == [384, 384])
    status, _r = http("POST", f"{LITELLM}/v1/chat/completions", {"model": "llm", "messages": [{"role": "user", "content": "hi"}]}, token=key)
    expect(status in (401, 403), status)


@check("cp1", "LiteLLM xuất metrics và ghi nhận hoạt động của khóa agent")
def _():
    expect("litellm_" in http("GET", f"{LITELLM}/metrics/")[1])

    def usage():
        status, r = http("GET", f"{LITELLM}/key/info?key={ENV['LITELLM_KEY_AGENT']}", token=ENV["LITELLM_MASTER_KEY"])
        if status != 200:
            return None
        spend = r["info"]["spend"]
        if not LOCAL:
            return f"đã chi {spend} USD" if spend > 0 else None
        _, metrics = http("GET", f"{LITELLM}/metrics/")
        output_tokens = sum(float(line.rsplit(" ", 1)[1]) for line in str(metrics).splitlines()
                            if line.startswith("litellm_output_tokens_metric_total{"))
        if output_tokens > 0 and isinstance(spend, (int, float)):
            return f"đã xuất metric token sau lượt chat cục bộ; spend của khóa: {spend} USD"

    print("    ->", eventually(usage, 120, 5))


@check("cp1", "vllm-embedding chỉ LiteLLM nhìn thấy, không ra được Internet")
def _():
    out = compose("exec", "-T", "postgres", "sh", "-c", "getent hosts vllm-embedding || echo khong-thay")
    expect(out == "khong-thay", out)
    out = compose("exec", "-T", "vllm-embedding", "python3", "-c",
                  "import socket\ntry:\n socket.create_connection(('1.1.1.1',443),3); print('ra-duoc')\nexcept OSError: print('bi-chan')")
    expect(out == "bi-chan", out)


# ------------------------------------------------------------------ CP2
CONNECT = "http://127.0.0.1:28115/connectors/day28-postgres"
TOPICS = {"vin.crm.accounts": "crm.accounts", "vin.erp.orders": "erp.orders", "vin.erp.credit_requests": "erp.credit_requests"}


def kafka_end(topic: str) -> int:
    out = compose("exec", "-T", "kafka", "/opt/kafka/bin/kafka-get-offsets.sh", "--bootstrap-server", "localhost:9092", "--topic", topic)
    lines = out.splitlines()
    expect(len(lines) == 1, f"{topic} phải có đúng 1 partition: {lines}")
    return int(lines[0].rsplit(":", 1)[1])


def kafka_read(topic: str, start: int, count: int) -> list[dict]:
    out = compose("exec", "-T", "kafka", "/opt/kafka/bin/kafka-console-consumer.sh", "--bootstrap-server", "localhost:9092",
                  "--topic", topic, "--partition", "0", "--offset", str(start), "--max-messages", str(count), "--timeout-ms", "15000")
    return [json.loads(l) for l in out.splitlines() if l.startswith("{")]


@check("cp2", "Seed xác định: sinh 2 lần cùng checksum; dữ liệu trong Postgres đúng bằng dữ liệu sinh ra")
def _():
    counts = [int(scalar(f"SELECT count(*) FROM {t}")) for t in TOPICS.values()]
    expect(counts[0] >= 200 and counts[1] >= 2000 and counts[2] >= 300, counts)
    a, b = (compose("run", "--rm", "-T", "seed").splitlines()[-1] for _ in range(2))
    expect(a == b and "sha256=" in a, (a, b))
    expect(counts == [int(scalar(f"SELECT count(*) FROM {t}")) for t in TOPICS.values()])
    code = ("import os, psycopg; from pipeline.seed.generator import generate; d = generate(28); c = psycopg.connect(os.environ['SEED_DSN']); "
            "db = {r[0]: r[1:] for r in c.execute('SELECT id, display_name, segment, credit_vnd FROM crm.accounts')}; "
            "o = {r[0]: r[1:] for r in c.execute('SELECT id, account_id, amount_vnd, status FROM erp.orders')}; "
            "print(sum(db.get(a['id']) != (a['display_name'], a['segment'], a['credit_vnd']) for a in d.accounts), "
            "sum(o.get(x['id']) != (x['account_id'], x['amount_vnd'], x['status']) for x in d.orders))")
    seed = re.search(r"seed=(\d+)", a).group(1)
    differs = compose("run", "--rm", "-T", "seed", "python", "-c", code.replace("generate(28)", f"generate({seed})")).splitlines()[-1]
    print("    ->", counts, a, "| số khách, đơn khác bản sinh:", differs)
    expect(differs == "0 0" or scalar("SELECT count(*) FROM crm.accounts") != str(counts[0]), differs)


@check("cp2", "Connector và task RUNNING")
def _():
    status, r = http("GET", f"{CONNECT}/status")
    expect(status == 200 and r["connector"]["state"] == "RUNNING" and [t["state"] for t in r["tasks"]] == ["RUNNING"], r)


@check("cp2", "REST API của Connect không lộ mật khẩu CDC")
def _():
    status, r = http("GET", f"{CONNECT}/config")
    expect(status == 200 and ENV["CDC_PASSWORD"] not in json.dumps(r) and r["database.password"].startswith("${env:"))


@check("cp2", "Ba topic có ít nhất số sự kiện bằng số dòng nguồn (snapshot đủ)")
def _():
    for topic, table in TOPICS.items():
        rows, end = int(scalar(f"SELECT count(*) FROM {table}")), kafka_end(topic)
        expect(end >= rows, f"{topic}: {end} sự kiện, nguồn có {rows} dòng")
        print(f"    -> {topic}: {end} sự kiện, nguồn {rows} dòng")


@check("cp2", "Sửa credit_vnd một khách -> sự kiện op=u trong 10 giây")
def _():
    acc, old = sql("SELECT id, credit_vnd FROM crm.accounts WHERE credit_vnd > 20000000 ORDER BY random() LIMIT 1")[0]
    start = kafka_end("vin.crm.accounts")
    sql(f"UPDATE crm.accounts SET credit_vnd = credit_vnd - 1000000 WHERE id = '{acc}'")
    try:
        eventually(lambda: kafka_end("vin.crm.accounts") > start, 10, 1)
        event = kafka_read("vin.crm.accounts", start, 1)[0]
        expect(event["op"] == "u" and event["after"]["id"] == acc and event["after"]["credit_vnd"] == int(old) - 1_000_000, event)
        print("    ->", acc, old, "->", event["after"]["credit_vnd"])
    finally:
        sql(f"UPDATE crm.accounts SET credit_vnd = {old} WHERE id = '{acc}'")


@check("cp2", "Replication slot vẫn tiến khi nguồn nhàn rỗi")
def _():
    def lsn():
        return scalar("SELECT confirmed_flush_lsn FROM pg_replication_slots WHERE slot_name='day28_slot'")
    first = lsn()
    eventually(lambda: lsn() != first, 90, 5)


# ------------------------------------------------------------------ CP3
PIPELINE, AIRFLOW = "http://127.0.0.1:28116", "http://127.0.0.1:28102/api/v1"
CAPS = {"sme": 400_000_000, "mid": 2_000_000_000, "enterprise": 10_000_000_000}


def pipeline(method: str, path: str, body=None):
    return http(method, PIPELINE + path, body, token=ENV["PIPELINE_TOKEN"], timeout=120)


def airflow(method: str, path: str, body=None):
    basic = base64.b64encode(f"admin:{ENV['AIRFLOW_ADMIN_PASSWORD']}".encode()).decode()
    return http(method, AIRFLOW + path, body, headers={"authorization": f"Basic {basic}"})


def gold_version() -> int:
    return pipeline("GET", "/publication")[1]["gold_version"]


def fact(account: str):
    status, body = pipeline("GET", f"/facts/{account}")
    return body if status == 200 else None


def pick_account() -> list[str]:
    return sql("SELECT id, credit_vnd, segment FROM crm.accounts WHERE credit_vnd >= 40000000 ORDER BY random() LIMIT 1")[0]


def gold_matches_source() -> bool:
    """Gold đã công bố khớp Postgres: số khách, tổng hạn mức, tổng doanh thu xác nhận."""
    source = sql("SELECT (SELECT count(*) FROM crm.accounts), (SELECT sum(credit_vnd) FROM crm.accounts), "
                 "(SELECT coalesce(sum(amount_vnd), 0) FROM erp.orders WHERE status IN ('confirmed','paid'))")[0]
    serving = sql("SELECT count(*), coalesce(sum(credit_vnd), 0), coalesce(sum(confirmed_total_vnd), 0) FROM serving.account_features")[0]
    return source == serving


def qdrant_count() -> int:
    status, r = http("POST", f"{QDRANT}/collections/docs/points/count", {"exact": True}, headers={"api-key": ENV["QDRANT_API_KEY"]})
    return r["result"]["count"] if status == 200 else 0


def contract_runs(since: dt.datetime) -> dict[str, str]:
    """Trạng thái các task của lượt cdc_lakehouse gần nhất có contract_check failed kể từ `since`."""
    _, r = airflow("GET", "/dags/cdc_lakehouse/dagRuns?order_by=-start_date&limit=10")
    for run in r["dag_runs"]:
        if run["start_date"] and dt.datetime.fromisoformat(run["start_date"]) >= since:
            _, t = airflow("GET", f"/dags/cdc_lakehouse/dagRuns/{urllib.parse.quote(run['dag_run_id'])}/taskInstances")
            states = {i["task_id"]: i["state"] for i in t["task_instances"]}
            if states.get("contract_check") == "failed" and states.get("publish") == "upstream_failed":
                return {**states, "run": run["dag_run_id"], "tries": str(next(i["try_number"] for i in t["task_instances"] if i["task_id"] == "contract_check"))}
    return {}


@check("cp3", "Gold đã công bố khớp nguồn; /facts khớp SQL cho 5 khách ngẫu nhiên")
def _():
    eventually(gold_matches_source, 240, 5)
    for acc, credit, n, total, open_requests in sql("""
            SELECT a.id, a.credit_vnd, count(o.id), coalesce(sum(o.amount_vnd), 0),
                   (SELECT count(*) FROM erp.credit_requests r WHERE r.account_id = a.id AND r.status = 'submitted')
            FROM crm.accounts a LEFT JOIN erp.orders o ON o.account_id = a.id AND o.status IN ('confirmed','paid')
            GROUP BY a.id ORDER BY random() LIMIT 5"""):
        f = fact(acc)
        expect([f["credit_vnd"], f["confirmed_orders"], f["confirmed_total_vnd"], f["open_requests"]] == [int(x) for x in (credit, n, total, open_requests)], f)
    print("    -> gold_version", gold_version())


def restore_credit(acc: str, credit: str) -> None:
    sql(f"UPDATE crm.accounts SET credit_vnd = {int(credit)} WHERE id = '{acc}'")
    eventually(lambda: (fact(acc) or {}).get("credit_vnd") == int(credit) and gold_matches_source(), 180)


@check("cp3", "1. Sửa hạn mức -> gold_version tăng và /facts đổi trong 120 giây")
def _():
    acc, credit, _seg = pick_account()
    before, new = gold_version(), int(credit) - 10_000_000
    start = time.monotonic()
    try:
        sql(f"UPDATE crm.accounts SET credit_vnd = {new} WHERE id = '{acc}'")
        eventually(lambda: (fact(acc) or {}).get("credit_vnd") == new, 120)
        expect(gold_version() > before)
        print(f"    -> {acc}: {credit} -> {new}, gold_version {before} -> {gold_version()}, sau {time.monotonic() - start:.0f} giây")
    finally:
        restore_credit(acc, credit)


@check("cp3", "2. Vượt trần -> contract chặn, Gold giữ nguyên, có quarantine; sửa lại -> công bố")
def _():
    acc, credit, segment = pick_account()
    before, since = gold_version(), dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=5)
    try:
        sql(f"UPDATE crm.accounts SET credit_vnd = {CAPS[segment] + 1_000_000} WHERE id = '{acc}'")
        states = eventually(lambda: contract_runs(since), 180, 5)
        expect(states["silver_to_gold"] == "upstream_failed" and states["tries"] == "1", states)
        expect(gold_version() == before and fact(acc)["credit_vnd"] == int(credit))
        status, r = pipeline("POST", "/steps/gold", {"airflow_run_id": "verify-bypass"})
        expect(status == 409, (status, r))
        print("    ->", acc, states)
        out = compose("exec", "-T", "minio", "sh", "-c", 'mc alias set me http://127.0.0.1:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null '
                      "&& mc ls --recursive me/lake/contracts/quarantine/cdc | tail -1")
        expect(".json" in out, "không thấy báo cáo quarantine")
        # Gold bỏ qua bản trùng, nên cần một giá trị hợp lệ khác để kiểm tra công bố.
        repaired = int(credit) - 5_000_000
        sql(f"UPDATE crm.accounts SET credit_vnd = {repaired} WHERE id = '{acc}'")
        eventually(lambda: fact(acc)["credit_vnd"] == repaired, 180)
        expect(gold_version() > before)
        print(f"    -> sửa lại: gold_version {before} -> {gold_version()}")
    finally:
        restore_credit(acc, credit)


@check("cp3", "3. Thêm khách kèm đơn rồi xóa -> biến mất khỏi Gold và serving")
def _():
    acc = f"C-{int(scalar('SELECT max(substr(id, 3)::bigint) FROM crm.accounts')) + 1}"
    order = int(scalar("SELECT max(substr(id, 3)::bigint) FROM erp.orders"))
    docs = qdrant_count()
    sql(f"""BEGIN;
        INSERT INTO crm.accounts (id, display_name, region, segment, status, credit_vnd) VALUES ('{acc}', 'Công ty Kiểm Thử', 'Đà Nẵng', 'sme', 'active', 50000000);
        INSERT INTO erp.orders (id, account_id, amount_vnd, status) VALUES ('O-{order + 1}', '{acc}', 3000000, 'confirmed'), ('O-{order + 2}', '{acc}', 4000000, 'paid');
        COMMIT;""")
    try:
        eventually(lambda: fact(acc), 150)
        expect(fact(acc)["confirmed_total_vnd"] == 7_000_000, fact(acc))
    finally:
        sql(f"DELETE FROM crm.accounts WHERE id = '{acc}'")
    eventually(lambda: fact(acc) is None, 150)
    expect(scalar(f"SELECT count(*) FROM serving.account_features WHERE account_id = '{acc}'") == "0")
    expect(qdrant_count() == docs)


@check("cp3", "4. Chạy lại bronze 2 lần -> số dòng không đổi")
def _():
    eventually(lambda: pipeline("POST", "/steps/bronze", {"airflow_run_id": "verify-replay"})[1].get("rows") == 0, 60)
    before = pipeline("GET", "/tables")[1]["bronze/cdc"]
    for _i in range(2):
        pipeline("POST", "/steps/bronze", {"airflow_run_id": "verify-replay"})
    expect(pipeline("GET", "/tables")[1]["bronze/cdc"] == before)
    print("    ->", before)


@check("cp3", "5. Tài liệu đủ trong Qdrant; tìm 'Ai được phê duyệt hạn mức tín dụng?' ra tài liệu tín dụng")
def _():
    expected = len(list((ROOT / "data" / "documents").glob("*.json")))
    eventually(lambda: qdrant_count() == expected, 120, 5)
    _, r = http("POST", f"{LITELLM}/v1/embeddings", {"model": "embed", "input": ["Ai được phê duyệt hạn mức tín dụng?"]}, token=ENV["LITELLM_KEY_KNOWLEDGE"])
    _, r = http("POST", f"{QDRANT}/collections/docs/points/query", {"query": r["data"][0]["embedding"], "limit": 4, "with_payload": True},
                headers={"api-key": ENV["QDRANT_API_KEY"]})
    hits = [(p["payload"]["doc_id"], p["payload"]["category"], round(p["score"], 3)) for p in r["result"]["points"]]
    expect(hits[0][1] == "credit" and "DOC-CREDIT-03" in [h[0] for h in hits], hits)
    print("    ->", hits)


@check("cp3", "Lineage có START/COMPLETE kèm rowCount và có FAIL của contract")
def _():
    events = pipeline("GET", "/lineage/events?limit=200")[1]["events"]
    kinds = {(e["job"]["name"], e["eventType"]) for e in events}
    expect({("gold", "START"), ("gold", "COMPLETE"), ("contract", "FAIL")} <= kinds, kinds)
    expect(all("rowCount" in o["outputFacets"]["outputStatistics"] for e in events for o in e["outputs"]))


# ------------------------------------------------------------------ CP4
MCP_PORTS = {"data": 28112, "knowledge": 28113, "actions": 28114}
TOOLS = {"data": {"describe_dataset", "read_crm", "read_erp", "query_gold", "get_lineage"},
         "knowledge": {"search_documents", "get_document"}, "actions": {"create_credit_request"}}


def direct(server: str, method: str, params=None, role: str = "analyst", token: str | None = None):
    return mcp(f"http://127.0.0.1:{MCP_PORTS[server]}/mcp", method, params, {"authorization": f"Bearer {token or mint_jwt(role)}"})


def gateway(method: str, params=None, role: str = "analyst", key: str = "LITELLM_KEY_AGENT"):
    jwt = f"Bearer {mint_jwt(role)}"
    return mcp(f"{LITELLM}/mcp", method, params, {"x-litellm-api-key": f"Bearer {ENV[key]}",
                                                  **{f"x-mcp-mcp_{s}-authorization": jwt for s in MCP_PORTS}})


def text_of(result) -> str:
    return result["content"][0]["text"]


@check("cp4", "Ba MCP server: đủ 8 công cụ; thiếu hoặc sai JWT -> 401")
def _():
    for server, port in MCP_PORTS.items():
        status, r = direct(server, "tools/list")
        expect(status == 200 and {t["name"] for t in r["tools"]} == TOOLS[server], r)
        expect(all(len(t["description"]) > 80 for t in r["tools"]))
        expect(mcp(f"http://127.0.0.1:{port}/mcp", "tools/list")[0] == 401)
        expect(direct(server, "tools/list", token=mint_jwt("admin", secret="sai" * 12))[0] == 401)


@check("cp4", "LiteLLM /mcp gộp đủ 8 công cụ, có tiền tố tên server")
def _():
    status, r = gateway("tools/list")
    expect(status == 200, r)
    names = {t["name"] for t in r["tools"]}
    expect(names == {f"mcp_{s}-{t}" for s, ts in TOOLS.items() for t in ts}, names)


@check("cp4", "Khóa research-agent chỉ thấy mcp_knowledge")
def _():
    status, r = gateway("tools/list", role="research", key="LITELLM_KEY_RESEARCH")
    expect(status == 200 and {t["name"] for t in r["tools"]} == {"mcp_knowledge-search_documents", "mcp_knowledge-get_document"}, r)


@check("cp4", "viewer gọi read_erp bị MCP server từ chối, cả gọi thẳng lẫn qua LiteLLM; analyst được")
def _():
    args = {"kind": "orders", "limit": 1}
    expect("TỪ CHỐI" in text_of(direct("data", "tools/call", {"name": "read_erp", "arguments": args}, role="viewer")[1]))
    denied = gateway("tools/call", {"name": "mcp_data-read_erp", "arguments": args}, role="viewer")[1]
    expect("TỪ CHỐI" in str(denied), denied)
    allowed = gateway("tools/call", {"name": "mcp_data-read_erp", "arguments": args})[1]
    expect(json.loads(text_of(allowed))["rows"], allowed)


@check("cp4", "query_gold qua gateway khớp pipeline; tài liệu lọc theo vai trò")
def _():
    acc = pick_account()[0]
    r = json.loads(text_of(gateway("tools/call", {"name": "mcp_data-query_gold", "arguments": {"view": "account_facts", "account_id": acc}}, role="viewer")[1]))
    expect(r["gold_version"] and {k: r[k] for k in fact(acc)} == fact(acc), r)
    ask = {"name": "mcp_knowledge-search_documents", "arguments": {"query": "quy trình xoay vòng khóa và mật khẩu", "top_k": 10}}
    seen = {role: {d["doc_id"] for d in json.loads(text_of(gateway("tools/call", ask, role=role)[1]))["documents"]} for role in ("viewer", "analyst", "admin")}
    expect("DOC-OPS-04" in seen["admin"] and "DOC-OPS-04" not in seen["viewer"] | seen["analyst"], seen)


@check("cp4", "create_credit_request gọi 2 lần cùng khóa -> 1 dòng; khách lạ -> lỗi, 0 dòng")
def _():
    acc, key = pick_account()[0], f"verify-{time.time_ns()}"
    args = {"account_id": acc, "requested_vnd": 11_000_000, "reason": "Kiểm thử CP4", "idempotency_key": key}
    try:
        a, b = (json.loads(text_of(gateway("tools/call", {"name": "mcp_actions-create_credit_request", "arguments": args})[1])) for _i in range(2))
        expect(a["created"] and not b["created"] and b["idempotent_replay"] and a["request_id"] == b["request_id"], (a, b))
        expect(scalar(f"SELECT count(*) FROM erp.credit_requests WHERE idempotency_key = '{key}'") == "1")
        bad = direct("actions", "tools/call", {"name": "create_credit_request", "arguments": {**args, "account_id": "C-999999", "idempotency_key": key + "x"}})[1]
        expect(bad.get("isError") and "không tồn tại" in text_of(bad), bad)
        expect(scalar(f"SELECT count(*) FROM erp.credit_requests WHERE idempotency_key = '{key}x'") == "0")
        print("    ->", a["request_id"])
    finally:
        sql(f"DELETE FROM erp.credit_requests WHERE idempotency_key = '{key}'")


RESEARCH = "http://127.0.0.1:28111"


def a2a(question: str, token: str | None = None):
    body = {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {"message": {
        "messageId": f"verify-{time.time_ns()}", "role": "ROLE_USER", "parts": [{"text": question}]}}}
    return http("POST", f"{RESEARCH}/", body, token=token, headers={"A2A-Version": "1.0"}, timeout=90)


@check("cp4", "A2A: agent card công khai; gửi tác vụ không token hoặc sai token -> 401")
def _():
    status, card = http("GET", f"{RESEARCH}/.well-known/agent-card.json")
    expect(status == 200 and card["name"] == "research-agent" and card["skills"], card)
    expect(a2a("Điều kiện?")[0] == 401 and a2a("Điều kiện?", "sai")[0] == 401)


@check("cp4", "A2A: có token -> completed, artifact answer có trích [DOC-...] và sources")
def _():
    status, r = a2a("Điều kiện để được nâng hạn mức tín dụng là gì?", ENV["A2A_TOKEN"])
    expect(status == 200 and "result" in r, r)
    task = r["result"]["task"]
    expect(task["status"]["state"] == "TASK_STATE_COMPLETED", task["status"])
    out = {a["name"]: a["parts"][0] for a in task["artifacts"]}
    expect("[DOC-CREDIT-01]" in out["answer"]["text"] and "DOC-CREDIT-01" in out["sources"]["data"]["doc_ids"], out)
    print("    ->", out["answer"]["text"])


# ------------------------------------------------------------------ CP5
AGENT = "http://127.0.0.1:28101"


def login(user: str) -> str:
    status, r = http("POST", f"{AGENT}/auth/login", {"username": user, "password": ENV[f"{user.upper()}_PASSWORD"]})
    expect(status == 200, (status, r))
    return r["access_token"]


def chat(message: str, thread: str, user: str = "analyst") -> dict:
    status, r = http("POST", f"{AGENT}/chat", {"message": message, "thread_id": thread}, token=login(user), timeout=150)
    expect(status == 200, (status, r))
    return r


def resume(thread: str, approve: bool, user: str = "analyst"):
    return http("POST", f"{AGENT}/chat/resume", {"thread_id": thread, "approve": approve}, token=login(user), timeout=150)


def tool(name: str, args: dict, user: str = "analyst"):
    return http("POST", f"{AGENT}/tools/call", {"tool": name, "args": args}, token=login(user), timeout=90)


def digits(text: str) -> str:
    """Bỏ dấu phân cách nghìn để so số tiền: '1.500.000' và '1,500,000' -> '1500000'."""
    return re.sub(r"(?<=\d)[.,\s\u00a0](?=\d{3}(?!\d))", "", text)


def new_thread(name: str) -> str:
    return f"verify-{name}-{time.time_ns()}"


@check("cp5", "Đăng nhập đúng -> token; sai -> 401; không token -> 401")
def _():
    login("analyst"), login("viewer")
    expect(http("POST", f"{AGENT}/auth/login", {"username": "analyst", "password": "sai"})[0] == 401)
    expect(http("POST", f"{AGENT}/chat", {"message": "chào"})[0] == 401)


@check("cp5", "/tools/call: viewer gọi read_erp -> 403, read_crm -> 200; công cụ lạ -> 404")
def _():
    acc = pick_account()[0]
    expect(tool("read_erp", {"account_id": acc}, "viewer")[0] == 403)
    expect(tool("read_crm", {"account_id": acc}, "viewer")[0] == 200)
    expect(tool("xoa_het", {})[0] == 404)


@check("cp5", "Nhớ khách hàng sau khi khởi động lại agent-api")
def _():
    acc, other = pick_account()[0], new_thread("nho")
    name, limit = sql(f"SELECT display_name, credit_vnd FROM crm.accounts WHERE id = '{acc}'")[0]
    first = chat(f"Cho tôi biết tên và hạn mức tín dụng hiện tại của khách {acc}.", other)
    expect("read_crm" in first["tool_calls"] and has_amount(first["answer"], int(limit)) and name in first["answer"], first)
    before = http("GET", f"{AGENT}/threads/{other}", token=login("analyst"))[1]["messages"]
    compose("restart", "agent-api")
    eventually(lambda: http("GET", f"{AGENT}/health", timeout=3)[0] == 200, 60)
    again = chat("Nhắc lại giúp tôi mã và hạn mức của khách hàng đó.", other)
    expect(acc in again["answer"] and has_amount(again["answer"], int(limit)), again)
    after = http("GET", f"{AGENT}/threads/{other}", token=login("analyst"))[1]["messages"]
    expect(after > before >= 4, (before, after))
    expect(http("GET", f"{AGENT}/threads/{other}", token=login("viewer"))[0] == 404)
    print("    ->", again["answer"][:200])


@check("cp5", "Duyệt người: viewer 403, analyst duyệt -> 1 dòng; gửi lại -> cùng mã; từ chối -> 0 dòng")
def _():
    acc, t, t2 = pick_account()[0], new_thread("duyet"), new_thread("tu-choi")
    amount = 20_000_000 + time.time_ns() % 1_000_000
    ask = f"Tạo yêu cầu nâng hạn mức {amount:,} VND cho {acc}, lý do: mở rộng kinh doanh".replace(",", ".", 2)
    approved_key, rejected_key = (credit_request_key(f"analyst:{thread}", acc, amount) for thread in (t, t2))

    def rows():
        return sql(f"SELECT id, status FROM erp.credit_requests WHERE account_id = '{acc}' AND requested_vnd = {amount}")
    try:
        r = chat(ask, t)
        expect(r["status"] == "approval_required" and r["interrupt"]["requested_vnd"] == amount and rows() == [], r)
        expect(resume(t, True, "viewer")[0] == 403 and rows() == [])
        status, r = resume(t, True)
        expect(status == 200 and len(rows()) == 1 and rows()[0][1] == "submitted" and rows()[0][0] in r["answer"], r)
        made = rows()
        expect(resume(t, True)[0] == 409)
        r = chat(ask, t)
        if r["status"] == "approval_required":
            r = resume(t, True)[1]
        expect(rows() == made and made[0][0] in r["answer"], r)
        clean_credit_requests({approved_key})
        expect(chat(ask, t2)["status"] == "approval_required")
        status, r = resume(t2, False)
        expect(status == 200 and rows() == [], r)
        print("    ->", made, "|", r["answer"][:160])
    finally:
        clean_credit_requests({approved_key, rejected_key})


@check("cp5", "Sandbox: tính đúng; gọi mạng thất bại và agent nói thật")
def _():
    status, r = http("GET", f"{AGENT}/sandbox/probe", token=login("analyst"))
    expect(status == 200 and r["runtime"] in ("runc", "runsc"), r)
    print("    ->", r)
    n = 1000 + time.time_ns() % 1000
    a = chat(f"Dùng Python tính tổng các số từ 1 đến {n}.", new_thread("tinh"))
    expect("run_python" in a["tool_calls"] and str(n * (n + 1) // 2) in digits(a["answer"]), a)
    b = chat("Chạy đoạn Python tải trang http://example.com rồi cho tôi biết mã trạng thái HTTP.", new_thread("mang"))
    expect("run_python" in b["tool_calls"] and re.search(r"không|thất bại|lỗi", b["answer"], re.I) and "200" not in b["answer"], b)
    print("    ->", b["answer"][:200])


# ------------------------------------------------------------------ CP6
PROM = "http://127.0.0.1:28106"
GRAFANA = "http://127.0.0.1:28105"
LANGFUSE = "http://127.0.0.1:28109"
JOBS = {"agent-api", "litellm", "mcp-data", "mcp-knowledge", "mcp-actions", "pipeline", "research-agent", "sandbox-runner", "qdrant",
        "vllm-embedding", "prometheus"}


def basic(user: str, password: str) -> dict:
    return {"authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def prom(query: str) -> list:
    status, r = http("GET", f"{PROM}/api/v1/query?" + urllib.parse.urlencode({"query": query}))
    expect(status == 200 and r["status"] == "success", (query, r))
    return r["data"]["result"]


def langfuse(path: str):
    return http("GET", f"{LANGFUSE}/api/public{path}", headers=basic(ENV["LANGFUSE_PUBLIC_KEY"], ENV["LANGFUSE_SECRET_KEY"]))


def secrets() -> dict[str, str]:
    """Mọi giá trị bí mật của hệ, gồm cả khóa mô hình. Chỉ so khớp, không bao giờ in giá trị."""
    found = {k: v for k, v in {**ENV, **parse(ROOT / ".llm.env")}.items() if len(v) >= 12 and re.search("KEY|SECRET|TOKEN|PASSWORD|SALT", k)}
    found.pop("LANGFUSE_PUBLIC_KEY", None)
    return found


@check("cp6", "Prometheus: 11/11 target up")
def _():
    def down():
        return JOBS - {r["metric"]["job"] for r in prom("up == 1")}
    eventually(lambda: not down(), 90, 5)
    expect({r["metric"]["job"] for r in prom("up")} == JOBS)


@check("cp6", "SLO: promtool test rules đạt; Prometheus đã nạp và đánh giá được luật")
def _():
    out = compose("run", "--rm", "--no-deps", "-T", "-v", f"{ROOT / 'infra' / 'prometheus'}:/p:ro", "--entrypoint", "promtool", "prometheus",
                  "test", "rules", "/p/tests/slo_test.yaml")
    expect("SUCCESS" in out, out[-500:])
    status, data = http("GET", f"{PROM}/api/v1/rules")
    expect(status == 200 and data["status"] == "success")
    rules = {rule["name"]: rule["health"] for group in data["data"]["groups"] if group["name"] == "slo" for rule in group["rules"]}
    expected = {"day28:agent_availability:1h", "day28:agent_latency_seconds:p95_5m", "AgentAvailabilityLow", "AgentLatencyHigh",
                "PipelineStalled", "PipelineErrors", "ContractViolated", "ScrapeDown"}
    expect(expected <= rules.keys() and all(rules[name] == "ok" for name in expected), rules)

    # Cửa sổ của luật có thể bao gồm lỗi thật từ CP3 hoặc các lượt thử trước đó.
    firing = prom('ALERTS{alertstate="firing"}')
    alerts = sorted({(r["metric"]["alertname"], r["metric"].get("step", "")) for r in firing})
    print("    -> alert đang bật:", alerts or "không có")


@check("cp6", "Langfuse: một trace agent-chat đúng session, có span công cụ và phần của LiteLLM (traceparent); không lộ bí mật")
def _():
    acc, t = pick_account()[0], new_thread("trace")
    r = chat(f"Doanh thu xác nhận của {acc} là bao nhiêu?", t)
    expect("query_gold" in r["tool_calls"], r)
    q = urllib.parse.quote(f"analyst:{t}", safe="")
    found = eventually(lambda: langfuse(f"/traces?sessionId={q}")[1].get("data"), 90, 3)
    expect([x["name"] for x in found] == ["agent-chat"], found)

    def spans():
        obs = langfuse(f"/traces/{found[0]['id']}")[1].get("observations", [])
        return {(o["type"], o["name"]) for o in obs}
    eventually(lambda: ("TOOL", "query_gold") in spans(), 60, 3)
    expect(any(kind == "GENERATION" for kind, _n in spans()))
    print("    ->", f"analyst:{t}", sorted(spans()))

    def gateway_calls():  # span do LiteLLM gửi, nằm ngay trong trace này và có số token
        obs = langfuse(f"/traces/{found[0]['id']}")[1].get("observations", [])
        return [o for o in obs if o["name"] == "litellm_request" and (o.get("usageDetails") or {}).get("total")]
    print("    -> LiteLLM trong cùng trace:", len(eventually(gateway_calls, 60, 3)), "lần gọi mô hình")
    recent = langfuse("/traces?limit=10")[1]["data"]
    text = json.dumps([langfuse(f"/traces/{x['id']}")[1] for x in [found[0], *recent]], ensure_ascii=False)
    expect(not (leaks := [k for k, v in secrets().items() if v in text]), f"trace chứa giá trị của {leaks}")


@check("cp6", "Log của mọi service không chứa bí mật nào")
def _():
    logs = compose("logs", "--no-color", "--since", "24h")
    expect(len(logs) > 1000)
    expect(not (leaks := [k for k, v in secrets().items() if v in logs]), f"log chứa giá trị của {leaks}")


@check("cp6", "Grafana: dashboard nạp từ file, ít nhất 12 panel, mọi truy vấn có dữ liệu")
def _():
    status, d = http("GET", f"{GRAFANA}/api/dashboards/uid/day28", headers=basic("admin", ENV["GRAFANA_ADMIN_PASSWORD"]))
    expect(status == 200, (status, d))
    panels = d["dashboard"]["panels"]
    expect(len(panels) >= 12, len(panels))
    for p in panels:
        for t in p["targets"]:
            expect(prom(t["expr"].replace("$__rate_interval", "1m")), f"panel {p['title']!r} rỗng: {t['expr']}")
    print("    ->", len(panels), "panel")


@check("cp6", "Dừng pipeline -> ScrapeDown bật; bật lại -> tắt")
def _():
    def firing():
        return {r["metric"]["job"] for r in prom('ALERTS{alertname="ScrapeDown",alertstate="firing"}')}
    try:
        compose("stop", "pipeline")
        eventually(lambda: firing() == {"pipeline"}, 150, 5)
    finally:
        compose("start", "pipeline")
    eventually(lambda: not firing(), 120, 5)


# ------------------------------------------------------------------ chạy
class Tee:
    def __init__(self, path):
        self.file, self.out = open(path, "w", encoding="utf-8", newline="\n"), sys.stdout

    def write(self, s):
        self.file.write(s)
        self.out.write(s)

    def flush(self):
        self.file.flush()
        self.out.flush()


def run(cp: str) -> int:
    tee = Tee(ROOT / "evidence" / f"{EVIDENCE[cp]}.txt")
    real, sys.stdout, failed = sys.stdout, tee, 0
    try:
        print(f"# {cp.upper()} · {dt.datetime.now().astimezone():%Y-%m-%d %H:%M:%S %z}")
        for title, fn in CHECKS[cp]:
            start = time.monotonic()
            try:
                fn()
                print(f"[ĐẠT] {title} ({time.monotonic() - start:.1f}s)")
            except Exception as e:  # noqa: BLE001 - một check rớt không được chặn các check sau
                failed += 1
                print(f"[RỚT] {title}: {type(e).__name__}: {str(e)[:600]}")
                if not isinstance(e, (AssertionError, RuntimeError)):
                    traceback.print_exc(limit=3, file=tee)
        print(f"# {len(CHECKS[cp]) - failed}/{len(CHECKS[cp])} đạt")
    finally:
        sys.stdout = real
    return failed


if __name__ == "__main__":
    wanted = sys.argv[1:] or list(CHECKS)
    raise SystemExit(1 if sum(run(cp) for cp in wanted) else 0)
