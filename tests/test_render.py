from log_check_agent.render import build_processing_pipeline, render_combined

GUID = "d2eff3b3-cabe-ef11-ae86-0050560a4ee2"

EVENTS = [
    {"t": "2026-09-15T10:00:00", "event": "Создание", "severity": "info"},
    {"t": "2026-09-15T10:00:00", "event": "Проверка", "field": "ИНН",
     "message": "Ошибка при вызове метода контекста {Модуль(12)}: Контрольное число для ИНН",
     "severity": "error", "_row_index": 1, "_path_index": 2},
    {"t": "2026-09-16T09:00:00", "event": "Создание", "severity": "info"},
    {"t": "2026-09-16T09:00:01", "event": "Загружено", "severity": "ok"},
]

DETAILS = {
    "guid": GUID, "object_type": "Контрагенты", "status": "Успешно",
    "db_rows": 2, "db_row_time_range": ["2026-09-15", "2026-09-16"],
    "first_event": EVENTS[0]["t"], "last_event": EVENTS[-1]["t"],
    "total_events": 4, "total_errors": 1, "affected_fields": ["ИНН"],
    "missing_fields": ["КПП"],
    "error_summary": [("Контрольное число для ИНН", 1)],
    "events_timeline": EVENTS,
}


def test_pipeline_splits_attempts_on_create_and_error():
    attempts = build_processing_pipeline(EVENTS)
    assert [len(a["steps"]) for a in attempts] == [2, 2]


def test_object_details_normal():
    text = render_combined([("get_object_details", {"guid": GUID}, DETAILS)])
    assert "контрагент" in text
    assert "CURRENT STATUS: Загружено" in text
    assert "2 попыток" in text


def test_object_details_diagnostic():
    text = render_combined([("get_object_details", {"guid": GUID}, DETAILS)], mode="diagnostic")
    assert text.startswith("OBJECT DIAGNOSTICS")
    assert "MISSING_FIELDS:" in text and "КПП" in text
    assert "row=1/2" in text


def test_combined_sections_and_not_found():
    executed = [
        ("get_crm_errors", {}, {"total_rows": 0, "filters": {}, "message": "записей не найдено"}),
        ("get_object_details", {"guid": GUID}, {"error": "Объект не найден"}),
    ]
    text = render_combined(executed)
    assert "Раздел 1" in text and "Раздел 2" in text
