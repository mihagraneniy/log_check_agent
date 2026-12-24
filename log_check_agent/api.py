"""HTTP API для фронтенда: один вопрос — один ответ, без истории диалога.

Запуск: F5 в VS Code или uvicorn log_check_agent.api:app --port 8000   (один воркер: состояние
догрузки живёт в процессе; --workers > 1 и --reload для прод-режима не подходят)
"""

import logging
import os
import threading
from typing import Literal
from datetime import date
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .agent import CrmAgent
from .etl import catchup
from .etl.freshness import stale_for
from . import settings

log = logging.getLogger(__name__)

app = FastAPI(title="log_check_agent", version="0.3.0")


class _ApiPrefix:
    """/api/ask и /ask — одно и то же: фронт (статика с того же адреса) ходит на /api/*."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            p = scope["path"]
            if p == "/api" or p.startswith("/api/"):
                scope = {k: v for k, v in scope.items() if k != "raw_path"}
                scope["path"] = p[4:] or "/"
        await self.inner(scope, receive, send)


app.add_middleware(_ApiPrefix)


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


# ---------------- Классификатор ошибок ----------------
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"


class PeriodRequest(BaseModel):
    date_from: str | None = Field(default=None, pattern=DATE_PATTERN)
    date_to: str | None = Field(default=None, pattern=DATE_PATTERN)
    object_type: str | None = Field(default=None, max_length=50)


class StatsRequest(PeriodRequest):
    errors_only: bool = True


class RenameRequest(BaseModel):
    category: str = Field(min_length=1, max_length=100)
    new_name: str = Field(min_length=1, max_length=100)


class FlowRequest(PeriodRequest):
    by: Literal["total", "day"] = "total"


class LabelRequest(BaseModel):
    template: str = Field(min_length=1, max_length=400)
    category: str = Field(min_length=1, max_length=100)


class DescribeItem(BaseModel):
    category: str = Field(min_length=1, max_length=100)
    samples: list[str] = Field(default_factory=list, max_length=5)


class DescribeRequest(BaseModel):
    items: list[DescribeItem] = Field(min_length=1, max_length=20)
    force: bool = False        # перегенерировать уже описанные


_train_lock = threading.Lock()


@app.get("/errors/model")
def errors_model() -> dict:
    from .errors.classifier import status
    return status()


@app.post("/errors/train")
def errors_train(req: PeriodRequest) -> dict:
    """Обучение на сообщениях stg за период (по умолчанию — за всё время)."""
    from .errors import classifier
    if not _train_lock.acquire(blocking=False):
        raise HTTPException(409, "Обучение уже идёт")
    try:
        try:
            counts = classifier.fetch_message_counts(req.date_from, req.date_to, req.object_type)
        except Exception as e:  # noqa: BLE001
            log.warning("Не удалось прочитать сообщения для обучения: %s", e)
            raise HTTPException(503, "Хранилище недоступно") from None
        try:
            meta = classifier.train(counts, period=req.model_dump())
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return {**classifier.status(), "meta": meta}
    finally:
        _train_lock.release()


@app.post("/errors/stats")
def errors_stats(req: StatsRequest) -> dict:
    from .errors.stats import get_error_stats
    from .errors.store import get_descriptions
    try:
        res = get_error_stats(req.date_from, req.date_to, req.object_type, req.errors_only)
    except Exception as e:  # noqa: BLE001
        log.warning("Статистика ошибок не получена: %s", e)
        raise HTTPException(503, "Хранилище недоступно") from None
    res["descriptions"] = get_descriptions()
    return res


@app.post("/flow")
def flow_stats(req: FlowRequest) -> dict:
    """Поток в интеграцию: объекты по типам за период или по дням."""
    from .flow import get_flow_stats
    try:
        return get_flow_stats(req.date_from, req.date_to, req.object_type, req.by)
    except Exception as e:  # noqa: BLE001
        log.warning("Поток не получен: %s", e)
        raise HTTPException(503, "Хранилище недоступно") from None


@app.post("/errors/describe")
def errors_describe(req: DescribeRequest) -> dict:
    """Описания категорий выбранной моделью (той же, что отвечает на вопросы)."""
    from .errors.describe import ensure
    provider = settings.get_provider()
    try:
        llm = _llm(provider)
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from None
    got = ensure(llm, [(i.category, i.samples) for i in req.items],
                 settings.model_label(provider), limit=len(req.items), force=req.force)
    return {"descriptions": got, "model": settings.model_label(provider)}


@app.post("/errors/clusters/rename")
def errors_cluster_rename(req: RenameRequest) -> dict:
    """Переименовать автокатегорию или влить её в существующую категорию."""
    from .errors import classifier, store
    try:
        store.rename_cluster(req.category, req.new_name)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    classifier.reload()
    return classifier.status()


@app.get("/errors/labels")
def errors_labels() -> dict:
    from .errors.store import list_labels
    return {"labels": list_labels()}


@app.post("/errors/labels")
def errors_label_add(req: LabelRequest) -> dict:
    from .errors import classifier, store
    n = store.set_label(req.template, req.category)
    classifier.reload()        # разметка действует сразу, даже без переобучения
    return {"labels": n}


@app.delete("/errors/labels")
def errors_label_delete(template: str) -> dict:
    from .errors import classifier, store
    removed = store.delete_label(template)
    classifier.reload()
    return {"removed": removed}


# ---------------- Веб-интерфейс ----------------
# Статическая сборка фронта (frontend → npm run webui → webui/). Монтируется последней:
# всё, что не API, — файлы интерфейса. В Docker путь задаёт WEBUI_DIR.
WEBUI_DIR = os.getenv("WEBUI_DIR") or str(Path(__file__).resolve().parent.parent / "webui")
if os.path.isfile(os.path.join(WEBUI_DIR, "index.html")):
    from fastapi.staticfiles import StaticFiles

    class _WebUI(StaticFiles):
        """Страницы всегда сверяются с сервером (после git pull видна новая версия без Ctrl+F5),
        а файлы из _next/static с хешем в имени кешируются навсегда."""

        async def get_response(self, path, scope):
            resp = await super().get_response(path, scope)
            if path.startswith("_next/static/"):
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            else:
                resp.headers["Cache-Control"] = "no-cache"
            return resp

    app.mount("/", _WebUI(directory=WEBUI_DIR, html=True), name="webui")
else:
    log.warning("Нет собранного интерфейса в %s — доступен только API", WEBUI_DIR)
