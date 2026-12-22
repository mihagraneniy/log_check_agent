"""Проверка окружения перед запуском: python -m log_check_agent --check-env.

Ничего не меняет. Печатает по строке на проверку; код возврата 1, только если
не работает обязательное (DWH или ни одной модели) — без шары и локальной модели
агент работает, но без догрузки / без выбора локальной.
"""

import os
import re

from . import config

OK, WARN, FAIL = "OK  ", "WARN", "FAIL"


def _safe(e):
    """Текст ошибки без хостов, IP и паролей — его могут скопировать в чат."""
    s = str(e).splitlines()[0] if str(e) else type(e).__name__
    s = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "<ip>", s)
    s = re.sub(r'(?i)(host|password|user)\s*=\s*\S+', r"\1=<скрыто>", s)
    s = re.sub(r'"[^"]*"', '"…"', s)
    return f"{type(e).__name__}: {s}"[:200]


def check_dwh():
    missing = [n for n in ("DWH_USER", "DWH_PASSWORD", "DWH_HOST", "DWH_PORT", "DWH_DB") if not os.getenv(n)]
    if missing:
        return FAIL, "DWH", "не заданы " + ", ".join(missing)
    try:
        from .etl.freshness import get_freshness
        fr = get_freshness()
    except Exception as e:  # noqa: BLE001
        return FAIL, "DWH", "нет подключения — " + _safe(e)
    parts = []
    for layer in ("raw", "stg"):
        f = fr.get(layer) or {}
        parts.append(f"{layer} по {f['max_date']}" if f.get("max_date") else f"{layer} пуст или нет таблицы")
    return OK, "DWH", "подключение есть; " + ", ".join(parts)


def check_share():
    from .etl.load_crm_logs import LOGS_ROOT
    if not LOGS_ROOT:
        return WARN, "Шара", "CRM_LOGS_ROOT не задан — догрузка работать не будет"
    try:
        years = sorted(n for n in os.listdir(LOGS_ROOT) if re.fullmatch(r"\d{4}", n))
    except OSError as e:
        return WARN, "Шара", "недоступна — " + _safe(e) + ". Догрузка работать не будет"
    if not years:
        return WARN, "Шара", "доступна, но папок ГГГГ в корне нет — проверьте CRM_LOGS_ROOT"
    return OK, "Шара", f"доступна, годы: {', '.join(years[-3:])}"


def check_litellm(call=True):
    from .settings import litellm_status
    ok, why = litellm_status()
    if not ok:
        return WARN, "LiteLLM", why
    if not call:
        return OK, "LiteLLM", f"настроен ({config.LITELLM_MODEL})"
    try:
        from .llm import build_litellm
        build_litellm().invoke("Ответь одним словом: ок")
    except Exception as e:  # noqa: BLE001
        return WARN, "LiteLLM", "не отвечает — " + _safe(e)
    return OK, "LiteLLM", f"отвечает ({config.LITELLM_MODEL})"


def check_local():
    from .local_llm import local_status
    ok, why = local_status()
    if ok:
        return OK, "Локальная модель", os.path.basename(config.LOCAL_MODEL_PATH)
    return WARN, "Локальная модель", why


def check_classifier():
    try:
        import sklearn  # noqa: F401
    except ImportError:
        return FAIL, "Классификатор", "не установлен scikit-learn"
    from .errors.classifier import status
    st = status()
    meta = st.get("meta") or {}
    if st["trained"]:
        return OK, "Классификатор", f"обучен {meta.get('trained_at', '?')[:16]}, ручных меток {st['labels']}"
    return OK, "Классификатор", "не обучен — пока только правила (обучить на вкладке «Ошибки»)"


def run(call_llm=True):
    rows = [check_dwh(), check_share(), check_litellm(call_llm), check_local(), check_classifier()]
    width = max(len(r[1]) for r in rows)
    for level, name, text in rows:
        print(f"[{level}] {name:<{width}}  {text}")
    by = {r[1]: r[0] for r in rows}
    no_model = by["LiteLLM"] != OK and by["Локальная модель"] != OK
    if no_model:
        print("Нет ни одной рабочей модели — агент не сможет отвечать.")
    return 1 if FAIL in by.values() or no_model else 0
