"""Сквозная проверка SQL на настоящем Postgres: CSV -> raw -> stg -> отчёты агента.

Запускается, когда задан DWH_TEST=1 и DWH_* указывают на пустую тестовую базу
(в CI — сервис postgres). Схемы raw и stg в этой базе пересоздаются!
"""

import os
from datetime import date

import pytest

pytestmark = pytest.mark.skipif(os.getenv("DWH_TEST") != "1",
                                reason="нужен тестовый Postgres (DWH_TEST=1)")

A = "aaaaaaaa-0000-0000-0000-00000000000a"
B = "bbbbbbbb-0000-0000-0000-00000000000b"
C = "cccccccc-0000-0000-0000-00000000000c"
REQ = "ffffffff-0000-0000-0000-0000000000ff"   # запрошенный guid объекта A

HEADER = ("ДатаСеанса;GuidCRM;GuidCRMЗапрашиваемый;GuidCRMNew;ВидОбъекта;ТипСобытия;"
          "МестоВозникновения;ДополнительныйПараметр;ТекстСообщения")
INN = '"Ошибка при вызове метода контекста {Модуль(12)}: Контрольное число для ИНН"'
DAY15 = [
    f"15.09.2026 10:00:00;{A};{REQ};;Контрагенты;Создание;;;",
    f"15.09.2026 10:00:00;{A};;;Контрагенты;Ошибка;Проверка;;{INN}",   # то же время — порядок по строке
    f"2026-09-15 11:00:00;{B};;;Контрагенты;Создание;;;",
    f"2026-09-15T11:00:05;{B};;;Контрагенты;Запись;;;",
    f"15.09.2026 12:00;{C};;;Сделки;Создание;;;",
    f"15.09.2026 12:00;{C};;;Сделки;Ошибка;;;Не указано поле [Сумма]",
    f"15.09.2026 12:00;{C};;;Сделки;Ошибка;;;Не указано поле [Сумма]",   # повтор сообщения
    f"кривая дата;{C};;;Сделки;Ошибка;;;Не указано поле [Сумма]",        # день — из папки
]
DAY16 = [
    f"16.09.2026 09:00:00;{A};;;Контрагенты;Создание;;;",
    f"16.09.2026 09:00:00;{A};;;Контрагенты;Запись;;;Создана Заявка на создание НСИ",
]


def _write_day(root, day, lines):
    folder = root / str(day.year) / f"{day.year}-{day.month:02d}" / day.isoformat()
    folder.mkdir(parents=True)
    f = folder / "log.csv"
    f.write_text("\n".join([HEADER, *lines]) + "\n", encoding="utf-8")
    return str(f)


@pytest.fixture(scope="module")
def dwh(tmp_path_factory):
    from sqlalchemy import text

    from log_check_agent.etl import dwh_utils as dwu
    from log_check_agent.etl import load_crm_logs as lcl
    from log_check_agent.etl.stg_crm import ensure_stg, rebuild_period

    engine = dwu.connect_to_dwh()
    with engine.begin() as conn:
        conn.execute(text("drop schema if exists stg cascade; drop schema if exists raw cascade"))

    root = tmp_path_factory.mktemp("share")
    lost = {}
    for day, lines in ((date(2026, 9, 15), DAY15), (date(2026, 9, 16), DAY16)):
        raw = lcl.extract([_write_day(root, day, lines)])
        lost[day] = raw.attrs.get("lost_rows")
        df = lcl.transform(raw)
        loaded = lcl.load_day(df, day, engine=engine)["loaded"]
        lcl.verify_day(day, loaded, engine=engine)
    ensure_stg(engine)
    ensure_stg(engine)          # DDL идемпотентен
    rebuild_period(engine, date(2026, 9, 15), date(2026, 9, 17), ensure=False)
    return {"engine": engine, "lost": lost}


@pytest.fixture(autouse=True)
def no_trained_model(tmp_path, monkeypatch):
    from log_check_agent import config
    from log_check_agent.errors import classifier
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    classifier.reload()


def test_load_counts_every_row(dwh):
    assert dwh["lost"] == {date(2026, 9, 15): 0, date(2026, 9, 16): 0}


def test_status_is_by_last_attempt_in_period(dwh):
    from log_check_agent.crm_data import get_status_overview
    day15 = get_status_overview("2026-09-15", "2026-09-15")
    # почему застряли: категория последней ошибки (правила) или её текст
    assert dict(day15["top_reasons"]) == {"ИНН: не прошло контрольное число": 1, "Не указано поле [Сумма]": 1}
    assert day15["flow"]["total"]["objects"] == 3
    assert day15["unique_objects"] == 3
    assert {k: v["objects"] for k, v in day15["categories"].items()} == \
        {"success": 1, "fixed": 0, "error": 2, "other": 0}

    both = get_status_overview("2026-09-15", "2026-09-16")
    assert {k: v["objects"] for k, v in both["categories"].items()} == \
        {"success": 1, "fixed": 1, "error": 1, "other": 0}

    # 16-го у A только успешные события: в этом периоде он «Успешно»
    day16 = get_status_overview("2026-09-16", "2026-09-16")
    assert day16["unique_objects"] == 1 and day16["categories"]["success"]["objects"] == 1


def test_crm_errors_and_top(dwh):
    from log_check_agent.crm_data import get_crm_errors, get_top_errors
    res = get_crm_errors("2026-09-15", "2026-09-16")
    assert res["total_objects"] == 1 and res["sample_guids"] == [C]
    assert res["fixed_objects"] == 1
    assert res["top_missing_fields"] == [("Сумма", 1)]

    top = get_top_errors("2026-09-15", "2026-09-16", source="messages")
    assert top["total_objects_with_errors"] == 2     # в том числе исправленный A
    assert {t["error"]: t["objects"] for t in top["top"]} == \
        {"Контрольное число для ИНН": 1, "Не указано поле [Сумма]": 1}


def test_object_case_order_and_any_guid(dwh):
    from log_check_agent.crm_data import get_object_details
    from log_check_agent.render import render_combined
    res = get_object_details(A)
    assert [e["event"] for e in res["events_timeline"]] == ["Создание", "Ошибка", "Создание", "Запись"]
    assert res["status"] == "Исправлено" and res["total_errors"] == 1
    assert res["requested_guid"] is None
    text = render_combined([("get_object_details", {"guid": A}, res)])
    assert "2 попытки" in text and "Заключение: нарушения устранены" in text

    by_req = get_object_details(REQ.upper())
    assert by_req["guid"] == A and by_req["requested_guid"] == REQ.upper()
    assert get_object_details("00000000-0000-0000-0000-000000000001")["error"].endswith("не найден")


def test_nsi_log_counts_real_messages(dwh):
    from log_check_agent.crm_data import classify_log_errors
    res = classify_log_errors("2026-09-15", "2026-09-16")
    # сообщения с текстом: ИНН, 3 × «Не указано поле», заявка; события без текста не в счёт
    assert res["total_messages"] == 5
    assert res["unclassified_messages"] == 3
    assert res["objects_with_request"] == 1


def test_error_stats_use_same_period(dwh):
    from log_check_agent.errors.stats import aggregate, fetch
    totals, rows, _, truncated = fetch("2026-09-15", "2026-09-16")
    assert not truncated
    assert {t["object_type"]: (t["records"], t["objects"], t["errors"]) for t in totals} == \
        {"Контрагенты": (6, 2, 1), "Сделки": (4, 1, 3)}
    deals = next(b for b in aggregate(totals, rows)["by_type"] if b["object_type"] == "Сделки")
    # «Не указано поле [Сумма]» трижды у одного объекта: одна разная ошибка, повтор ×3
    assert (deals["total_messages"], deals["unique_errors"], deals["err_repeat_max"]) == (3, 1, 3)
    # день события «кривой даты» взят из папки: 15-е, а не выпал из периода
    totals15, _, _, _ = fetch("2026-09-15", "2026-09-15")
    assert {t["object_type"]: t["records"] for t in totals15} == {"Контрагенты": 4, "Сделки": 4}


def test_old_stg_without_src_row_gets_column(dwh):
    """База, собранная старой версией: колонки src_row нет — отчёт не должен падать."""
    from sqlalchemy import text

    from log_check_agent import db
    from log_check_agent.crm_data import get_object_details
    with dwh["engine"].begin() as conn:
        conn.execute(text("drop view if exists stg.v_crm_object_status cascade"))
        conn.execute(text("alter table stg.crm_log_events drop column src_row"))
    db._migrated = False
    res = get_object_details(A)
    assert res["status"] == "Исправлено" and res["total_events"] == 4


def test_flow_stats_total_and_by_day(dwh):
    from log_check_agent.flow import get_flow_stats
    res = get_flow_stats("2026-09-15", "2026-09-16")
    t = {r["object_type"]: r for r in res["by_type"]}
    k = t["Контрагенты"]
    assert (k["objects"], k["ok"], k["fixed"], k["failed"]) == (2, 1, 1, 0)
    assert (k["events"], k["errors"], k["error_objects"]) == (6, 1, 1)
    assert (k["request_events"], k["requests"]) == (1, 1)
    assert (k["max_attempts"], k["avg_attempts"], k["first_try_pct"]) == (2, 1.5, 50)
    # A: первая ошибка 15.09 10:00, первое успешное событие после неё — 16.09 09:00
    assert (k["fix_avg_h"], k["fix_median_h"], k["fix_max_h"], k["failed_before_fix"]) == (23.0, 23.0, 23.0, 1.0)
    d = t["Сделки"]
    assert (d["objects"], d["failed"], d["errors"], d["fix_avg_h"]) == (1, 1, 3, None)
    assert res["total"]["objects"] == 3 and res["total"]["fix_avg_h"] == 23.0

    by_day = get_flow_stats("2026-09-15", "2026-09-16", by="day")
    days = {x["day"]: x["total"] for x in by_day["days"]}
    # 15-го A ещё в ошибке, 16-го — только успешные события A
    assert (days["2026-09-15"]["objects"], days["2026-09-15"]["failed"]) == (3, 2)
    assert (days["2026-09-16"]["objects"], days["2026-09-16"]["ok"]) == (1, 1)
    assert by_day["total"]["objects"] == 3          # за период A считается один раз
