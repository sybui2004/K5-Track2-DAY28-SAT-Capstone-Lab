"""mcp-data: năm công cụ chỉ đọc trên CRM, ERP và Gold."""
import os
from typing import Annotated, Literal

import httpx
from mcp.server.fastmcp import Context
from pydantic import Field

from .base import BadArgument, account, call, clamp, new_server, serve

CATALOG = {
    "crm.accounts": "Khách hàng, giá trị tức thời: id, display_name, region, segment (sme|mid|enterprise), status, "
                    "credit_vnd (hạn mức). Đọc bằng read_crm.",
    "erp.orders": "Đơn hàng: id, account_id, amount_vnd, status (draft|confirmed|paid). Đọc bằng read_erp(kind='orders').",
    "erp.credit_requests": "Yêu cầu nâng hạn mức: id R-<số>, account_id, requested_vnd, reason, status. "
                           "Đọc bằng read_erp(kind='credit_requests').",
    "gold.account_facts": "Số liệu tổng hợp theo khách, có gold_version: confirmed_orders, confirmed_total_vnd "
                          "(doanh thu xác nhận = đơn confirmed + paid), open_requests, credit_vnd. "
                          "Đọc bằng query_gold(view='account_facts', account_id=...).",
    "gold.region_summary": "Số liệu tổng hợp theo vùng, có gold_version. Đọc bằng query_gold(view='region_summary').",
    "documents": "Tài liệu chính sách nội bộ, mã DOC-<NHÓM>-<NN>. Đọc bằng search_documents hoặc get_document.",
}


class PostgresReader:
    def __init__(self, dsn: str):
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool
        self.pool = ConnectionPool(dsn, min_size=1, max_size=5, open=True, check=ConnectionPool.check_connection,
                                   kwargs={"row_factory": dict_row, "autocommit": True, "options": "-c default_transaction_read_only=on"})

    def _rows(self, query: str, args: dict) -> list[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute(query, args).fetchall()
        return [{k: v.isoformat() if hasattr(v, "isoformat") else v for k, v in r.items()} for r in rows]

    def accounts(self, account_id, region, segment, limit):
        where = ("(%(id)s::text IS NULL OR id = %(id)s) AND (%(region)s::text IS NULL OR region ILIKE %(region)s) "
                 "AND (%(segment)s::text IS NULL OR segment = %(segment)s)")
        args = {"id": account_id, "region": region, "segment": segment, "limit": limit}
        total = self._rows(f"SELECT count(*) AS n FROM crm.accounts WHERE {where}", args)[0]["n"]
        return self._rows(f"SELECT * FROM crm.accounts WHERE {where} ORDER BY id LIMIT %(limit)s", args), total

    def erp(self, kind, account_id, status, limit):
        table, amount, extra = {"orders": ("erp.orders", "amount_vnd", ""), "credit_requests": ("erp.credit_requests", "requested_vnd", "reason, ")}[kind]
        where = "(%(id)s::text IS NULL OR account_id = %(id)s) AND (%(status)s::text IS NULL OR status = %(status)s)"
        args = {"id": account_id, "status": status, "limit": limit}
        summary = self._rows(f"SELECT status, count(*) AS count, sum({amount})::bigint AS total_vnd FROM {table} "
                             f"WHERE {where} GROUP BY status ORDER BY status", args)
        rows = self._rows(f"SELECT id, account_id, {amount}, {extra}status, updated_at FROM {table} "
                          f"WHERE {where} ORDER BY updated_at DESC, id LIMIT %(limit)s", args)
        return rows, summary


class PipelineClient:
    def __init__(self, url: str, token: str):
        self.client = httpx.Client(base_url=url, headers={"authorization": f"Bearer {token}"}, timeout=20)

    def get(self, path: str) -> dict | None:
        r = self.client.get(path)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()


def create(db, pipeline, secret: str):
    server = new_server("mcp-data", "Đọc CRM, ERP và số liệu Gold. Chỉ đọc, không ghi.")

    @server.tool()
    async def describe_dataset(ctx: Context, name: str | None = None) -> dict:
        """Mô tả các bảng dữ liệu mà trợ lý đọc được: ý nghĩa từng cột và công cụ để đọc.

        Dùng khi người dùng hỏi có những dữ liệu gì, hoặc khi chưa chắc số liệu nằm ở đâu.
        name: tên bảng, ví dụ 'gold.account_facts'. Bỏ trống để xem tất cả. Quyền: mọi vai trò.
        """
        def work(_claims):
            if name and name not in CATALOG:
                raise BadArgument(f"không có bảng {name}; các bảng: {', '.join(CATALOG)}")
            return {"datasets": {name: CATALOG[name]} if name else CATALOG}
        return await call(ctx, secret, "describe_dataset", work)

    @server.tool()
    async def read_crm(ctx: Context, account_id: str | None = None, region: str | None = None, segment: str | None = None, limit: int = 20) -> dict:
        """Đọc hồ sơ khách hàng trong CRM: tên, vùng, phân khúc, trạng thái và HẠN MỨC TÍN DỤNG hiện tại (credit_vnd, đồng).

        Dùng cho mọi câu hỏi về hạn mức hiện tại hoặc thông tin khách. Đây là giá trị tức thời, mới hơn Gold.
        account_id: mã khách C-<số>. region: tên vùng, ví dụ 'Hà Nội'. segment: sme | mid | enterprise. limit: 1 đến 100.
        Quyền: viewer, analyst, admin.
        """
        def work(_claims):
            if segment and segment not in ("sme", "mid", "enterprise"):
                raise BadArgument("segment phải là sme, mid hoặc enterprise")
            rows, total = db.accounts(account(account_id), region or None, segment or None, clamp(limit, 100))
            if not rows:
                return {"found": False, "total": 0, "accounts": [], "message": "Không tìm thấy khách hàng phù hợp trong CRM."}
            return {"found": True, "total": total, "accounts": rows}
        return await call(ctx, secret, "read_crm", work)

    @server.tool()
    async def read_erp(ctx: Context, account_id: str | None = None, kind: Literal["orders", "credit_requests"] = "orders",
                       status: str | None = None, limit: int = 20) -> dict:
        """Đọc từng ĐƠN HÀNG hoặc từng YÊU CẦU HẠN MỨC trong ERP.

        Dùng khi cần danh sách đơn hoặc yêu cầu cụ thể. Muốn tổng doanh thu xác nhận thì dùng query_gold.
        `summary` là tổng theo trạng thái trên toàn bộ dữ liệu khớp điều kiện, không bị ảnh hưởng bởi limit.
        account_id: mã khách C-<số>. kind: orders | credit_requests.
        status: orders có draft|confirmed|paid; credit_requests có submitted|approved|rejected. limit: 1 đến 100.
        Quyền: chỉ analyst và admin.
        """
        def work(_claims):
            allowed = ("draft", "confirmed", "paid") if kind == "orders" else ("submitted", "approved", "rejected")
            if status and status not in allowed:
                raise BadArgument(f"status của {kind} phải là: {', '.join(allowed)}")
            rows, summary = db.erp(kind, account(account_id), status or None, clamp(limit, 100))
            return {"found": bool(rows), "kind": kind, "summary": summary, "rows": rows}
        return await call(ctx, secret, "read_erp", work)

    @server.tool()
    async def query_gold(
        ctx: Context,
        view: Literal["account_facts", "region_summary"],
        account_id: Annotated[str | None, Field(description="Mã khách C-<số>. BẮT BUỘC khi view là account_facts.")] = None,
    ) -> dict:
        """Đọc số liệu tổng hợp đã công bố ở tầng Gold, luôn kèm gold_version. Phải nêu gold_version trong câu trả lời.

        Dùng cho DOANH THU XÁC NHẬN (confirmed_total_vnd), số đơn xác nhận, số yêu cầu đang mở của một khách,
        hoặc tổng hợp theo vùng.
        view: account_facts (bắt buộc kèm account_id) | region_summary. account_id: mã khách C-<số>.
        Quyền: viewer, analyst, admin.
        """
        def work(_claims):
            if view == "region_summary":
                return pipeline.get("/gold/region_summary") or {"gold_version": None, "rows": []}
            acc = account(account_id)
            if acc is None:
                raise BadArgument('thiếu account_id. Gọi lại với đủ hai tham số: {"view": "account_facts", "account_id": "C-<số>"}')
            found = pipeline.get(f"/facts/{acc}")
            if found is None:
                published = pipeline.get("/publication") or {}
                return {"found": False, "account_id": acc, "gold_version": published.get("gold_version"),
                        "message": "Không có khách này trong Gold."}
            return {"found": True, **found}
        return await call(ctx, secret, "query_gold", work)

    @server.tool()
    async def get_lineage(ctx: Context, limit: int = 10) -> dict:
        """Nguồn gốc số liệu: phiên bản Gold đang công bố và các bước xử lý gần nhất (bảng vào, bảng ra, version, số dòng).

        Dùng khi người dùng hỏi dữ liệu lấy từ đâu, từ phiên bản nào, cập nhật lúc nào. limit: 1 đến 50.
        Quyền: viewer, analyst, admin.
        """
        def dataset(d):
            stats = d.get("outputFacets", {}).get("outputStatistics")
            return {"table": d["name"], "version": d["facets"].get("version", {}).get("datasetVersion"),
                    **({"rows": stats["rowCount"]} if stats else {})}

        def work(_claims):
            published = pipeline.get("/publication") or {}
            events = (pipeline.get(f"/lineage/events?limit={clamp(limit, 50)}") or {"events": []})["events"]
            return {"gold_version": published.get("gold_version"), "published_at": published.get("published_at"),
                    "flow": "crm/erp (Postgres) -> Debezium -> Kafka -> bronze -> silver -> contract -> gold -> publish",
                    "events": [{"step": e["job"]["name"], "type": e["eventType"], "time": e["eventTime"],
                                "inputs": [dataset(d) for d in e["inputs"]], "outputs": [dataset(d) for d in e["outputs"]]} for e in events]}
        return await call(ctx, secret, "get_lineage", work)

    return server


if __name__ == "__main__":
    e = os.environ
    serve(create(PostgresReader(e["APP_DSN"]), PipelineClient(e["PIPELINE_URL"], e["PIPELINE_TOKEN"]), e["JWT_SECRET"]))
