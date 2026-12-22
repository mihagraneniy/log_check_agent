"""Локальная модель без llama_cpp: Llama подменена заглушкой."""

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from log_check_agent import crm_data
from log_check_agent.agent import CrmAgent
from log_check_agent.local_llm import LocalChatModel, to_llama_messages
from log_check_agent.text_prompt import TEXT_TOOLS_PROMPT


class FakeLlama:
    def __init__(self, content):
        self.content, self.calls = content, []

    def create_chat_completion(self, **kw):
        self.calls.append(kw)
        return {"choices": [{"message": {"content": self.content}}]}


def test_messages_converted_to_llama_roles():
    msgs = to_llama_messages([SystemMessage("s"), HumanMessage("u"), AIMessage("a")])
    assert [m["role"] for m in msgs] == ["system", "user", "assistant"]


def test_bind_sets_max_tokens_and_shares_model():
    llama = FakeLlama("ок")
    model = LocalChatModel(llama=llama)
    assert model.bind_tools([]) is model
    model.bind(max_tokens=42).invoke([HumanMessage("привет?")])
    assert llama.calls[-1]["max_tokens"] == 42
    assert llama.calls[-1]["stop"] == ["\nПользователь", "\nUser"]


def test_agent_uses_text_tool_prompt_for_local(monkeypatch):
    seen = []
    monkeypatch.setattr(crm_data, "get_crm_errors", lambda *a, **k: seen.append(a) or {
        "filters": {}, "total_rows": 0, "message": "записей не найдено"})
    llama = FakeLlama('TOOL: {"name": "get_crm_errors", "args": {"date_from": "2026-09-15"}}')
    agent = CrmAgent(llm=LocalChatModel(llama=llama))
    assert agent.native_tools is False
    answer = agent.ask("ошибки за 15.09.2026")
    assert llama.calls[0]["messages"][0]["content"] == TEXT_TOOLS_PROMPT
    assert seen and "записей не найдено" in answer
