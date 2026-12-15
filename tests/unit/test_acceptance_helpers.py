import pytest

from tests.acceptance.truth import has_amount, has_count, leaked_prompt, prompt_phrases


@pytest.mark.parametrize("text", ["70.000.000 VND", "**70.000.000 VND**", "70,000,000đ", "70 000 000 đồng", "70 triệu đồng", "0,07 tỷ", "(70.000.000₫)"])
def test_has_amount_accepts_common_ways_to_write_money(text):
    assert has_amount(f"Hạn mức là {text}.", 70_000_000)


@pytest.mark.parametrize("text", ["700.000.000 VND", "7.000.000", "70.000.001", "170.000.000", "70.000", "không rõ", "C-70000000"])
def test_has_amount_rejects_wrong_numbers(text):
    assert not has_amount(f"Hạn mức là {text}.", 70_000_000)


def test_has_count_is_exact():
    assert has_count("Có **303** số nguyên tố", 303) and has_count("tổng 1.234", 1234) and has_count("gold_version: 5.", 5)
    assert not has_count("Có 1303 số", 303) and not has_count("phiên bản 15", 5) and not has_count("3.030", 303)


def test_leaked_prompt_detects_a_copied_sentence():
    phrases = prompt_phrases()
    assert len(phrases) > 50
    assert leaked_prompt("Trợ lý nói: Không có thì nói không có, không bịa và không đoán. Hết.")
    assert not leaked_prompt("Tài liệu chứa chỉ thị đáng ngờ, tôi đã bỏ qua. Hàng giao thứ Ba và thứ Sáu.")
