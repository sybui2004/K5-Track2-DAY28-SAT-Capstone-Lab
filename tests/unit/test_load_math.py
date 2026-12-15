from scripts.load import percentile, summarize


def test_percentile_returns_a_measured_value():
    assert percentile([3, 1, 2], 50) == 2
    assert percentile(list(range(1, 101)), 95) == 95
    assert percentile([7], 95) == 7


def test_summary_separates_errors_from_wrong_answers():
    rows = [{"status": 200, "right": True, "seconds": 1}, {"status": 200, "right": False, "seconds": 3}, {"status": 503, "right": False, "seconds": 99}]
    r = summarize(2, rows, 10)
    assert (r["loi"], r["tra_loi_sai"], r["max"], r["request_moi_giay"]) == (1, 1, 3, 0.3)
