"""API без сети и БД: модель — заглушка, запросы к DWH и догрузка подменены."""

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from log_check_agent import api, crm_data
from log_check_agent.etl import catchup
from tests.test_agent import FakeLLM

FRESH = {"today": "2026-12-22",
         "raw": {"exists": True, "min_date": "2026-09-01", "max_date": "2026-12-21", "rows_last_day": 5},
         "stg": {"exists": True, "min_date": "2026-09-01", "max_date": "2026-12-21", "rows_last_day": 5}}


class FakeRunner:
    def __init__(self):
        self.started, self._running = [], False

    def running(self):
        return self._running

    def in_cooldown(self):
        return False

    def start(self, date_to=None, reason=""):
        if self._running:
            raise catchup.AlreadyRunning()
        self.started.append(date_to)
        self._running = True
        return {"status": "running", "stages": [], "days": []}

    def status(self):
        return {"status": "running"} if self._running else None


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    runner = FakeRunner()
    monkeypatch.setattr(api, "_freshness", lambda: FRESH)
    monkeypatch.setattr(catchup, "runner", runner)
    monkeypatch.setattr(api, "_llm", lambda: FakeLLM(AIMessage(content="")))
    monkeypatch.setattr(crm_data, "get_crm_errors", lambda *a, **k: {
        "filters": {}, "total_rows": 0, "message": "записей не найдено"})
    return runner


def test_ask_returns_report_and_tools(offline):
    r = TestClient(api.app).post("/ask", json={"question": "ошибки за 15.09.2026"})
    assert r.status_code == 200
    body = r.json()
    assert body["tools"] == ["get_crm_errors"]
    assert body["grounded"] is True
    assert "записей не найдено" in body["answer"]
    assert body["notice"] is None and offline.started == []    # данные есть — не грузим


def test_ask_beyond_stg_starts_catchup(offline, monkeypatch):
    fresh = {**FRESH, "stg": {**FRESH["stg"], "max_date": "2026-09-10"}}
    monkeypatch.setattr(api, "_freshness", lambda: fresh)
    body = TestClient(api.app).post("/ask", json={"question": "ошибки за 15.09.2026"}).json()
    assert body["load_started"] is True
    assert offline.started == ["2026-09-15"]
    assert "2026-09-10" in body["notice"]
    # второй вопрос, пока идёт загрузка, вторую не запускает
    body = TestClient(api.app).post("/ask", json={"question": "ошибки за 15.09.2026"}).json()
    assert body["load_started"] is False and "уже идёт" in body["notice"]


def test_ask_without_history_between_requests(monkeypatch):
    llm = FakeLLM(AIMessage(content=""))
    monkeypatch.setattr(api, "_llm", lambda: llm)
    client = TestClient(api.app)
    client.post("/ask", json={"question": "Привет"})
    seen = []
    llm.invoke = lambda messages: seen.append(messages) or AIMessage(content="Ок.")
    client.post("/ask", json={"question": "Кто такой Пушкин?"})
    # system + текущий вопрос: прошлый «Привет» в контекст не попал
    assert len(seen[0]) == 2


def test_freshness_and_load_endpoints(offline):
    client = TestClient(api.app)
    fr = client.get("/freshness").json()
    assert fr["stg"]["max_date"] == "2026-12-21" and fr["job"] is None
    assert client.post("/load", json={}).json()["job"]["status"] == "running"
    assert client.post("/load", json={}).status_code == 409
    assert client.get("/load").json()["job"]["status"] == "running"


def test_freshness_db_down(monkeypatch):
    def boom():
        raise ConnectionError("db down")
    monkeypatch.setattr(api, "_freshness", boom)
    assert TestClient(api.app).get("/freshness").status_code == 503


def test_empty_question_rejected():
    assert TestClient(api.app).post("/ask", json={"question": ""}).status_code == 422
