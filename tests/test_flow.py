"""Поток в интеграцию: доклад и маршрутизация вопросов (без БД)."""

from log_check_agent.guards import guess_tools
from log_check_agent.render import render_combined


def _t(name, objects, ok, fixed, failed, requests=0):
    return {"object_type": name, "objects": objects, "events": objects * 3,
            "errors": fixed + failed, "ok": ok, "fixed": fixed, "failed": failed, "requests": requests}


def test_render_flow_by_day():
    types = [_t("Контрагенты", 120, 100, 5, 15, 80), _t("Сделки", 40, 40, 0, 0)]
    res = {
        "filters": {"date_from": "2026-09-15", "date_to": "2026-09-16", "object_type": None},
        "by": "day", "by_type": types,
        "total": _t("Всего", 160, 140, 5, 15, 80),
        "days": [{"day": "2026-09-15", "types": [_t("Контрагенты", 70, 60, 2, 8)],
                  "total": _t("Всего", 70, 60, 2, 8)}],
        "truncated_days": False,
    }
    text = render_combined([("get_flow_stats", {}, res)])
    assert "поток в интеграцию с 2026-09-15 по 2026-09-16" in text
    assert "Всего: 160 объект(ов)" in text
    assert "Контрагенты  120 об. · ✅ 100 🔧 5 ❌ 15 · заявок НСИ 80 (12% в ошибке)" in text
    assert "15.09.2026: 70 об., ❌ 8 — Контрагенты 70 (❌8)" in text
    assert "больше всего застрявших — Контрагенты (15 из 120)" in text


def test_render_flow_empty():
    res = {"filters": {"date_from": "2026-09-15", "date_to": "2026-09-15"}, "by_type": [],
           "total": _t("Всего", 0, 0, 0, 0), "days": []}
    assert "Объектов за период не поступало." in render_combined([("get_flow_stats", {}, res)])


def test_guess_tools_routes_flow():
    calls, _ = guess_tools("что отдали в интеграцию за 15.09.2026")
    assert [n for n, _ in calls] == ["get_flow_stats"]
    assert calls[0][1]["by"] == "total" and calls[0][1]["date_from"] == "2026-09-15"

    calls, _ = guess_tools("поток по дням за сентябрь 2026")
    assert calls[0] == ("get_flow_stats", {"date_from": "2026-09-01", "date_to": "2026-09-30", "by": "day"})
