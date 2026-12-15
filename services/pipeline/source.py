"""Đọc sự kiện Debezium từ Kafka bằng offset tường minh (không dùng consumer group)."""
import time
from typing import Callable, NamedTuple, Protocol

TOPICS = {"vin.crm.accounts": r"C-\d+", "vin.erp.orders": r"O-[\w-]+", "vin.erp.credit_requests": r"R-\d+"}  # topic -> dạng khóa


class Event(NamedTuple):
    topic: str
    offset: int
    key: bytes | None
    value: bytes | None


class EventSource(Protocol):
    def read(self, next_offsets: dict[str, int]) -> tuple[list[Event], dict[str, int]]: ...


class DataLoss(Exception):
    """Kafka không còn giữ offset cần đọc, hoặc đã bị tạo lại."""


def check_range(topic: str, start: int, low: int, high: int) -> None:
    if start < low:
        raise DataLoss(f"{topic}: cần đọc từ offset {start} nhưng Kafka chỉ còn từ {low}")
    if start > high:
        raise DataLoss(f"{topic}: đã xử lý tới offset {start} nhưng Kafka chỉ có tới {high}; topic đã bị tạo lại?")


def settled_ends(read_ends: Callable[[], dict[str, int]], quiet: float = 2, limit: float = 15, *,
                 sleep=time.sleep, clock=time.monotonic) -> dict[str, int]:
    """Chờ điểm cuối của mọi topic đứng yên `quiet` giây (tối đa `limit`).

    Một transaction trải trên nhiều topic đến Kafka không cùng lúc; chốt quá sớm sẽ thấy đơn hàng mà chưa thấy khách.
    """
    start = stable_since = clock()
    ends = read_ends()
    while clock() - stable_since < quiet and clock() - start < limit:
        sleep(0.5)
        latest = read_ends()
        if latest != ends:
            ends, stable_since = latest, clock()
    return ends


class KafkaSource:
    def __init__(self, servers: str):
        from confluent_kafka import Consumer
        self.consumer = Consumer({"bootstrap.servers": servers, "group.id": "day28-bronze-khong-commit",
                                  "enable.auto.commit": False})

    def _ranges(self) -> dict[str, tuple[int, int]]:
        from confluent_kafka import KafkaError, KafkaException, TopicPartition

        def one(topic: str) -> tuple[int, int]:
            try:
                return self.consumer.get_watermark_offsets(TopicPartition(topic, 0), timeout=10, cached=False)
            except KafkaException as e:
                # Debezium chỉ tạo topic khi bảng có dòng đầu tiên. Topic từng đọc mà biến mất vẫn bị check_range bắt.
                if e.args[0].code() in (KafkaError._UNKNOWN_PARTITION, KafkaError._UNKNOWN_TOPIC, KafkaError.UNKNOWN_TOPIC_OR_PART):
                    return (0, 0)
                raise
        return {t: one(t) for t in TOPICS}

    def read(self, next_offsets: dict[str, int]) -> tuple[list[Event], dict[str, int]]:
        from confluent_kafka import KafkaException, TopicPartition
        start = {t: next_offsets.get(t, 0) for t in TOPICS}
        ranges = self._ranges()
        for topic, (low, high) in ranges.items():
            check_range(topic, start[topic], low, high)
        if all(high == start[t] for t, (_, high) in ranges.items()):
            return [], start
        ends = settled_ends(lambda: {t: high for t, (_, high) in self._ranges().items()})
        pending = {t for t in TOPICS if ends[t] > start[t]}
        self.consumer.assign([TopicPartition(t, 0, start[t]) for t in pending])
        events, deadline = [], time.monotonic() + 60
        try:
            while pending:
                if time.monotonic() > deadline:
                    raise TimeoutError(f"đọc Kafka quá 60 giây, còn thiếu {pending}")
                for msg in self.consumer.consume(500, timeout=1):
                    if msg.error():
                        raise KafkaException(msg.error())
                    if msg.offset() < ends[msg.topic()]:
                        events.append(Event(msg.topic(), msg.offset(), msg.key(), msg.value()))
                    if msg.offset() >= ends[msg.topic()] - 1:
                        pending.discard(msg.topic())
        finally:
            self.consumer.unassign()
        return events, ends
