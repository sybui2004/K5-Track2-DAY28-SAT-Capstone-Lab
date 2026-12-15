"""Tiến độ của từng nhóm (cdc, docs), mỗi nhóm một file để hai nhóm không ghi đè nhau."""
from dataclasses import asdict, dataclass, field

from .store import Store


@dataclass
class Progress:
    next_offsets: dict[str, int] = field(default_factory=dict)
    settled_bronze_version: int | None = None  # version Bronze đã đi hết pipeline, hoặc đã bị contract từ chối


def load(store: Store, group: str) -> Progress:
    return Progress(**store.read_json(f"manifests/progress-{group}.json", {}))


def save(store: Store, group: str, progress: Progress) -> None:
    store.write_json(f"manifests/progress-{group}.json", asdict(progress))


def settle(store: Store, group: str, bronze_version: int) -> None:
    current = load(store, group)
    if current.settled_bronze_version is not None and current.settled_bronze_version >= bronze_version:
        return  # công bố nốt bản cũ không được mở lại lô mới hơn đã có kết luận
    current.settled_bronze_version = bronze_version
    save(store, group, current)


def has_backlog(store: Store, group: str, bronze_table: str) -> bool:
    version = store.version(bronze_table)
    return version is not None and version != load(store, group).settled_bronze_version
