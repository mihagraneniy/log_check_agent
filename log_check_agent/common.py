"""Общие регулярки, нормализация сообщений 1С и подписи периодов/фильтров."""

import json
import re

GUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")          # строгий ISO для аргументов


# ---------------- Подсказки типов объектов ----------------
# Частные типы — РАНЬШЕ «сделк», чтобы «контрагенты» не превращались в сделки.
OBJECT_TYPE_HINTS = [
    (r"контрагент", "Контрагент"),
    (r"физическ|физлиц", "Физическ"),
    (r"юридическ|юрлиц|компани|организац", "Юридическ"),
    (r"сделк", "Сделк"),
]

_ALL_TYPES_RE = re.compile(r"\bвс[её]м?\b|\bвсех\b|все типы|все объекты")
_ALL_TIME_RE = re.compile(r"вс[её]\s+время|весь\s+период")

MONTH_NAMES = {
    "январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5,
    "июн": 6, "июл": 7, "август": 8, "сентябр": 9, "октябр": 10,
    "ноябр": 11, "декабр": 12,
}


def _plural_noun(filters):
    """Как называть объекты во множественном числе с учётом фильтра."""
    low = ((filters or {}).get("object_type") or "").lower()
    for key, word in (("контрагент", "контрагентам"), ("физ", "физлицам"),
                      ("юр", "юрлицам"), ("сделк", "сделкам")):
        if key in low:
            return word
    return "объектам"


def _single_noun(object_type):
    low = (object_type or "").lower()
    for key, word in (("контрагент", "контрагент"), ("физ", "физлицо"),
                      ("юр", "юрлицо"), ("сделк", "сделка")):
        if key in low:
            return word
    return "объект"


# ---------------- Нормализация сообщений 1С ----------------
_MAX_MSG_LEN = 100

_NOISE_1C = [
    r"Ошибка при вызове метода контекста",
    r"Ошибка при выполнении обработчика\s*-\s*'[^']*'",
    r"по причине",
]


# Статусы объекта за период (считаются в SQL по событиям периода, см. crm_data)
STATUS_ERROR = "Ошибка"            # последняя попытка в периоде закончилась ошибкой
STATUS_FIXED = "Исправлено"        # ошибки были, но последняя попытка прошла
STATUS_WARNING = "Предупреждение"
STATUS_OK = "Успешно"


def classify_status(s):
    sl = (s or "").strip().lower()
    if "исправлен" in sl:
        return "fixed"
    if any(w in sl for w in ("ошибк", "error", "fail")):
        return "error"
    if any(w in sl for w in ("успешн", "успех", "обработан", "ok", "success")):
        return "success"
    return "other"


def _norm_date(v):
    if v is None:
        return None
    v = str(v).strip()
    return v if DATE_RE.fullmatch(v) else None


def _extract_missing(mf):
    if mf in (None, [], "", "{}"):
        return []
    if isinstance(mf, str):
        fields = re.findall(r"[A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_ ]*", mf)
    elif isinstance(mf, (list, tuple)):
        fields = [str(f) for f in mf]
    else:
        fields = [str(mf)]
    return [f.strip() for f in fields if f and f.strip()]


def _parse_path(path):
    if isinstance(path, str):
        try:
            path = json.loads(path)
        except json.JSONDecodeError:
            path = []
    return path if isinstance(path, list) else []


def normalize_error_message(msg, max_len=_MAX_MSG_LEN):
    """Короткая читаемая форма ошибки: убирает стек {Модуль(123)} и
    служебные фразы 1С, оставляет суть."""
    if msg in (None, ""):
        return "?"
    raw = str(msg).strip()
    s = re.sub(r"\{[^{}]*\}", " | ", raw)
    for pat in _NOISE_1C:
        s = re.sub(pat, " | ", s, flags=re.IGNORECASE)
    s = re.sub(r"\([А-Яа-яЁёA-Za-z_]+\)\s*:", " ", s)
    parts = [p.strip(" :;,-") for p in s.split("|") if p.strip(" :;,-")]
    s = parts[-1] if parts else re.sub(r"\s{2,}", " ", raw)
    s = re.sub(r"\s{2,}", " ", s).strip(" :;,-")
    if len(s) > max_len:
        s = s[:max_len].rstrip() + "…"
    return s or (raw[:max_len] + ("…" if len(raw) > max_len else ""))


def _path_error_keys(path):
    keys = []
    for ev in path:
        if isinstance(ev, dict) and ev.get("severity") == "error":
            raw = ev.get("message") or ev.get("place") or "?"
            keys.append(normalize_error_message(raw))
    return keys


# ---------------- Период: единый для всех инструментов ----------------
# День события: время сеанса, а если его не удалось разобрать — дата папки на шаре.
# Объект попадает в период, если у него были события в этот период.
EVENT_DAY = "coalesce(session_ts::date, ingest_date)"


def event_filters(date_from=None, date_to=None, object_type=None):
    """WHERE по stg.crm_log_events: (список условий, параметры, нормализованные фильтры)."""
    where, params = ["1=1"], {}
    df, dt = _norm_date(date_from), _norm_date(date_to)
    if df and dt and df > dt:
        df, dt = dt, df
    if df:
        where.append(f"{EVENT_DAY} >= %(df)s")
        params["df"] = df
    if dt:
        where.append(f"{EVENT_DAY} <= %(dt)s")
        params["dt"] = dt
    if object_type:
        where.append("coalesce(object_type,'') ILIKE %(ot)s")
        params["ot"] = f"%{object_type}%"
    return where, params, {"date_from": df, "date_to": dt, "object_type": object_type}


# Порядок событий: время сеанса, потом порядок строк в файле (у соседних этапов время совпадает)
EVENT_ORDER = "session_ts, ingest_date, src_row, event_id"
EVENT_ORDER_DESC = "session_ts DESC NULLS LAST, ingest_date DESC, src_row DESC NULLS LAST, event_id DESC"


# ---------------- Подписи периодов и фильтров ----------------
def _period_str(f):
    df, dt = f.get("date_from"), f.get("date_to")
    if not df and not dt:
        return "за весь период"
    s = f"с {df}" if df else "с начала"
    s += f" по {dt}" if dt else " по настоящее время"
    return s


def _filters_str(f):
    parts = []
    if f.get("object_type"):
        parts.append(f"тип объекта: {f['object_type']}")
    if f.get("status"):
        parts.append(f"статус: {f['status']}")
    return " (" + ", ".join(parts) + ")" if parts else ""


def _period_warning(f):
    if not f.get("date_from") and not f.get("date_to"):
        return ("⚠️ Период не задан — показаны данные за всё время. "
                "Уточните дату (например: «за 2026-09-15»).")
    return None
