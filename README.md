# log_check_agent

Чат-агент по объектам CRM и логу НСИ в DWH. Модель работает через LiteLLM-прокси (OpenAI-совместимый API), агент построен на LangChain.
Это перенос `crm_cli` (v10 + режим `/diag` из v9) с локальной `llama_cpp`-модели на LangChain.

## Как отвечает

1. Вопросы про пароли и подключения получают отказ, модель при этом не вызывается. На small talk агент отвечает заготовкой или одной-двумя фразами модели.
2. Модель с привязанными инструментами (`bind_tools`) решает, какие срезы данных нужны.
3. Даты, периоды и тип объекта уточняются по словам пользователя. guid принимается только из сообщения пользователя.
4. Что модель не запросила, добирает regex-фолбэк. Он же отвечает, если модель недоступна.
5. Отчёт собирается из данных БД по шаблону. Цифры в нём пишет не модель.

## Актуальность и догрузка DWH

Цепочка: шара `<CRM_LOGS_ROOT>\ГГГГ\ГГГГ-ММ\ГГГГ-ММ-ДД\*.csv` → `raw.crm_logs_raw` → `stg.crm_log_events` → view `stg.v_crm_object_status`.

- При открытии фронт показывает крайнюю `ingest_date` отдельно для raw и для stg. Они могут расходиться: дневной Prefect-флоу пересобирает только raw.
- Если вопрос касается периода позже крайней даты в stg, API запускает фоновую догрузку. То же делает кнопка «Догрузить».
  - raw догружается с крайней даты включительно по сегодня. Последний день перезаливается, потому что мог лечь не целиком. Дни без файлов пропускаются.
  - stg пересобирается с меньшей из двух дат: крайней даты stg и начала догрузки raw. view пересобирать не нужно.
- Прогресс показывается по этапам: поиск файлов, чтение CSV, загрузка в raw, пересборка stg. Первая же ошибка останавливает загрузку, следующий запуск начнёт с новой крайней даты.
- Одновременно идёт только одна догрузка на процесс, поэтому uvicorn запускается с одним воркером. Машина, где работает API, должна видеть шару.

ETL перенесён из `agent/` (`dwh_utils`, дневная часть `load_crm_logs`, `stg_crm`) в `log_check_agent/etl/`. SQL в нём не менялся.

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
.venv\Scripts\uvicorn log_check_agent.api:app --port 8000   # API: /ask, /freshness, /load, /health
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
- `log_check_agent/api.py` — FastAPI для фронта (/ask, /freshness, /load)
- `log_check_agent/etl/` — актуальность DWH и фоновая догрузка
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
