"""HTTP API для фронтенда: один вопрос — один ответ, без истории диалога.

Запуск: uvicorn log_check_agent.api:app --port 8000
"""

from functools import lru_cache

from fastapi import FastAPI
from pydantic import BaseModel, Field

from .agent import CrmAgent

app = FastAPI(title="log_check_agent", version="0.1.0")


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    diagnostic: bool = False   # подробная диагностика объектов (как /diag в CLI)


class AskResponse(BaseModel):
    question: str
    answer: str
    tools: list[str]           # какие инструменты отработали
    grounded: bool             # ответ собран из данных хранилища без ошибок


@lru_cache(maxsize=1)
def _llm():
    from .llm import build_llm
    return build_llm()


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/ask")
def ask(req: AskRequest) -> AskResponse:
    # Новый агент на каждый запрос: истории между вопросами нет
    agent = CrmAgent(llm=_llm(), mode="diagnostic" if req.diagnostic else "normal")
    answer = agent.ask(req.question)
    executed = agent.last_executed
    return AskResponse(
        question=req.question,
        answer=answer,
        tools=[name for name, _, _ in executed],
        grounded=bool(executed) and not any(
            isinstance(res, dict) and "error" in res for _, _, res in executed),
    )
