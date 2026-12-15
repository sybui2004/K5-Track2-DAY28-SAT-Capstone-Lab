"""JWT HS256. Backend và từng MCP server đều tự gọi `verify`, không tin kết quả của nhau."""
import time
from dataclasses import dataclass

import jwt

from .roles import ROLES

ISSUER = "vin-day28"
ALGORITHM = "HS256"


class AuthError(Exception):
    """Token thiếu hoặc không hợp lệ (HTTP 401)."""


class Forbidden(Exception):
    """Token hợp lệ nhưng không đủ quyền (HTTP 403)."""


@dataclass(frozen=True)
class Claims:
    sub: str
    role: str
    iat: int
    exp: int


def issue(sub: str, role: str, ttl: int, secret: str) -> str:
    if role not in ROLES:
        raise ValueError(f"vai trò lạ: {role}")
    now = int(time.time())
    return jwt.encode(
        {"iss": ISSUER, "sub": sub, "role": role, "iat": now, "exp": now + ttl}, secret, algorithm=ALGORITHM
    )


def verify(token: str, secret: str) -> Claims:
    try:
        data = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],  # cố định, nên "none" và thuật toán khác đều bị loại
            issuer=ISSUER,
            # `iat` chỉ để tham khảo: đồng hồ container lệch vài giây không được làm hỏng token hợp lệ. `exp` vẫn kiểm chặt.
            options={"require": ["exp", "sub", "role", "iss"], "verify_iat": False},
        )
    except jwt.PyJWTError as exc:
        raise AuthError("token không hợp lệ hoặc đã hết hạn") from exc
    if data["role"] not in ROLES:
        raise Forbidden("vai trò không được công nhận")
    return Claims(data["sub"], data["role"], int(data.get("iat", 0)), int(data["exp"]))


def bearer(header: str | None) -> str:
    """Lấy token từ giá trị header Authorization."""
    scheme, _, token = (header or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthError("thiếu header Authorization: Bearer <token>")
    return token.strip()
