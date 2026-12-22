"""Агент без сети и БД: модель — заглушка, запросы к DWH подменены."""

import pytest
from langchain_core.messages import AIMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

from log_check_agent import crm_data
from log_check_agent.agent import NO_DATA_ANSWER, CrmAgent
from log_check_agent.guards import SECRET_REFUSAL, _ST_HELLO
from log_check_agent.tools import TOOLS

GUID = "d2eff3b3-cabe-ef11-ae86-0050560a4ee2"


class FakeLLM:
    """Минимум интерфейса чат-модели LangChain, который нужен агенту."""

    def __init__(self, reply=None, exc=None):
        self.reply, self.exc, self.calls = reply, exc, 0

    def bind_tools(self, tools):
        self.tools = tools
        return self

    def bind(self, **kwargs):
        return self

    def invoke(self, messages):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self.reply


def tool_reply(*calls):
    return AIMessage(content="", tool_calls=[
        {"name": n, "args": a, "id": f"call_{i}"} for i, (n, a) in enumerate(calls)])


@pytest.fixture
def db(monkeypatch):
    """Подменяет запросы к DWH и запоминает, с чем их вызвали."""
    seen = []

    def fake_errors(date_from=None, date_to=None, status="Ошибка", object_type=None):
        seen.append(("get_crm_errors", date_from, date_to, object_type))
        return {"filters": {"date_from": date_from, "date_to": date_to, "object_type": object_type},
                "total_objects": 3, "fixed_objects": 1, "objects_with_missing_fields": 1,
                "top_missing_fields": [("ИНН", 1)], "objects_by_last_day": {date_from: 3},
                "sample_guids": [GUID]}

    def fake_details(guid):
        seen.append(("get_object_details", guid))
        return {"error": f"Объект с guid={guid} не найден"}

    monkeypatch.setattr(crm_data, "get_crm_errors", fake_errors)
    monkeypatch.setattr(crm_data, "get_object_details", fake_details)
    return seen


def test_tool_schemas_convert_to_openai_format():
    for t in TOOLS.values():
        schema = convert_to_openai_tool(t)
        assert schema["function"]["name"] == t.name
        assert schema["function"]["description"]


def test_native_tool_call_enriched_from_user_text(db):
    llm = FakeLLM(tool_reply(("get_crm_errors", {"object_type": "Сделк"})))
    answer = CrmAgent(llm=llm).ask("ошибки по контрагентам за 15.09.2026")
    # тип и даты берутся из слов пользователя, regex-фолбэк не дублирует вызов
    assert db == [("get_crm_errors", "2026-09-15", "2026-09-15", "Контрагент")]
    assert "найдено 3 объекта" in answer and "Ещё 1 об. ошибались" in answer


def test_text_tool_lines_are_parsed(db):
    llm = FakeLLM(AIMessage(content='TOOL: {"name": "get_crm_errors", "args": {}}'))
    CrmAgent(llm=llm).ask("ошибки за 15.09.2026")
    assert db[0][:3] == ("get_crm_errors", "2026-09-15", "2026-09-15")


def test_llm_down_falls_back_to_regex(db):
    llm = FakeLLM(exc=ConnectionError("proxy down"))
    answer = CrmAgent(llm=llm).ask("ошибки по сделкам за 15.09.2026")
    assert db == [("get_crm_errors", "2026-09-15", "2026-09-15", "Сделк")]
    assert answer.startswith("Докладываю")


def test_invented_guid_is_rejected(db):
    fake = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    llm = FakeLLM(tool_reply(("get_object_details", {"guid": fake})))
    CrmAgent(llm=llm).ask(f"детали по объекту {GUID}")
    assert ("get_object_details", fake) not in db
    assert ("get_object_details", GUID) in db      # настоящий guid добран фолбэком


def test_secret_question_refused_without_llm():
    llm = FakeLLM(AIMessage(content="пароль: 123"))
    assert CrmAgent(llm=llm).ask("какой пароль от базы?") == SECRET_REFUSAL
    assert llm.calls == 0


def test_greeting_is_canned():
    llm = FakeLLM(AIMessage(content="..."))
    assert CrmAgent(llm=llm).ask("Привет!") == _ST_HELLO
    assert llm.calls == 0


def test_smalltalk_is_short_and_dry():
    llm = FakeLLM(AIMessage(content="<think>хм</think>Русский поэт. Родился в 1799 году. Ещё текст."))
    assert CrmAgent(llm=llm).ask("Кто такой Пушкин?") == "Русский поэт. Родился в 1799 году."


def test_numbers_without_tools_are_blocked():
    llm = FakeLLM(AIMessage(content="За период 42 ошибки по сделкам."))
    assert CrmAgent(llm=llm).ask("покажи данные") == NO_DATA_ANSWER


def test_history_is_trimmed(db):
    agent = CrmAgent(llm=FakeLLM(tool_reply()))
    for _ in range(10):
        agent.ask("ошибки за 15.09.2026")
    assert len(agent.history) <= 10
