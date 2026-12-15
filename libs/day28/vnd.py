"""Đọc và viết số tiền VND trong văn bản tiếng Việt."""
import re
import unicodedata

_UNITS = {"tỷ": 10**9, "tỉ": 10**9, "triệu": 10**6, "tr": 10**6, "nghìn": 10**3, "ngàn": 10**3}
_NUMBER = r"\d+(?:[.,]\d+)*"
_WORD = re.compile(rf"(?<![\w.,-])({_NUMBER})\s*(tỷ|tỉ|triệu|tr|nghìn|ngàn)(?!\w)", re.IGNORECASE)
_PLAIN = re.compile(r"(?<![\w.,-])(\d{1,3}(?:([.,])\d{3})(?:\2\d{3})*|\d{6,})(?![\w]|[.,]\d)")


def _quantity(raw: str) -> float:
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", raw):  # 1.500 triệu
        return float(re.sub(r"[.,]", "", raw))
    return float(raw.replace(",", "."))


def parse_amounts(text: str) -> set[int]:
    """Mọi số tiền xuất hiện trong văn bản. "2 tỷ 500 triệu" là một số, không phải hai."""
    text = unicodedata.normalize("NFC", text)
    found: set[int] = set()
    running, last_end, last_unit = 0, -1, 0
    for m in _WORD.finditer(text):
        try:
            unit = _UNITS[m.group(2).lower()]
            value = round(_quantity(m.group(1)) * unit)
        except ValueError:
            continue
        if running and unit < last_unit and text[last_end:m.start()].strip() == "":
            running += value
        else:
            found.add(running)
            running = value
        last_end, last_unit = m.end(), unit
    found.add(running)
    rest = _WORD.sub(" ", text)
    found.update(int(re.sub(r"[.,]", "", m.group(1))) for m in _PLAIN.finditer(rest))
    return found - {0}


def format_vnd(amount: int) -> str:
    return f"{amount:,}".replace(",", ".") + " VND"
