"""Sinh dữ liệu mẫu xác định: cùng seed cho cùng từng byte. Không đọc giờ hệ thống."""
import hashlib
import itertools
import json
import random
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone

CAPS = {"sme": 400_000_000, "mid": 2_000_000_000, "enterprise": 10_000_000_000}
REGIONS = ["Hà Nội", "TP. Hồ Chí Minh", "Đà Nẵng", "Hải Phòng", "Cần Thơ", "Bình Dương", "Đồng Nai", "Quảng Ninh"]

_M = 1_000_000
_FORMS = ["Công ty TNHH", "Công ty Cổ phần", "Công ty TNHH MTV"]
_FIELDS = ["Thương mại", "Sản xuất", "Dịch vụ Văn phòng", "Công nghệ", "Xây dựng", "Giáo dục", "Logistics", "Nội thất",
           "In ấn", "Dược phẩm"]
_NAMES = ["An Phát", "Bình Minh", "Cửu Long", "Đại Nam", "Đông Á", "Gia Hưng", "Hoàng Long", "Hồng Hà", "Hưng Thịnh",
          "Khánh An", "Kim Ngân", "Lạc Việt", "Minh Khang", "Nam Sơn", "Ngọc Lam", "Phú Cường", "Phương Đông", "Quang Minh",
          "Sao Mai", "Sông Hồng", "Tân Tiến", "Thái Bình Dương", "Thành Công", "Thiên Phú", "Trường Sơn", "Việt Hưng",
          "Vạn Xuân", "Vĩnh Phát"]
_REASONS = ["Mở rộng chi nhánh mới", "Tăng đơn hàng quý tới", "Trang bị văn phòng cho dự án", "Nhập hàng theo mùa cao điểm",
            "Ký hợp đồng khung với đối tác lớn", "Thay mới thiết bị toàn công ty"]
# (trọng số, hạn mức thấp nhất, giá trị đơn lớn nhất), đơn vị triệu đồng
_SEGMENTS = {"sme": (55, 20, 60), "mid": (32, 300, 250), "enterprise": (13, 2_000, 1_500)}
_EPOCH = datetime(2026, 1, 5, 1, 0, tzinfo=timezone.utc)


@dataclass(frozen=True)
class Dataset:
    accounts: list[dict]
    orders: list[dict]
    credit_requests: list[dict]


def generate(seed: int, accounts: int = 200, orders: int = 2000, requests: int = 300) -> Dataset:
    rng = random.Random(seed)

    def moment() -> str:
        return (_EPOCH + timedelta(minutes=rng.randrange(60 * 24 * 300))).isoformat()

    names = [" ".join(p) for p in itertools.product(_FORMS, _FIELDS, _NAMES)]
    rng.shuffle(names)
    segments = list(_SEGMENTS)
    weights = [_SEGMENTS[s][0] for s in segments]

    account_rows = []
    for i in range(accounts):
        segment = rng.choices(segments, weights)[0]
        cap = CAPS[segment] // _M
        step = 10 if segment == "sme" else 50
        low = _SEGMENTS[segment][1]
        account_rows.append({
            "id": f"C-{1001 + i}",
            "display_name": names[i],
            "region": REGIONS[i] if i < len(REGIONS) else rng.choice(REGIONS),
            "segment": segment,
            "status": rng.choices(["active", "paused", "pending"], [86, 8, 6])[0],
            "credit_vnd": rng.randrange(low, cap + 1, step) * _M,
            "updated_at": moment(),
        })

    order_rows = []
    for i in range(orders):
        account = rng.choice(account_rows)
        order_rows.append({
            "id": f"O-{100001 + i}",
            "account_id": account["id"],
            "amount_vnd": rng.randint(1, _SEGMENTS[account["segment"]][2]) * _M,
            "status": rng.choices(["draft", "confirmed", "paid"], [20, 35, 45])[0],
            "updated_at": moment(),
        })

    request_rows = []
    for i in range(requests):
        account = rng.choice(account_rows)
        top = min(CAPS[account["segment"]], 5_000_000_000) // _M
        request_rows.append({
            "id": f"R-{i + 1}",
            "account_id": account["id"],
            "requested_vnd": rng.randrange(10, top + 1, 10) * _M,
            "reason": rng.choice(_REASONS),
            "status": rng.choices(["submitted", "approved", "rejected"], [35, 45, 20])[0],
            "idempotency_key": f"seed-request-{i + 1:05d}",
            "updated_at": moment(),
        })
    return Dataset(account_rows, order_rows, request_rows)


def checksum(ds: Dataset) -> str:
    raw = json.dumps(asdict(ds), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()
