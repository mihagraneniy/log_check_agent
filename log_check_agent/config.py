"""Настройки: переменные окружения (.env) и лимиты агента."""

import os

from dotenv import load_dotenv

load_dotenv()


def _int_env(name, default):
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


# ---------------- LLM (LiteLLM-прокси, OpenAI-совместимый API) ----------------
LITELLM_BASE_URL = os.getenv("LITELLM_BASE_URL", "").strip()
LITELLM_API_KEY = os.getenv("LITELLM_API_KEY", "").strip()
LITELLM_MODEL = os.getenv("LITELLM_MODEL", "local/DeepSeek-V4.1-Flash").strip()
LLM_TIMEOUT = _int_env("LLM_TIMEOUT", 120)
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.2"))
# Путь к корпоративному корневому сертификату, если прокси на внутреннем CA
LLM_CA_BUNDLE = os.getenv("LLM_CA_BUNDLE", "").strip()

# ---------------- Лимиты агента ----------------
MAX_TOOL_CALLS = 4            # максимум запросов к БД на один вопрос
MAX_HISTORY_MESSAGES = 10     # сколько последних сообщений держать в контексте
MAX_MSG_CHARS = 1200          # обрезка длинных сообщений в истории
MAX_EVENTS_SHOWN = 40         # сколько событий хронологии показывать
WRAP_WIDTH = 100              # ширина строки при выводе
MAX_COMBOS_SHOWN = 10         # сколько комбинаций ошибок показывать
MAX_COMBO_ITEMS = 4           # сколько элементов комбинации показывать
SMALLTALK_MAX_TOKENS = 300    # короткий small talk
MAX_LOG_ROWS = 500_000        # предохранитель для классификации лога
