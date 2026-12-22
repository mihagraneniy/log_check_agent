"""Модель через LiteLLM-прокси: OpenAI-совместимый API, поэтому ChatOpenAI."""

from langchain_openai import ChatOpenAI

from . import config


def build_llm():
    missing = [name for name, value in (("LITELLM_BASE_URL", config.LITELLM_BASE_URL),
                                        ("LITELLM_API_KEY", config.LITELLM_API_KEY))
               if not value]
    if missing:
        raise RuntimeError("Не заданы переменные окружения: " + ", ".join(missing)
                           + " (см. .env.example)")

    kwargs = {}
    if config.LLM_CA_BUNDLE:
        import httpx
        kwargs["http_client"] = httpx.Client(verify=config.LLM_CA_BUNDLE,
                                             timeout=config.LLM_TIMEOUT)

    return ChatOpenAI(
        model=config.LITELLM_MODEL,
        base_url=config.LITELLM_BASE_URL,
        api_key=config.LITELLM_API_KEY,
        temperature=config.LLM_TEMPERATURE,
        timeout=config.LLM_TIMEOUT,
        max_retries=1,
        **kwargs,
    )
