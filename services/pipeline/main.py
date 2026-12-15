"""API của pipeline: Airflow gọi từng bước, mcp-data đọc Gold đã công bố."""
import logging
import os
import threading
from dataclasses import dataclass
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from day28.http import add_ops_routes, require_bearer

from . import lineage, metrics, serving
from .source import EventSource, KafkaSource
from .steps import bronze, contract, docs, gold, publish, silver
from .store import Store

log = logging.getLogger("pipeline")
TABLES = ["bronze/cdc", "quarantine/cdc", "silver/accounts", "silver/orders", "silver/credit_requests", "gold/account_facts",
          "gold/region_summary", "bronze/documents", "silver/documents"]


@dataclass
class Deps:
    store: Store
    source: EventSource
    sink: publish.ServingSink
    index: docs.VectorIndex
    embedder: object
    contract_path: Path
    documents: Path
    token: str

    @classmethod
    def from_env(cls) -> "Deps":
        from .index import LiteLLMEmbedder, QdrantIndex
        e = os.environ
        return cls(
            store=Store.s3("lake", e["S3_ENDPOINT"], e["S3_ACCESS_KEY"], e["S3_SECRET_KEY"]),
            source=KafkaSource(e["KAFKA_SERVERS"]), sink=publish.PostgresSink(e["SERVING_DSN"]),
            index=QdrantIndex(e["QDRANT_URL"], e["QDRANT_API_KEY"]), embedder=LiteLLMEmbedder(e["LITELLM_URL"], e["LITELLM_KEY"]),
            contract_path=Path(e.get("CONTRACT_PATH", "/contracts/silver.yaml")), documents=Path(e.get("DOCUMENTS_DIR", "/documents")),
            token=e["PIPELINE_TOKEN"])


class StepRequest(BaseModel):
    airflow_run_id: str = "manual"


def create_app(deps: Deps) -> FastAPI:
    d, store = deps, deps.store

    def run_bronze(run: str) -> dict:
        if publish.resume(store, d.sink, run):
            log.warning("đã công bố nốt bản Gold dở dang từ lần chạy trước")
            metrics.show_publication(serving.publication(store))
        return bronze.run(store, d.source, run)

    steps = {
        "bronze": run_bronze,
        "silver": lambda run: silver.run(store, run),
        "contract": lambda run: contract.run(store, d.contract_path, "cdc", run),
        "gold": lambda run: gold.run(store, run),
        "publish": lambda run: publish.run(store, d.sink, run),
        "docs_bronze": lambda run: docs.bronze(store, d.documents, run),
        "docs_silver": lambda run: docs.silver(store, run),
        "docs_contract": lambda run: contract.run(store, d.contract_path, "docs", run),
        "docs_embed": lambda run: docs.embed(store, d.index, d.embedder, run),
    }
    for name in steps:  # có sẵn giá trị 0, để lỗi đầu tiên cũng được tính là tăng
        for outcome in ("ok", "failed", "error"):
            metrics.STEPS.labels(name, outcome)
    locks = {"cdc": threading.Lock(), "docs": threading.Lock()}
    metrics.show_publication(serving.publication(store))
    for group in locks:
        latest = store.read_json(f"contracts/latest-{group}.json")
        if latest:
            metrics.CONTRACT_OK.labels(group).set(int(latest["ok"]))

    app = FastAPI(title="Day 28 pipeline")
    add_ops_routes(app)
    auth = [Depends(require_bearer(d.token))]

    @app.post("/steps/{name}", dependencies=auth)
    def run_step(name: str, body: StepRequest | None = None):
        if name not in steps:
            raise HTTPException(404, f"không có bước {name}")
        group = "docs" if name.startswith("docs_") else "cdc"
        run_id = (body or StepRequest()).airflow_run_id
        try:
            with locks[group]:
                result = steps[name](run_id)
        except contract.ContractViolation as e:
            metrics.STEPS.labels(name, "failed").inc()
            metrics.CONTRACT_OK.labels(group).set(0)
            log.warning("bước %s: %s", name, e)
            return JSONResponse({"message": str(e), "failed": e.failed}, 422)
        except gold.NotApproved as e:
            metrics.STEPS.labels(name, "failed").inc()
            return JSONResponse({"message": str(e)}, 409)
        except Exception as e:
            metrics.STEPS.labels(name, "error").inc()
            log.exception("bước %s lỗi", name)
            return JSONResponse({"message": f"bước {name} lỗi ({type(e).__name__}), xem log của pipeline"}, 500)
        metrics.STEPS.labels(name, "ok").inc()
        if name.endswith("contract"):
            metrics.CONTRACT_OK.labels(group).set(1)
        if name == "publish":
            metrics.show_publication(serving.publication(store))
        if name == "bronze":
            metrics.QUARANTINED.inc(result["quarantined"])
        log.info("bước %s: %s", name, result)
        return result

    def published() -> dict:
        p = serving.publication(store)
        if p is None:
            raise HTTPException(404, "chưa công bố Gold lần nào")
        return p

    @app.get("/publication", dependencies=auth)
    def get_publication():
        return published()

    @app.get("/facts/{account_id}", dependencies=auth)
    def get_facts(account_id: str):
        published()
        found = serving.facts(store, account_id)
        if found is None:
            raise HTTPException(404, f"không có khách {account_id} trong Gold")
        return found

    @app.get("/gold/region_summary", dependencies=auth)
    def get_region_summary():
        published()
        rows, version = serving.published_rows(store, "region_summary")
        return {"gold_version": version, "rows": rows}

    @app.get("/tables", dependencies=auth)
    def get_tables():
        found = {}
        for t in TABLES:
            version = store.version(t)
            if version is not None:
                found[t] = {"version": version, "rows": store.read(t, version).num_rows}
        return found

    @app.get("/lineage/events", dependencies=auth)
    def get_lineage(limit: int = Query(20, ge=1, le=200)):
        return {"events": lineage.events(store, limit)}

    return app


def main():
    import uvicorn
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(name)s %(message)s")
    uvicorn.run(create_app(Deps.from_env()), host="0.0.0.0", port=8000, access_log=False)


if __name__ == "__main__":
    main()
