"""Шаблон сообщения: одинаковые по смыслу ошибки с разными guid/датами/номерами
сводятся к одной строке. На шаблонах учится модель и по ним размечаются ошибки."""

import re

_SUBS = (
    # guid (в т.ч. в фигурных скобках)
    (re.compile(r"\{?\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b\}?"),
     "<GUID>"),
    # 15.09.2026 10:00:00 / 2026-09-15T10:00:00
    (re.compile(r"\b\d{1,2}\.\d{1,2}\.\d{2,4}(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?"), "<DATE>"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?)?"), "<DATE>"),
    (re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b"), "<EMAIL>"),
    (re.compile(r"\+?\d[\d\s()\-]{8,}\d"), "<PHONE>"),
    # значения в кавычках: «ООО Ромашка», "1234 567890"
    (re.compile(r"«[^»]{0,200}»"), "«<VAL>»"),
    (re.compile(r'"[^"]{0,200}"'), '"<VAL>"'),
    (re.compile(r"'[^']{0,200}'"), "'<VAL>'"),
    (re.compile(r"\d+"), "<N>"),
)

MAX_LEN = 300


def to_template(text) -> str:
    if not isinstance(text, str):
        return ""
    s = text.strip()
    for rx, repl in _SUBS:
        s = rx.sub(repl, s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:MAX_LEN]


# Обёртки 1С, которые есть почти в каждом сообщении и только мешают модели различать суть:
# «Ошибка при вызове метода контекста (Записать)», «{ОбщийМодуль.Х.Модуль(<N>)}:», «по причине:»
_NOISE = (
    re.compile(r"\{[^{}]{0,200}\(<N>(?:,\s*<N>)?\)\}:?"),
    re.compile(r"ошибка\s+при\s+вызове\s+метода\s+контекста\s*(?:\([^)]{0,80}\))?:?", re.IGNORECASE),
    re.compile(r"по\s+причине:?", re.IGNORECASE),
)


def strip_wrappers(template) -> str:
    """Шаблон без служебных обёрток 1С (регистр сохраняется)."""
    s = template if isinstance(template, str) else ""
    for rx in _NOISE:
        s = rx.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s or (template or "")


def model_text(template) -> str:
    """Текст для признаков модели: шаблон без служебных обёрток 1С, в нижнем регистре.
    Ключи разметки остаются прежними (to_template) — меняются только признаки."""
    return strip_wrappers(template).lower()
