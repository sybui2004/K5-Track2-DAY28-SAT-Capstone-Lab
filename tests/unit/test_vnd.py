import unicodedata

import pytest

from day28.vnd import format_vnd, parse_amounts


@pytest.mark.parametrize(
    "text, expected",
    [
        ("250 triệu", {250_000_000}),
        ("250.000.000 VND", {250_000_000}),
        ("250,000,000", {250_000_000}),
        ("250000000", {250_000_000}),
        ("1,5 tỷ", {1_500_000_000}),
        ("1.5 tỉ đồng", {1_500_000_000}),
        ("2 tỷ 500 triệu", {2_500_000_000}),
        ("từ 400 triệu lên 2 tỷ", {400_000_000, 2_000_000_000}),
        ("khách C-1001 có 12 đơn, phiên bản 7", set()),
        ("mã R-1000000123", set()),
        ("năm 2026", set()),
    ],
)
def test_parse_amounts(text, expected):
    assert parse_amounts(text) == expected
    assert parse_amounts(unicodedata.normalize("NFD", text)) == expected


def test_format_round_trips():
    assert format_vnd(1_250_000_000) == "1.250.000.000 VND"
    assert parse_amounts(format_vnd(1_250_000_000)) == {1_250_000_000}
