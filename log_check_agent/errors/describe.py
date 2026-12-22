"""Человекочитаемые описания категорий ошибок — пишет выбранная для ответов модель.

Модели даются только название категории и примеры сообщений; цифр она не видит
и не пишет. Описания кешируются в DATA_DIR/descriptions.json.
"""

import logging
import re

from langchain_core.messages import HumanMessage, SystemMessage

from .. import config
from ..guards import _clamp_sentences, clean_output, sanitize_output, strip_think
from . import store
from .classifier import UNKNOWN

log = logging.getLogger(__name__)

SYSTEM = ("Ты аналитик данных CRM и 1С. Объясняешь ошибки загрузки НСИ простым языком "
          "для бизнес-пользователя. Отвечай по-русски, 2–3 предложения, без эмодзи, "
          "без чисел и без выдуманных фактов.")

PROMPT = """Категория ошибки: {category}
Примеры сообщений из протокола загрузки 1С:
{samples}

Опиши: что означает эта ошибка и что обычно нужно исправить в карточке объекта, чтобы загрузка прошла."""


def _content(msg):
    c = getattr(msg, "content", msg)
    if isinstance(c, list):
        c = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in c)
    return c or ""


def generate(llm, category, samples):
    text = "\n".join(f"- {s}" for s in (samples or [])[:5]) or "- (примеров нет)"
    reply = llm.invoke([SystemMessage(SYSTEM),
                        HumanMessage(PROMPT.format(category=category, samples=text))])
    out = sanitize_output(_clamp_sentences(clean_output(strip_think(_content(reply))),
                                           max_sentences=3, max_chars=500))
    if not out or re.search(r"\bTOOL\b", out):
        raise ValueError("модель не дала описания")
    return out


def ensure(llm, items, model_label, limit=None, force=False):
    """items: [(категория, примеры)]. Дописывает недостающие описания, не больше limit.
    Возвращает {категория: описание} по всем items, для которых описание есть."""
    limit = config.DESCRIBE_LIMIT if limit is None else limit
    have = store.get_descriptions()
    made = 0
    for category, samples in items:
        if category == UNKNOWN or (category in have and not force):
            continue
        if made >= limit:
            break
        try:
            text = generate(llm, category, samples)
        except Exception as e:  # noqa: BLE001 — описание не должно ломать ответ
            log.warning("Описание для «%s» не получено: %s", category, e)
            continue
        store.set_description(category, text, model_label)
        made += 1
    have = store.get_descriptions()
    return {c: have[c] for c, _ in items if c in have}
