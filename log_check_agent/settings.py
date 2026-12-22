"""Выбор модели: LiteLLM-прокси или локальная GGUF. Меняется с фронта, хранится в файле."""

import json
import logging
import os
import threading

from . import config

log = logging.getLogger(__name__)

PROVIDERS = ("litellm", "local")
_lock = threading.Lock()
_provider = None


def _load():
    try:
        with open(config.SETTINGS_FILE, encoding="utf-8") as f:
            p = json.load(f).get("provider")
        if p in PROVIDERS:
            return p
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        log.warning("Не удалось прочитать %s: %s", config.SETTINGS_FILE, e)
    return config.LLM_PROVIDER if config.LLM_PROVIDER in PROVIDERS else "litellm"


def get_provider():
    global _provider
    with _lock:
        if _provider is None:
            _provider = _load()
        return _provider


def set_provider(provider):
    global _provider
    if provider not in PROVIDERS:
        raise ValueError(f"Неизвестная модель: {provider}")
    with _lock:
        _provider = provider
        try:
            with open(config.SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump({"provider": provider}, f)
        except OSError as e:     # выбор всё равно действует до перезапуска
            log.warning("Не удалось сохранить %s: %s", config.SETTINGS_FILE, e)
    return provider


def litellm_status():
    missing = [n for n, v in (("LITELLM_BASE_URL", config.LITELLM_BASE_URL),
                              ("LITELLM_API_KEY", config.LITELLM_API_KEY)) if not v]
    return (False, "не заданы " + ", ".join(missing)) if missing else (True, None)


def describe():
    """Что показать в настройках фронта."""
    from .local_llm import local_status
    ok_l, why_l = litellm_status()
    ok_loc, why_loc = local_status()
    return {
        "provider": get_provider(),
        "providers": [
            {"id": "litellm", "title": "LiteLLM", "model": config.LITELLM_MODEL,
             "available": ok_l, "reason": why_l,
             "note": "прокси, нативный вызов инструментов"},
            {"id": "local", "title": "Локальная",
             "model": os.path.basename(config.LOCAL_MODEL_PATH) or "—",
             "available": ok_loc, "reason": why_loc,
             "note": "llama_cpp на этой машине, текстовые TOOL-строки"},
        ],
    }


def model_label(provider=None):
    provider = provider or get_provider()
    if provider == "local":
        return os.path.basename(config.LOCAL_MODEL_PATH) or "локальная"
    return config.LITELLM_MODEL
