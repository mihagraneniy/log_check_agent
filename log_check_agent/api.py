"""HTTP API для фронтенда: один вопрос — один ответ, без истории диалога.

Запуск: uvicorn log_check_agent.api:app --port 8000   (один воркер: состояние
догрузки живёт в процессе; --workers > 1 и --reload для прод-режима не подходят)
"""

import logging
from datetime import date
from functools import lru_cache

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .agent import CrmAgent
from .etl import catchup
from .etl.freshness import stale_for
from . import settings

log = logging.getLogger(__name__)

app = FastAPI(title="log_check_agent", version="0.2.0")


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    diagnostic: bool = False   # подробная диагностика объектов (как /diag в CLI)


class AskResponse(BaseModel):
    question: str
    answer: str
    tools: list[str]           # какие инструменты отработали
    grounded: bool             # ответ собран из данных хранилища без ошибок
    notice: str | None = None  # предупреждение об актуальности данных
    load_started: bool = False # по вопросу запущена догрузка
    provider: str = "litellm"  # какой моделью отвечали: litellm | local
    model: str = ""


class LoadRequest(BaseModel):
    date_to: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


@lru_cache(maxsize=2)
def _llm(provider):
    """Модель на провайдера кешируется: локальная GGUF грузится один раз."""
    from .llm import build_llm
    return build_llm(provider)


def _freshness():
    from .etl.freshness import get_freshness
    return get_freshness()


def _requested_until(executed):
    """До какой даты нужны данные для ответа: date_to, а при открытом периоде — сегодня."""
    dates = []
    for name, args, _ in executed:
        if name == "get_object_details":
            continue
        if args.get("date_to"):
            dates.append(str(args["date_to"]))
        elif args.get("date_from"):
            dates.append(date.today().isoformat())
    return min(max(dates), date.today().isoformat()) if dates else None


def _check_and_load(executed):
    """Если данных за запрошенный период в stg ещё нет — запустить догрузку."""
    until = _requested_until(executed)
    if not until:
        return None, False
    try:
        fr = _freshness()
    except Exception as e:  # noqa: BLE001 — актуальность не должна ломать ответ
        log.warning("Не удалось проверить актуальность DWH: %s", e)
        return None, False
    if not stale_for(fr, until):
        return None, False

    stg_max = fr["stg"]["max_date"] or "—"
    base = f"Данные в хранилище (stg) есть по {stg_max}, а вопрос — по {until}."
    runner = catchup.runner
    if runner.running():
        return base + " Догрузка уже идёт — спросите снова, когда она закончится.", False
    if runner.in_cooldown():
        return base + " Недавняя догрузка новых файлов не нашла — на шаре их пока нет.", False
    try:
        runner.start(date_to=until, reason=f"вопрос по {until}")
    except Exception as e:  # noqa: BLE001
        log.warning("Догрузка не запущена: %s", e)
        return base + " Догрузку запустить не удалось — подробности на панели загрузки.", False
    return base + " Запустил догрузку — спросите снова, когда она закончится.", True


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/ask")
def ask(req: AskRequest) -> AskResponse:
    # Новый агент на каждый запрос: истории между вопросами нет
    provider = settings.get_provider()
    try:
        llm = _llm(provider)
    except RuntimeError as e:      # модель не настроена — понятный ответ фронту
        raise HTTPException(503, str(e)) from None
    agent = CrmAgent(llm=llm, mode="diagnostic" if req.diagnostic else "normal")
    answer = agent.ask(req.question)
    executed = agent.last_executed
    notice, started = _check_and_load(executed)
    return AskResponse(
        question=req.question,
        answer=answer,
        tools=[name for name, _, _ in executed],
        grounded=bool(executed) and not any(
            isinstance(res, dict) and "error" in res for _, _, res in executed),
        notice=notice,
        load_started=started,
        provider=provider,
        model=settings.model_label(provider),
    )


@app.get("/freshness")
def freshness() -> dict:
    """Актуальность локального DWH + состояние догрузки (для шапки фронта)."""
    try:
        fr = _freshness()
    except Exception as e:  # noqa: BLE001
        log.warning("Не удалось проверить актуальность DWH: %s", e)
        raise HTTPException(503, "Хранилище недоступно") from None
    fr["job"] = catchup.runner.status()
    return fr


@app.get("/load")
def load_status() -> dict:
    return {"job": catchup.runner.status()}


@app.post("/load")
def load_start(req: LoadRequest | None = None) -> dict:
    try:
        job = catchup.runner.start(date_to=req.date_to if req else None, reason="вручную")
    except catchup.AlreadyRunning:
        raise HTTPException(409, "Догрузка уже идёт") from None
    except Exception:  # noqa: BLE001 — причина уже записана в статус задачи
        return {"job": catchup.runner.status()}
    return {"job": job}


class SettingsRequest(BaseModel):
    provider: str = Field(pattern=r"^(litellm|local)$")


@app.get("/settings")
def get_settings() -> dict:
    """Текущая модель и какие доступны (с причиной, если нет)."""
    return settings.describe()


@app.put("/settings")
def put_settings(req: SettingsRequest) -> dict:
    info = {p["id"]: p for p in settings.describe()["providers"]}[req.provider]
    if not info["available"]:
        raise HTTPException(400, f"{info['title']}: {info['reason']}")
    settings.set_provider(req.provider)
    return settings.describe()
