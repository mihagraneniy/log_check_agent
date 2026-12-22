"""API без сети и БД: модель — заглушка, запросы к DWH подменены."""

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from log_check_agent import api, crm_data
from tests.test_agent import FakeLLM


def test_ask_returns_report_and_tools(monkeypatch):
    monkeypatch.setattr(api, "_llm", lambda: FakeLLM(AIMessage(content="")))
    monkeypatch.setattr(crm_data, "get_crm_errors", lambda *a, **k: {
        "filters": {}, "total_rows": 0, "message": "записей не найдено"})
    r = TestClient(api.app).post("/ask", json={"question": "ошибки за 15.09.2026"})
    assert r.status_code == 200
    body = r.json()
    assert body["tools"] == ["get_crm_errors"]
    assert body["grounded"] is True
    assert "записей не найдено" in body["answer"]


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


def test_empty_question_rejected():
    assert TestClient(api.app).post("/ask", json={"question": ""}).status_code == 422
