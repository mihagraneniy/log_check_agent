"""Локальная GGUF-модель через llama_cpp (как в crm_cli) с интерфейсом чат-модели LangChain.

Агенту нужны только invoke(messages), bind(**kw) и bind_tools(tools). Маленькие
локальные модели нативный tool calling держат плохо, поэтому bind_tools ничего
не привязывает: агент для такой модели берёт текстовый промпт со строками «TOOL: {...}»
(supports_native_tools = False), а недобранное закрывает regex-фолбэк.
"""

import os
import threading

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from . import config

_ROLES = ((SystemMessage, "system"), (HumanMessage, "user"), (AIMessage, "assistant"))
STOP = ["\nПользователь", "\nUser"]


def to_llama_messages(messages):
    out = []
    for m in messages:
        role = next((r for cls, r in _ROLES if isinstance(m, cls)), "user")
        content = m.content if isinstance(m.content, str) else str(m.content)
        out.append({"role": role, "content": content})
    return out


class LocalChatModel:
    supports_native_tools = False

    def __init__(self, llama=None, model_path=None):
        self.model_path = model_path or config.LOCAL_MODEL_PATH
        self._llama = llama
        self._lock = threading.Lock()   # llama_cpp не потокобезопасен, а FastAPI — пул потоков

    def _model(self):
        if self._llama is None:
            from llama_cpp import Llama          # тяжёлый импорт — только при первом вызове
            self._llama = Llama(
                model_path=self.model_path,
                n_ctx=config.LOCAL_N_CTX,
                n_gpu_layers=config.LOCAL_N_GPU_LAYERS,
                n_threads=config.LOCAL_N_THREADS,
                verbose=False,
            )
        return self._llama

    def complete(self, messages, max_tokens=None):
        with self._lock:
            resp = self._model().create_chat_completion(
                messages=to_llama_messages(messages),
                temperature=config.LLM_TEMPERATURE,
                max_tokens=max_tokens or config.LOCAL_MAX_TOKENS,
                stop=STOP,
            )
        return AIMessage(content=resp["choices"][0]["message"].get("content") or "")

    def invoke(self, messages, **kwargs):
        return self.complete(messages)

    def bind_tools(self, tools, **kwargs):
        return self

    def bind(self, max_tokens=None, **kwargs):
        return _Bound(self, max_tokens)


class _Bound:
    """Та же модель с другим max_tokens (для короткого small talk)."""

    supports_native_tools = False

    def __init__(self, model, max_tokens):
        self.model, self.max_tokens = model, max_tokens

    def invoke(self, messages, **kwargs):
        return self.model.complete(messages, self.max_tokens)


_shared = None
_shared_lock = threading.Lock()


def local_status():
    """(доступна ли, почему нет) — без загрузки модели."""
    import importlib.util
    if not config.LOCAL_MODEL_PATH:
        return False, "не задан LOCAL_MODEL_PATH"
    if not os.path.isfile(config.LOCAL_MODEL_PATH):
        return False, "файл модели не найден"
    if importlib.util.find_spec("llama_cpp") is None:
        return False, "не установлен llama-cpp-python (requirements-local.txt)"
    return True, None


def build_local_llm():
    """Одна загруженная модель на процесс: загрузка GGUF — десятки секунд."""
    global _shared
    ok, reason = local_status()
    if not ok:
        raise RuntimeError(f"Локальная модель недоступна: {reason}")
    with _shared_lock:
        if _shared is None:
            _shared = LocalChatModel()
        return _shared
