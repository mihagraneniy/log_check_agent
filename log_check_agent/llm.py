"""Сборка чат-модели по выбранному провайдеру: LiteLLM-прокси или локальная GGUF."""

from . import config


def build_litellm():
    from langchain_openai import ChatOpenAI

    from .settings import litellm_status

    ok, reason = litellm_status()
    if not ok:
        raise RuntimeError(f"LiteLLM недоступен: {reason} (см. .env.example)")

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


def build_llm(provider=None):
    """provider: "litellm" | "local"; по умолчанию — выбранный в настройках."""
    from .settings import get_provider

    provider = provider or get_provider()
    if provider == "local":
        from .local_llm import build_local_llm
        return build_local_llm()
    return build_litellm()
