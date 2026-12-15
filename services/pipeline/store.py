"""Kho Delta và JSON. `root` là thư mục cục bộ (khi test) hoặc s3://lake (khi chạy thật)."""
import json
import os
import re

import pyarrow as pa
from deltalake import DeltaTable, write_deltalake
from pyarrow import fs


class Store:
    def __init__(self, root: str, options: dict[str, str] | None = None, files: fs.FileSystem | None = None):
        self.root, self.options = root.rstrip("/"), options or None
        self.local = files is None
        if files is None:
            os.makedirs(self.root, exist_ok=True)
            files = fs.SubTreeFileSystem(self.root, fs.LocalFileSystem())
        self.files = files

    @classmethod
    def s3(cls, bucket: str, endpoint: str, access_key: str, secret_key: str) -> "Store":
        host = re.sub(r"^https?://", "", endpoint)
        files = fs.S3FileSystem(access_key=access_key, secret_key=secret_key, endpoint_override=host, scheme="http", region="us-east-1")
        return cls(f"s3://{bucket}", {
            "AWS_ENDPOINT_URL": endpoint, "AWS_ACCESS_KEY_ID": access_key, "AWS_SECRET_ACCESS_KEY": secret_key,
            "AWS_REGION": "us-east-1", "AWS_ALLOW_HTTP": "true",
            "aws_conditional_put": "etag",  # hai bên ghi cùng version thì chỉ một bên thắng
        }, fs.SubTreeFileSystem(bucket, files))

    # --- Delta
    def _table(self, table: str, version: int | None = None) -> DeltaTable:
        return DeltaTable(f"{self.root}/{table}", version=version, storage_options=self.options)

    def version(self, table: str) -> int | None:
        if not DeltaTable.is_deltatable(f"{self.root}/{table}", storage_options=self.options):
            return None
        return self._table(table).version()

    def read(self, table: str, version: int | None = None) -> pa.Table:
        return self._table(table, version).to_pyarrow_table()

    def append(self, table: str, data: pa.Table) -> int:
        write_deltalake(f"{self.root}/{table}", data, mode="append", storage_options=self.options)
        return self.version(table)

    def overwrite_if_changed(self, table: str, data: pa.Table) -> tuple[int, bool]:
        """Ghi đè nếu nội dung khác. Trả (version, có đổi không). Cột đầu tiên là khóa sắp xếp."""
        data = data.sort_by(data.column_names[0])
        current = self.version(table)
        if current is None:
            # Version 0 là bảng rỗng, nên version có dữ liệu luôn bắt đầu từ 1.
            write_deltalake(f"{self.root}/{table}", data.schema.empty_table(), storage_options=self.options)
        else:
            old = self.read(table)
            if old.column_names == data.column_names and old.sort_by(old.column_names[0]).to_pylist() == data.to_pylist():
                return current, False
        write_deltalake(f"{self.root}/{table}", data, mode="overwrite", schema_mode="overwrite", storage_options=self.options)
        return self.version(table), True

    # --- JSON
    def read_json(self, path: str, default=None):
        if self.files.get_file_info(path).type != fs.FileType.File:
            return default
        with self.files.open_input_stream(path) as f:
            return json.loads(f.read())

    def write_json(self, path: str, obj) -> None:
        if self.local:
            self.files.create_dir(os.path.dirname(path), recursive=True)
        with self.files.open_output_stream(path) as f:
            f.write(json.dumps(obj, ensure_ascii=False, indent=1).encode())

    def list_json(self, folder: str) -> list[str]:
        """Các file .json trong thư mục (gồm thư mục con), tên lớn nhất (mới nhất) đứng đầu."""
        found = self.files.get_file_info(fs.FileSelector(folder, recursive=True, allow_not_found=True))
        return sorted((i.path for i in found if i.type == fs.FileType.File and i.path.endswith(".json")), reverse=True)

    def list_dirs(self, folder: str) -> list[str]:
        found = self.files.get_file_info(fs.FileSelector(folder, allow_not_found=True))
        return sorted((i.path for i in found if i.type == fs.FileType.Directory), reverse=True)


def safe_name(run_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", run_id)[:120]
