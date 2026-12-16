"""Đơn ERP tạm cho thử tải và chaos."""
import re

from scripts.stack import scalar, sql


def insert_orders(account: str, count: int, amount: int) -> list[str]:
    first = int(scalar("SELECT coalesce(max(substring(id from 3)::bigint), 0) FROM erp.orders WHERE id ~ '^O-[0-9]+$'")) + 1_000_000
    rows = sql(f"""INSERT INTO erp.orders (id, account_id, amount_vnd, status)
                   SELECT 'O-' || g, '{account}', {amount}, 'confirmed'
                   FROM generate_series({first}, {first + count - 1}) g RETURNING id""")
    return [row[0] for row in rows]


def delete_orders(ids: list[str]) -> None:
    if not ids:
        return
    if any(not re.fullmatch(r"O-[0-9]+", order) for order in ids):
        raise ValueError("Mã đơn thử không hợp lệ")
    values = ", ".join(f"'{order}'" for order in ids)
    sql(f"DELETE FROM erp.orders WHERE id IN ({values})")
