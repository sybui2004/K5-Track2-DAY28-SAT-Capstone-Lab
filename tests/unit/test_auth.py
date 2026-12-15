import time

import jwt
import pytest

from day28.auth import AuthError, Forbidden, issue, verify

SECRET = "s" * 40


def encode(payload, key=SECRET, alg="HS256"):
    return jwt.encode(payload, key, algorithm=alg)


def payload(**changes):
    now = int(time.time())
    base = {"iss": "vin-day28", "sub": "an", "role": "analyst", "iat": now, "exp": now + 60}
    base.update(changes)
    return {k: v for k, v in base.items() if v is not None}


def test_round_trip():
    claims = verify(issue("an", "analyst", 60, SECRET), SECRET)
    assert (claims.sub, claims.role) == ("an", "analyst")
    assert claims.exp - claims.iat == 60


@pytest.mark.parametrize(
    "token",
    [
        encode(payload(), key=None, alg="none"),
        encode(payload(), key="k" * 40),
        encode(payload(), alg="HS512"),
        encode(payload(iss="nguoi-khac")),
        encode(payload(iss=None)),
        encode(payload(exp=int(time.time()) - 10)),
        encode(payload(exp=None)),
        encode(payload(sub=None)),
        encode(payload(role=None)),
        "khong-phai-jwt",
        "",
    ],
)
def test_rejects_bad_tokens(token):
    with pytest.raises(AuthError):
        verify(token, SECRET)


def test_issuer_clock_slightly_ahead_is_accepted():
    # Đồng hồ giữa các máy/container lệch vài giây; `iat` ở tương lai không phải lý do từ chối.
    assert verify(encode(payload(iat=int(time.time()) + 5)), SECRET).sub == "an"


def test_unknown_role_is_forbidden():
    with pytest.raises(Forbidden):
        verify(encode(payload(role="root")), SECRET)


def test_issue_refuses_unknown_role():
    with pytest.raises(ValueError):
        issue("an", "root", 60, SECRET)
