from log_check_agent.render import build_processing_pipeline, render_combined

GUID = "d2eff3b3-cabe-ef11-ae86-0050560a4ee2"

EVENTS = [
    {"t": "2026-09-15T10:00:00", "event": "Создание", "severity": "info"},
    {"t": "2026-09-15T10:00:00", "event": "Проверка", "field": "ИНН",
     "message": "Ошибка при вызове метода контекста {Модуль(12)}: Контрольное число для ИНН",
     "severity": "error", "_ingest_date": "2026-09-15", "_src_row": 7},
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
    assert text.startswith("Докладываю по делу: контрагент")
    assert "Установлено: объект обработан, но по пути были нарушения." in text
    assert "Последнее действие — «Загружено», 16.09.2026 09:00." in text
    assert "4 события, нарушений: 1." in text
    assert "Ретроспектива: 2 попытки — ✅ 1, ❌ 1 (15.09.2026 10:00)." in text
    assert "Попытка 1 (15.09.2026 10:00): Создание → ❌ Проверка" in text
    assert "↳ поле ИНН: Контрольное число для ИНН" in text
    assert "Попытка 2 (16.09.2026 09:00): Создание → Загружено ✅" in text
    assert "Заключение: нарушения устранены" in text


def test_object_details_clean_and_failed():
    clean = dict(DETAILS, total_errors=0, error_summary=[], affected_fields=[],
                 events_timeline=[EVENTS[2], EVENTS[3]], total_events=2)
    text = render_combined([("get_object_details", {"guid": GUID}, clean)])
    assert "нарушений не выявлено" in text and "Ретроспектива: 1 попытка, все прошли ✅." in text
    assert "Заключение: претензий к объекту нет. Дело закрыть." in text

    failed = dict(DETAILS, events_timeline=EVENTS[:2], total_events=2)
    text = render_combined([("get_object_details", {"guid": GUID}, failed)])
    assert "Установлено: объект обработку НЕ прошёл." in text
    assert "застрял на шаге «Проверка» (поле ИНН: Контрольное число для ИНН)" in text

    text = render_combined([("get_object_details", {"guid": GUID}, {"error": "Объект не найден"})])
    assert "В деле не значится" in text


def test_object_details_folds_repeated_attempts():
    """300 одинаковых срывов вперемешку с 301 успехом не должны давать 600 строк."""
    bad = [EVENTS[0], EVENTS[1]]
    good = [EVENTS[2], EVENTS[3]]
    timeline = bad * 150 + good * 151 + bad * 150
    res = dict(DETAILS, events_timeline=timeline, total_events=len(timeline), total_errors=300)
    text = render_combined([("get_object_details", {"guid": GUID}, res)])
    assert "Ретроспектива: 451 попытка — ✅ 151, ❌ 300" in text
    assert "Чаще всего срывалось на: поле ИНН: Контрольное число для ИНН — 300 раз." in text
    assert "Попытки 1–150" in text and "×150" in text
    assert "Попытки 151–301" in text and "×151" in text
    assert "Попытки 302–451" in text
    assert text.count("Попытк") <= 8 and len(text.splitlines()) < 40


def test_object_details_diagnostic():
    text = render_combined([("get_object_details", {"guid": GUID}, DETAILS)], mode="diagnostic")
    assert text.startswith("OBJECT DIAGNOSTICS")
    assert "MISSING_FIELDS:" in text and "КПП" in text
    assert "src=2026-09-15#7" in text


def test_combined_sections_and_not_found():
    executed = [
        ("get_crm_errors", {}, {"total_rows": 0, "filters": {}, "message": "записей не найдено"}),
        ("get_object_details", {"guid": GUID}, {"error": "Объект не найден"}),
    ]
    text = render_combined(executed)
    assert "Раздел 1" in text and "Раздел 2" in text


def test_overview_for_management():
    """Обстановка: итог с оценкой, где застряло, причины, скорость, вывод."""
    res = {
        "filters": {"date_from": "2026-12-23", "date_to": "2026-12-23", "object_type": None},
        "unique_objects": 605,
        "categories": {"success": {"objects": 548}, "fixed": {"objects": 24},
                       "error": {"objects": 33}, "other": {"objects": 0}},
        "by_object_type": [
            {"object_type": "Контрагенты", "status": "Успешно", "objects": 360},
            {"object_type": "Контрагенты", "status": "Исправлено", "objects": 21},
            {"object_type": "Контрагенты", "status": "Ошибка", "objects": 31},
            {"object_type": "Сделки", "status": "Успешно", "objects": 188},
            {"object_type": "Сделки", "status": "Исправлено", "objects": 3},
            {"object_type": "Сделки", "status": "Ошибка", "objects": 2},
        ],
        "top_reasons": [("ИНН: не прошло контрольное число", 18), ("Не указано поле [Сумма]", 9)],
        "flow": {"total": {"max_attempts": 7, "avg_attempts": 1.3, "fix_avg_h": 5.2, "fix_median_h": 2.0}},
    }
    text = render_combined([("get_status_overview", {}, res)])
    assert text.startswith("Докладываю обстановку за 23.12.2026.")
    assert "ИТОГ: требует внимания." in text
    assert "Поступило объектов: 605." in text
    assert "Прошли: 572 (95%) — с первой попытки 548, после исправления 24." in text
    assert "Застряли: 33 (5%)." in text
    assert "• Контрагенты — 31 из 412 (8%)" in text
    assert "1. ИНН: не прошло контрольное число — 18 об." in text
    assert "ошибку исправляют в среднем за 5,2 ч (медиана 2,0 ч)" in text
    assert "• Контрагенты: поступило 412, прошло 381, застряло 31" in text
    assert "Вывод: доля застрявших заметная" in text and "Начать с: Контрагенты" in text


def test_overview_question_routes_to_summary():
    from log_check_agent.guards import guess_tools
    for q in ("Обстановка за вчера", "как дела за 15.09.2026", "сводка для руководства за неделю"):
        calls, _ = guess_tools(q)
        assert calls and calls[0][0] == "get_status_overview", q
