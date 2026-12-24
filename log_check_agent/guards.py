"""Защиты: секреты, очистка вывода LLM, small talk, разбор TOOL-строк и regex-фолбэк."""

import json
import re

from .common import GUID_RE, OBJECT_TYPE_HINTS, _ALL_TIME_RE, _ALL_TYPES_RE
from .periods import _single_day, parse_dates, parse_period

THINK_RE = re.compile("<" + "think>" + ".*?" + "</" + "think>", re.DOTALL | re.IGNORECASE)

# Просьбы выдать секреты/доступы — отказ без вызова LLM
SECRET_ASK_RE = re.compile(
    r"(?i)(парол|password|passwd|\bpwd\b|креден|credential|секрет|secret|"
    r"api[-_ ]?key|apikey|токен|dsn|строк\w+ подключени|"
    r"подключени\w+ к (?:бд|баз|dwh)|dwh_(?:user|password|host|port|db)|"
    r"переменн\w+ окружени|\bхост|\bhost\b)"
)
SECRET_REFUSAL = ("Пароли, явки и строки подключения не выдаю. "
                  "По данным CRM — пожалуйста: статусы, нарушения, объекты.")


def strip_think(text: str) -> str:
    if not text:
        return ""
    text = THINK_RE.sub("", text)
    if "<think>" in text.lower():
        text = re.split("<" + "think>", text, flags=re.IGNORECASE)[0]
    return text.strip()


def clean_output(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"[\u4e00-\u9fff]+", "", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()


def sanitize_output(text: str) -> str:
    """Маскирует случайные утечки подключений/секретов в ответе."""
    if not text:
        return ""
    t = re.sub(r"(?i)\b(?:postgres(?:ql)?)://\S+", "[параметры подключения скрыты]", text)
    t = re.sub(r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)\b\s*[:=]\s*\S+",
               r"\1 = ***", t)
    t = re.sub(r"(?i)\bDWH_(?:USER|PASSWORD|HOST|PORT|DB)\b", "***", t)
    t = re.sub(r"(?i)traceback[\s\S]*", "", t)
    return t.strip()


def _clamp_sentences(text, max_sentences=2, max_chars=300):
    """Сухой small talk: не больше пары предложений."""
    text = (text or "").strip()
    parts = [p.strip() for p in re.split(r"(?<=[.!?…])\s+", text) if p.strip()]
    out = " ".join(parts[:max_sentences])
    if len(out) > max_chars:
        out = out[:max_chars].rstrip(" ,;:-") + "…"
    return out or text


_CRM_TOPIC_RE = re.compile(
    r"ошибк|статус|статистик|сделк|контрагент|физлиц|юрлиц|объект|crm|guid|гид|"
    r"данн|запис|фильтр|период|\bтоп\b|част|редк|сводк|распредел|успеш|"
    r"заявк|нси|\bлог\b|сообщ|пришл", re.IGNORECASE)


def _looks_crm(text):
    t = text or ""
    return bool(_CRM_TOPIC_RE.search(t) or GUID_RE.search(t) or parse_dates(t)
                or parse_period(t))


# ---------------- Защита от выдуманных «данных» ----------------
_HALLUCINATION_RE = re.compile(
    r"\b[0-9a-zA-Z]{8}-[0-9a-zA-Z]{4}-[0-9a-zA-Z]{4}\b"   # GUID-подобное (в т.ч. не-hex!)
    r"|\d{4}-\d{2}-\d{2}"                                  # ISO-даты из ниоткуда
    r"|хронологи|докладываю|проблемные поля|типовые ошибки",
    re.IGNORECASE,
)

_GREETING_RE = re.compile(
    r"^\s*(привет|здравствуй|добрый\s+(?:день|вечер|утро)|хай|hi|hello|"
    r"спасибо|благодарю|пока|до\s+свидан)\b", re.IGNORECASE)

_ST_HELLO = ("Здравия желаю. Товарищ майор на связи: обстановка по статусам, нарушения, "
             "дело любого объекта по guid. Излагайте.")
_ST_THANKS = "Служу делу. Обращайтесь."
_ST_BYE = "Свободны. Понадобятся логи — знаете, где меня искать."
_ST_REFUSAL = ("Это не по моему ведомству. Излагайте по делу: "
               "период, тип объекта или guid — подниму логи.")



# ---------------- Парсинг TOOL-вызовов ----------------
_DECODER = json.JSONDecoder()


def parse_tool_calls(text):
    calls = []
    if not text:
        return calls
    for m in re.finditer(r"TOOL\s*:\s*", text, re.IGNORECASE):
        s = text[m.end():]
        i = s.find("{")
        prefix = s[:i].strip() if i > 0 else ""
        if i == -1:
            nm = re.match(r"([A-Za-z_][A-Za-z0-9_]*)", s)
            if nm:
                calls.append((nm.group(1), {}))
            continue
        try:
            obj, _ = _DECODER.raw_decode(s, i)
        except json.JSONDecodeError:
            continue
        name = str(obj.get("name", "")).strip()
        args = obj.get("args", {})
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {}
        if not name and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", prefix or ""):
            name = prefix
        if name:
            calls.append((name, args if isinstance(args, dict) else {}))
    return calls


# ---------------- Regex-фолбэк (если модель не справилась) ----------------
def guess_tools(text):
    t = text or ""
    low = t.lower()
    notes = []

    m = GUID_RE.search(t)
    if m:
        return [("get_object_details", {"guid": m.group(0)})], notes

    parsed = parse_dates(t)
    dates = [iso for iso, _ in parsed]

    base, period = {}, None
    if _ALL_TIME_RE.search(low):
        pass                                     # весь период — без дат
    elif dates:
        base["date_from"] = dates[0]
        if len(dates) > 1:
            base["date_to"] = dates[1]
        elif _single_day(low, parsed[0][1]):
            base["date_to"] = dates[0]           # «за 15.09.2026» = один день
    else:
        period = parse_period(t)
        if period:
            base["date_from"], base["date_to"] = period
        elif re.search(r"(?:за|на|с)\s+\S*\d", low):
            notes.append("Не смог распознать дату в запросе — показаны данные за весь период. "
                         "Примеры: 2026-09-15, 15.09.2026, «за сентябрь», «за последние 7 дней».")

    if not _ALL_TYPES_RE.search(low):
        for pat, ot in OBJECT_TYPE_HINTS:
            if re.search(pat, low):
                base["object_type"] = ot
                break

    calls = []
    # статистика ошибок по типам: доли от всех сообщений и от уникальных объектов
    want_stats = bool(re.search(
        r"статистик\w*\s+(?:по\s+)?ошиб|ошиб\w*\s+в\s+разрез|ошиб\w*.{0,40}\b(?:дол[яиюе]|процент)"
        r"|дол[яиюе]\s+ошиб|процент\w*\s+ошиб", low))
    if want_stats:
        calls.append(("get_error_stats", dict(base)))
    want_flow = bool(re.search(r"поток|в\s+интеграц|отда(?:ли|ют|ём|ем)|отправ\w*\s+в|по\s+дням|сколько\s+(?:пришло\s+)?объект", low))
    if want_flow:
        calls.append(("get_flow_stats", {**base, "by": "day" if re.search(r"по\s+дням|ежеднев|динамик", low) else "total"}))
    want_classify = not want_flow and bool(re.search(r"заявк|классифиц|сколько\s+пришло", low))
    if want_classify:
        calls.append(("classify_log_errors", dict(base)))
    if re.search(r"част|популяр|\bтоп\b", low):
        calls.append(("get_top_errors", {"order": "desc", "top_n": 10, **base}))
    if re.search(r"редк|минимальн|худш", low):
        calls.append(("get_top_errors", {"order": "asc", "top_n": 10, **base}))
    if not want_classify and not want_stats and not want_flow and re.search(
            r"статист|статус|успеш|сводк|итог|сколько|распредел|вид|что по|обстанов|ситуац|положени"
            r"|доклад|отч[её]т|картин|как\s+дела|как\s+прошл|руковод", low):
        calls.append(("get_status_overview", dict(base)))
    if not calls and (dates or period or
                      re.search(r"ошибк|сделк|объект|контрагент|crm|месяц|год|лог", low)):
        calls.append(("get_crm_errors", dict(base)))
    return calls, notes
