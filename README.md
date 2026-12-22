# log_check_agent

Чат-агент по объектам CRM и логу НСИ в DWH. Модель работает через LiteLLM-прокси (OpenAI-совместимый API), агент построен на LangChain.
Это перенос `crm_cli` (v10 + режим `/diag` из v9) с локальной `llama_cpp`-модели на LangChain.

## Как отвечает

1. Вопросы про пароли и подключения получают отказ, модель при этом не вызывается. На small talk агент отвечает заготовкой или одной-двумя фразами модели.
2. Модель с привязанными инструментами (`bind_tools`) решает, какие срезы данных нужны.
3. Даты, периоды и тип объекта уточняются по словам пользователя. guid принимается только из сообщения пользователя.
4. Что модель не запросила, добирает regex-фолбэк. Он же отвечает, если модель недоступна.
5. Отчёт собирается из данных БД по шаблону. Цифры в нём пишет не модель.

## Инструменты

| Инструмент | Что даёт |
|---|---|
| `get_status_overview` | успешно / с ошибкой, разбивка по типам и статусам |
| `get_top_errors` | самые частые или редкие ошибки и их сочетания |
| `get_crm_errors` | записи со статусом «Ошибка» за период |
| `classify_log_errors` | лог НСИ: сколько пришло, по скольким созданы заявки, почему нет |
| `get_object_details` | пайплайн обработки объекта по guid |

## Запуск

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env   # заполнить LITELLM_* и DWH_*
.venv\Scripts\python -m log_check_agent --check-llm   # модель отвечает? tool calling работает?
.venv\Scripts\python -m log_check_agent               # чат
.venv\Scripts\python -m log_check_agent --ask "ошибки по контрагентам за сентябрь 2026"
```

Команды чата: `/diag` (подробная диагностика), `/normal`, `/reset`, `exit`. Флаг `-v` показывает вызовы инструментов.

### Веб-интерфейс

Фронт взят из rag_study_project, вкладки загрузки документов в нём нет. Он работает в режиме «вопрос — ответ», история между вопросами не хранится.

```powershell
.venv\Scripts\uvicorn log_check_agent.api:app --port 8000   # API: POST /ask, GET /health
cd frontend; npm ci; npm run dev                            # UI: http://localhost:3000
```

Фронт проксирует `/api/*` на адрес из `API_URL` (по умолчанию `http://localhost:8000`).

Из Jupyter:

```python
from log_check_agent.agent import CrmAgent
agent = CrmAgent()
print(agent.ask("сколько заявок создано по физлицам за октябрь 2026"))
```

## Структура

- `log_check_agent/agent.py` — цикл агента
- `log_check_agent/api.py` — FastAPI для фронта
- `frontend/` — Next.js UI
- `log_check_agent/tools.py` — LangChain-инструменты
- `log_check_agent/llm.py` — `ChatOpenAI` поверх LiteLLM
- `log_check_agent/crm_data.py` — SQL и правила классификации лога
- `log_check_agent/render.py` — шаблоны отчётов
- `log_check_agent/periods.py` — разбор дат и периодов
- `log_check_agent/guards.py` — защиты и фолбэк
- `tests/` — офлайн-тесты: модель заменена заглушкой, база подменена

```powershell
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\pytest
```
