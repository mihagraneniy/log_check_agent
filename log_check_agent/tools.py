"""Инструменты агента (LangChain tools) поверх запросов к DWH.

Модель видит только схемы и описания. Результат инструмента — dict из БД,
ответ пользователю рендерится детерминированно (render.py), а не моделью.
"""

from typing import Annotated, Literal, Optional

from langchain_core.tools import tool

from . import crm_data

DateArg = Annotated[Optional[str], "Дата в формате YYYY-MM-DD"]
ObjectTypeArg = Annotated[
    Optional[str],
    "Тип объекта: Сделк, Контрагент, Физическ, Юридическ. Не указывать — все типы",
]


@tool
def get_status_overview(date_from: DateArg = None, date_to: DateArg = None,
                        object_type: ObjectTypeArg = None) -> dict:
    """Обстановка / сводка / итоги для руководства за период: сколько объектов поступило, прошло, застряло, где и почему, скорость исправления, вывод. Слова «обстановка», «сводка», «как дела», «итоги», «статистика за день» — это он."""
    return crm_data.get_status_overview(date_from, date_to, object_type)


@tool
def get_top_errors(
    order: Annotated[Literal["desc", "asc"], "desc — самые частые ошибки, asc — самые редкие"] = "desc",
    top_n: Annotated[int, "Сколько ошибок показать, 1–20"] = 10,
    source: Annotated[Literal["fields", "messages"],
                      "fields — незаполненные поля, messages — тексты ошибок из лога (path)"] = "fields",
    date_from: DateArg = None,
    date_to: DateArg = None,
    object_type: ObjectTypeArg = None,
    status: Annotated[Optional[str], "Фильтр по статусу объекта: «Ошибка» (в ошибке сейчас), «Исправлено», «Успешно»"] = None,
) -> dict:
    """Самые частые или самые редкие ошибки и их сочетания на одних и тех же объектах."""
    return crm_data.get_top_errors(date_from, date_to, object_type, status,
                                   order=order, top_n=top_n, source=source)


@tool
def get_crm_errors(date_from: DateArg = None, date_to: DateArg = None,
                   object_type: ObjectTypeArg = None) -> dict:
    """Объекты, у которых последняя попытка за период закончилась ошибкой: сколько, какие поля не заполнены, сколько исправилось, примеры guid."""
    return crm_data.get_crm_errors(date_from, date_to, object_type=object_type)


@tool
def classify_log_errors(date_from: DateArg = None, date_to: DateArg = None,
                        object_type: ObjectTypeArg = None) -> dict:
    """Разбор лога НСИ: сколько сообщений пришло, по скольким объектам созданы заявки, почему не созданы, какие ошибки. Слова «заявки», «сколько пришло», «классификация» — это он."""
    return crm_data.classify_log_errors(date_from, date_to, object_type)


@tool
def get_object_details(
    guid: Annotated[str, "guid объекта ровно как в сообщении пользователя"],
) -> dict:
    """Дело одного объекта по guid (CRM, запрошенный или новый): все этапы обработки по порядку, попытки и ошибки."""
    return crm_data.get_object_details(guid)


@tool
def get_error_stats(
    date_from: DateArg = None,
    date_to: DateArg = None,
    object_type: ObjectTypeArg = None,
    errors_only: Annotated[bool, "true — только ошибки и предупреждения, false — все сообщения"] = True,
) -> dict:
    """Статистика ошибок по типам объектов: категории (правила + обученная модель), число и доля от всех сообщений типа, число и доля от уникальных объектов типа. Слова «статистика ошибок», «доля», «процент», «в разрезе типов» — это он."""
    from .errors.stats import get_error_stats as _stats
    return _stats(date_from, date_to, object_type, errors_only)


@tool
def get_flow_stats(
    date_from: DateArg = None,
    date_to: DateArg = None,
    object_type: ObjectTypeArg = None,
    by: Annotated[Literal["total", "day"], "total — итог за период, day — разбивка по дням"] = "total",
) -> dict:
    """Поток в интеграцию по ВСЕМ типам объектов: сколько объектов пришло за период или по дням, сколько успешно, исправлено, в ошибке, по скольким созданы заявки НСИ. Слова «поток», «в интеграцию», «сколько пришло объектов», «по дням», «за день» — это он."""
    from .flow import get_flow_stats as _flow
    return _flow(date_from, date_to, object_type, by)


TOOLS = {t.name: t for t in (get_status_overview, get_top_errors, get_crm_errors,
                             classify_log_errors, get_object_details, get_error_stats,
                             get_flow_stats)}
