# Агент целиком: FastAPI (API + собранный интерфейс из webui/) + LangChain + ETL + классификатор.
# WITH_LOCAL=1 — ещё и llama-cpp-python для локальной GGUF (сборка дольше).
#   docker compose build --build-arg WITH_LOCAL=0 api   — без локальной модели

FROM python:3.11-slim

ARG WITH_LOCAL=1

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/app/data \
    WEBUI_DIR=/app/webui \
    SETTINGS_FILE=/app/data/.agent_settings.json

WORKDIR /app

COPY requirements.txt requirements-local.txt ./
RUN pip install -r requirements.txt

# llama-cpp-python: сначала готовое CPU-колесо, если его нет под эту платформу — сборка
# из исходников (для неё компилятор, после установки он удаляется)
RUN if [ "$WITH_LOCAL" = "1" ]; then \
      apt-get update \
      && apt-get install -y --no-install-recommends build-essential cmake \
      && pip install -r requirements-local.txt \
           --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu \
      && apt-get purge -y build-essential cmake && apt-get autoremove -y \
      && rm -rf /var/lib/apt/lists/*; \
    fi \
 && useradd --create-home --uid 1000 app \
 && mkdir -p /app/data && chown app /app/data

COPY --chown=app log_check_agent/ log_check_agent/
COPY --chown=app webui/ webui/

USER app
EXPOSE 8000
# Один воркер: догрузка и обучение держат блокировку внутри процесса
CMD ["uvicorn", "log_check_agent.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
