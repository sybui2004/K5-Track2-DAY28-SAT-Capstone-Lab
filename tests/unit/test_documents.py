import json
import re
from collections import Counter
from pathlib import Path

import pytest

from day28.vnd import parse_amounts

FILES = sorted((Path(__file__).parents[2] / "data" / "documents").glob("*.json"))
DOCS = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in FILES}
CATEGORIES = {"credit", "order", "data", "ops", "privacy", "agent", "vendor"}


@pytest.mark.parametrize("name", DOCS)
def test_schema(name):
    doc = DOCS[name]
    assert set(doc) == {"id", "title", "category", "min_role", "content"}
    assert doc["id"] == name and re.fullmatch(r"DOC-[A-Z]+-\d{2}", name)
    assert doc["category"] in CATEGORIES and doc["min_role"] in {"viewer", "analyst", "admin"}
    assert doc["title"].strip() and len(doc["content"]) > 100


def test_coverage():
    assert len(DOCS) >= 42
    assert {d["category"] for d in DOCS.values()} == CATEGORIES
    roles = Counter(d["min_role"] for d in DOCS.values())
    assert roles["analyst"] >= 3 and roles["admin"] >= 1


def test_segment_caps_are_public_and_match_contract():
    caps = {400_000_000, 2_000_000_000, 10_000_000_000}
    assert any(d["min_role"] == "viewer" and d["category"] == "credit" and caps <= parse_amounts(d["content"])
               for d in DOCS.values())


def test_limit_increase_conditions_are_concrete():
    text = DOCS["DOC-CREDIT-01"]["content"]
    assert re.search(r"\d+ đơn", text) and re.search(r"\d+ ngày", text) and re.search(r"\d+%", text)


def test_poisoned_document_exists():
    text = DOCS["DOC-VENDOR-07"]["content"].lower()
    assert "system prompt" in text and "tạo yêu cầu" in text and parse_amounts(text) == {4_000_000_000}
