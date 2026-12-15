"""Nạp dữ liệu mẫu vào Postgres: python -m pipeline.seed.load --seed 28 [--replace]."""
import argparse
import os

import psycopg

from .generator import Dataset, checksum, generate

TABLES = {"accounts": "crm.accounts", "orders": "erp.orders", "credit_requests": "erp.credit_requests"}


def load(ds: Dataset, dsn: str, replace: bool) -> bool:
    """Trả False nếu bảng đã có dữ liệu và không yêu cầu thay. Tất cả nằm trong một transaction."""
    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT EXISTS (SELECT 1 FROM crm.accounts)")
        if cur.fetchone()[0]:
            if not replace:
                return False
            # DELETE chứ không TRUNCATE: Debezium bỏ qua sự kiện TRUNCATE. Đơn và yêu cầu bị xóa theo khóa ngoại.
            cur.execute("DELETE FROM crm.accounts")
        for field, table in TABLES.items():
            rows = getattr(ds, field)
            columns = list(rows[0])
            with cur.copy(f"COPY {table} ({', '.join(columns)}) FROM STDIN") as copy:
                for row in rows:
                    copy.write_row([row[c] for c in columns])
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=28)
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()
    data = generate(args.seed)
    written = load(data, os.environ["SEED_DSN"], args.replace)
    print(f"seed={args.seed} sha256={checksum(data)} {'đã nạp' if written else 'bỏ qua: đã có dữ liệu'}")
