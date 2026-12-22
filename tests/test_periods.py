from log_check_agent.periods import enrich_args, parse_dates, parse_period


def test_parse_dates_russian_formats():
    assert [d for d, _ in parse_dates("за 15.09.2026")] == ["2026-09-15"]
    assert [d for d, _ in parse_dates("с 2026-09-01 по 2026-09-10")] == ["2026-09-01", "2026-09-10"]
    assert [d for d, _ in parse_dates("15 сентября 2026")] == ["2026-09-15"]


def test_parse_period_month_and_year():
    assert parse_period("за сентябрь 2026") == ("2026-09-01", "2026-09-30")
    assert parse_period("за 2025 год") == ("2025-01-01", "2025-12-31")
    assert parse_period("мастер данных") is None          # «мастер» — не май


def test_enrich_single_day_and_object_type():
    args = enrich_args({"object_type": "Сделк"}, "ошибки по контрагентам за 15.09.2026")
    assert args == {"object_type": "Контрагент", "date_from": "2026-09-15", "date_to": "2026-09-15"}


def test_enrich_open_period_has_no_date_to():
    args = enrich_args({"date_to": "2026-12-31"}, "самые частые ошибки с 2026-09-01")
    assert args["date_from"] == "2026-09-01"
    assert "date_to" not in args


def test_enrich_all_time_drops_dates():
    args = enrich_args({"date_from": "2026-01-01"}, "сводка за всё время")
    assert "date_from" not in args and "date_to" not in args
