from datetime import datetime

from prometheus_client import Counter, Gauge

STEPS = Counter("day28_pipeline_steps_total", "Số lần chạy từng bước", ["step", "outcome"])
GOLD_VERSION = Gauge("day28_pipeline_gold_version", "Phiên bản Gold đã công bố")
PUBLISHED = Gauge("day28_pipeline_published_seconds", "Thời điểm công bố Gold gần nhất (Unix)")
CDC_DELAY = Gauge("day28_pipeline_cdc_delay_seconds", "Từ lúc nguồn đổi tới lúc Gold công bố")
CONTRACT_OK = Gauge("day28_pipeline_contract_ok", "1 nếu lần kiểm hợp đồng gần nhất đạt", ["group"])
QUARANTINED = Counter("day28_pipeline_quarantined_events_total", "Sự kiện CDC sai envelope")


def show_publication(p: dict | None) -> None:
    if p:
        GOLD_VERSION.set(p["gold_version"])
        PUBLISHED.set(datetime.fromisoformat(p["published_at"]).timestamp())
        CDC_DELAY.set(p["cdc_delay_seconds"])
