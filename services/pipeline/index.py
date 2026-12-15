"""Qdrant và dịch vụ embed (qua LiteLLM) cho bước nạp tài liệu."""
import uuid

import httpx
from qdrant_client import QdrantClient, models

from .steps.docs import DIMENSIONS

COLLECTION = "docs"
MAX_TOKENS = 512  # giới hạn của mô hình; tài liệu dài hơn chỉ được embed phần đầu, nội dung lưu vẫn đầy đủ
NAMESPACE = uuid.UUID("6f1c2d0e-2828-4d28-9d28-28c0de28c0de")


def point_id(doc_id: str) -> str:
    return str(uuid.uuid5(NAMESPACE, doc_id))


class QdrantIndex:
    def __init__(self, url: str, api_key: str):
        self.client = QdrantClient(url=url, api_key=api_key, timeout=30)

    def _ensure(self) -> None:
        if not self.client.collection_exists(COLLECTION):
            self.client.create_collection(COLLECTION, vectors_config=models.VectorParams(size=DIMENSIONS, distance=models.Distance.COSINE))
        for field in ("doc_id", "category", "min_role"):
            self.client.create_payload_index(COLLECTION, field, models.PayloadSchemaType.KEYWORD)

    def revisions(self) -> dict[str, str]:
        self._ensure()
        found, offset = {}, None
        while True:
            points, offset = self.client.scroll(COLLECTION, limit=500, offset=offset, with_payload=["doc_id", "revision"])
            found.update({p.payload["doc_id"]: p.payload["revision"] for p in points})
            if offset is None:
                return found

    def upsert(self, items) -> None:
        self.client.upsert(COLLECTION, [models.PointStruct(id=point_id(d["doc_id"]), vector=v, payload=d) for d, v in items], wait=True)

    def delete(self, doc_ids: list[str]) -> None:
        self.client.delete(COLLECTION, [point_id(d) for d in doc_ids], wait=True)


class LiteLLMEmbedder:
    def __init__(self, url: str, key: str):
        self.client = httpx.Client(base_url=url, headers={"authorization": f"Bearer {key}"}, timeout=60)

    def __call__(self, texts: list[str]) -> list[list[float]]:
        r = self.client.post("/v1/embeddings", json={"model": "embed", "input": texts, "truncate_prompt_tokens": MAX_TOKENS})
        r.raise_for_status()
        return [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]
