"""Запросы к DWH: статусы объектов CRM и классификация лога НСИ.

Все инструменты понимают период одинаково (common.EVENT_DAY): объект попадает в период,
если у него были события в этот период, а его статус считается по событиям периода:
  Ошибка         — последняя попытка в периоде закончилась ошибкой;
  Исправлено     — ошибки в периоде были, но последняя попытка прошла;
  Предупреждение — ошибок нет, есть предупреждения;
  Успешно        — ни ошибок, ни предупреждений.
Источник — stg.crm_log_events напрямую (представление v_crm_object_status считает
статус по всей истории объекта и для отчётов за период не годится).
"""

import logging
import re
from collections import Counter, defaultdict
from datetime import date, datetime

from .common import (
    EVENT_ORDER,
    EVENT_ORDER_DESC,
    GUID_RE,
    STATUS_ERROR,
    STATUS_FIXED,
    STATUS_OK,
    STATUS_WARNING,
    _period_str,
    classify_status,
    event_filters,
    normalize_error_message,
)
from .config import MAX_COMBOS_SHOWN, MAX_LOG_ROWS
from .db import run as _run

TYPE_FALLBACK = "(без типа)"
log = logging.getLogger(__name__)


def _iso(v):
    return v.isoformat() if isinstance(v, (date, datetime)) else v


def _objects_sql(where):
    """Одна строка на объект: статус и ошибки — только по событиям периода."""
    return f"""
        WITH ev AS (
            SELECT guid_crm, object_type, severity, missing_field,
                   coalesce(nullif(trim(message), ''), place) AS msg,
                   session_ts, ingest_date, src_row, event_id
            FROM stg.crm_log_events
            WHERE guid_crm IS NOT NULL AND {where}
        ),
        agg AS (
            SELECT guid_crm,
                   max(object_type)                                AS object_type,
                   count(*)                                        AS events,
                   count(*) FILTER (WHERE severity = 'error')      AS errors_cnt,
                   bool_or(severity = 'warning')                   AS has_warning,
                   coalesce(array_agg(DISTINCT missing_field)
                            FILTER (WHERE missing_field IS NOT NULL), '{{}}') AS missing_fields,
                   coalesce(array_agg(DISTINCT msg)
                            FILTER (WHERE severity = 'error' AND msg IS NOT NULL), '{{}}') AS error_messages
            FROM ev
            GROUP BY guid_crm
        ),
        last_ev AS (
            SELECT DISTINCT ON (guid_crm)
                   guid_crm, severity AS last_severity, session_ts AS last_ts, ingest_date AS last_ingest,
                   msg AS last_msg
            FROM ev
            ORDER BY guid_crm, {EVENT_ORDER_DESC}
        )
        SELECT a.guid_crm::text AS guid,
               coalesce(nullif(trim(a.object_type), ''), '{TYPE_FALLBACK}') AS object_type,
               a.events, a.errors_cnt, a.missing_fields, a.error_messages,
               l.last_ts, coalesce(l.last_ts::date, l.last_ingest) AS last_day,
               CASE WHEN l.last_severity = 'error' THEN l.last_msg END AS last_error,
               CASE WHEN l.last_severity = 'error' THEN '{STATUS_ERROR}'
                    WHEN a.errors_cnt > 0          THEN '{STATUS_FIXED}'
                    WHEN a.has_warning             THEN '{STATUS_WARNING}'
                    ELSE '{STATUS_OK}' END AS status
        FROM agg a
        JOIN last_ev l ON l.guid_crm = a.guid_crm
    """


def _period_objects(date_from=None, date_to=None, object_type=None):
    """Объекты периода (по строке на guid) и нормализованные фильтры."""
    where, params, norm = event_filters(date_from, date_to, object_type)
    rows = _run(_objects_sql(" AND ".join(where)), params)
    return rows, norm


def _status_match(row_status, wanted):
    return not wanted or str(wanted).strip().casefold() in str(row_status).casefold()


# ---------------- Инструменты ----------------
def get_status_overview(date_from=None, date_to=None, object_type=None):
    """Сводка по объектам периода: успешно / исправлено / в ошибке, разбивка по типам."""
    rows, norm = _period_objects(date_from, date_to, object_type)
    groups = Counter((r["object_type"], r["status"]) for r in rows)
    cats = {k: {"objects": 0} for k in ("success", "fixed", "error", "other")}
    for (_, st), n in groups.items():
        cats[classify_status(st)]["objects"] += n
    by_type = sorted(({"object_type": t, "status": st, "objects": n}
                      for (t, st), n in groups.items()),
                     key=lambda g: (g["object_type"], -g["objects"]))
    return {
        "filters": norm,
        "unique_objects": len(rows),
        "categories": cats,
        "by_object_type": by_type,
        "top_reasons": _stuck_reasons(rows),
        "flow": _flow_or_none(date_from, date_to, object_type),
    }


def _stuck_reasons(rows, top=5):
    """Почему застряли: категория последней ошибки у объектов «в ошибке» — [(причина, объектов)]."""
    from .errors.classifier import classify_message
    reasons = Counter()
    for r in rows:
        if r["status"] != STATUS_ERROR:
            continue
        text = r.get("last_error") or ""
        cats = classify_message(text) if text.strip() else []
        for c in cats or [normalize_error_message(text, max_len=90) if text.strip() else "причина не указана"]:
            reasons[c] += 1
    return reasons.most_common(top)


def _flow_or_none(date_from, date_to, object_type):
    """Повторы и скорость исправления для сводки; без них сводка всё равно строится."""
    try:
        from .flow import get_flow_stats
        return get_flow_stats(date_from, date_to, object_type)
    except Exception as e:  # noqa: BLE001
        log.warning("Поток для сводки не получен: %s", e)
        return None


def get_top_errors(date_from=None, date_to=None, object_type=None, status=None,
                   order="desc", top_n=10, source="fields"):
    """Самые частые (order=desc) или самые редкие (order=asc) ошибки + комбинации.
    source: 'fields' — незаполненные поля, 'messages' — сообщения ошибок.
    Считаются объекты периода, у которых ошибка была (в том числе уже исправленные)."""
    rows, norm = _period_objects(date_from, date_to, object_type)
    norm["status"] = status
    src = "messages" if str(source).lower().startswith(("mess", "path", "log")) else "fields"
    try:
        top_n = max(1, min(20, int(top_n)))
    except (TypeError, ValueError):
        top_n = 10
    rev = str(order).lower() != "asc"

    cnt_objs = defaultdict(set)
    per_obj = {}
    for r in rows:
        if not _status_match(r["status"], status):
            continue
        if src == "messages":
            keys = [normalize_error_message(m) for m in r.get("error_messages") or []]
        else:
            keys = [str(f).strip() for f in r.get("missing_fields") or []]
        keys = [k for k in dict.fromkeys(keys) if k]
        if not keys:
            continue
        per_obj[r["guid"]] = set(keys)
        for k in keys:
            cnt_objs[k].add(r["guid"])

    counts = {k: len(v) for k, v in cnt_objs.items()}
    items = sorted(counts.items(), key=lambda x: (-x[1], x[0]) if rev else (x[1], x[0]))[:top_n]
    combo_counter = Counter(tuple(sorted(ks)) for ks in per_obj.values())
    top_combos = sorted(combo_counter.items(), key=lambda x: (-x[1], x[0]))[:MAX_COMBOS_SHOWN]

    return {
        "filters": norm,
        "order": "desc" if rev else "asc",
        "source": src,
        "distinct_errors": len(counts),
        "distinct_combos": len(combo_counter),
        "total_objects_with_errors": len(per_obj),
        "top": [{"error": k, "objects": n} for k, n in items],
        "combos": [{"combo": list(c), "objects": n} for c, n in top_combos],
    }


def get_crm_errors(date_from=None, date_to=None, status=STATUS_ERROR, object_type=None):
    """Объекты периода с указанным статусом (по умолчанию — последняя попытка в ошибке)."""
    rows, norm = _period_objects(date_from, date_to, object_type)
    norm["status"] = status
    picked = [r for r in rows if _status_match(r["status"], status)]
    fixed = sum(1 for r in rows if r["status"] == STATUS_FIXED)

    if not picked:
        return {"total_objects": 0, "filters": norm, "fixed_objects": fixed,
                "message": f"объектов не найдено ({_period_str(norm)})"}

    missing_counter = Counter(str(f).strip() for r in picked
                              for f in (r.get("missing_fields") or []) if str(f).strip())
    by_date = Counter(str(_iso(r.get("last_day"))) for r in picked)
    recent = sorted(picked, key=lambda r: str(_iso(r.get("last_ts")) or ""), reverse=True)

    return {
        "filters": norm,
        "total_objects": len(picked),
        "fixed_objects": fixed if str(status).strip().casefold() == STATUS_ERROR.casefold() else 0,
        "objects_with_missing_fields": sum(1 for r in picked if r.get("missing_fields")),
        "top_missing_fields": missing_counter.most_common(10),
        "objects_by_last_day": dict(sorted(by_date.items())),
        "sample_guids": [r["guid"] for r in recent[:10]],
    }


def _event_status(events):
    if events and str(events[-1].get("severity")).lower() == "error":
        return STATUS_ERROR
    sev = {str(e.get("severity")).lower() for e in events}
    if "error" in sev:
        return STATUS_FIXED
    return STATUS_WARNING if "warning" in sev else STATUS_OK


def get_object_details(guid: str):
    """Дело объекта: все его события по порядку. Ищется по guid CRM, а также по
    запрошенному и новому guid (поля GuidCRMЗапрашиваемый / GuidCRMNew)."""
    g = str(guid or "").strip()
    if not GUID_RE.fullmatch(g):
        return {"error": f"«{g}» — не похоже на guid"}
    found = _run("""
        SELECT guid_crm::text AS guid_crm, bool_or(guid_crm = %(g)s::uuid) AS direct
        FROM stg.crm_log_events
        WHERE guid_crm IS NOT NULL
          AND (guid_crm = %(g)s::uuid OR guid_requested = %(g)s::uuid OR guid_new = %(g)s::uuid)
        GROUP BY guid_crm
        ORDER BY 2 DESC, 1
    """, {"g": g})
    if not found:
        return {"error": f"Объект с guid={g} не найден"}
    crm_guid = found[0]["guid_crm"]

    rows = _run(f"""
        SELECT session_ts AS t, event_type AS event, severity, place, message,
               missing_field AS field, additional_param AS param, object_type,
               ingest_date, src_row
        FROM stg.crm_log_events
        WHERE guid_crm = %(g)s::uuid
        ORDER BY {EVENT_ORDER}
    """, {"g": crm_guid})

    # Порядок — как в логе: время сеанса, затем строка файла (у соседних этапов время совпадает)
    events = []
    for r in rows:
        ev = {k: _iso(r.get(k)) for k in ("t", "event", "severity", "place", "message", "field", "param")}
        ev["_ingest_date"] = _iso(r.get("ingest_date"))
        ev["_src_row"] = r.get("src_row")
        events.append(ev)

    errors = [e for e in events if str(e.get("severity") or "").lower() == "error"]
    error_messages = Counter(normalize_error_message(e.get("message") or e.get("place") or "?")
                             for e in errors)
    event_times = [e["t"] for e in events if e.get("t")]
    ingest = [e["_ingest_date"] for e in events if e.get("_ingest_date")]
    types = [r.get("object_type") for r in rows if r.get("object_type")]

    return {
        "guid": crm_guid,
        "requested_guid": g if g.lower() != crm_guid.lower() else None,
        "other_matches": len(found) - 1,
        "object_type": types[-1] if types else None,
        "status": _event_status(events),
        "db_rows": len(rows),
        "ingest_range": [min(ingest), max(ingest)] if ingest else [],
        "first_event": min(event_times) if event_times else None,
        "last_event": max(event_times) if event_times else None,
        "total_events": len(events),
        "total_errors": len(errors),
        "affected_fields": sorted({e["field"] for e in errors if e.get("field")})[:15],
        "missing_fields": sorted({e["field"] for e in events if e.get("field")}),
        "error_summary": error_messages.most_common(),
        "events_timeline": events,
    }


# ---------------- Инструмент: классификация лога НСИ ----------------
# Правила: имя категории -> регулярка. Проверяются через re.search,
# поэтому одно сообщение может попасть в несколько категорий
# («серия не по шаблону..., номер не по шаблону...»).
CRM_LOG_RULES = (
    # --- заявки (исход обработки) ---
    ("Заявка создана: создание НСИ",          r"Создана\s+Заявка\s+на\s+создание\s+НСИ"),
    ("Заявка создана: изменение НСИ",         r"Создана\s+Заявка\s+на\s+изменение\s+НСИ"),
    ("Заявка не создана: уже есть активные",  r"Уже\s+есть\s+активные\s+заявки"),
    ("Заявка не создана: есть ошибки",        r"создание\s+заявки\s+НСИ\s+не\s+целесообразно"),
    ("Заявка не создана: нет изменений",      r"Не\s+изменились\s+реквизиты\s+контрагента"),
    # --- документы, удостоверяющие личность ---
    ("Документ: серия не соответствует шаблону",
     r"серия\s+документа\s+.+?не\s+соответствует\s+шаблону\s+серии"),
    ("Документ: номер не соответствует шаблону",
     r"номер\s+документа\s+.+?не\s+соответствует\s+шаблону\s+номера"),
    ("Документ: для вида нужны серия и номер",
     r"Указан\s+вид\s+документа\s+.+?Для\s+видов\s+документа"),
    # --- контакты ---
    ("Контакты: email не соответствует стандартам",
     r"адрес\s+электронной\s+почты\s+.+?не\s+соответствует\s+стандартам"),
    ("Контакты: телефон не соответствует стандартам",
     r"телефон\w*\s+.+?не\s+соответствует"),
    # --- дубли и идентификаторы ---
    ("Дубль: контрагент с другим Guid CRM",
     r"Обнаружен\s+контрагент\s+с\s+указанными\s+ключевыми\s+реквизитами\s+и\s+отличным\s+Guid"),
    ("Реквизиты: в значении указан Guid",
     r"некорректно\s+указан\s+уникальный\s+идентификатор"),
    # --- прочее (из старого классификатора) ---
    ("Даты: рождение позже документа",        r"Дата\s+рождения\s+не\s+может\s+быть\s+больше"),
    ("ИНН: не прошло контрольное число",      r"Контрольное\s+число\s+для\s+ИНН"),
)

REQUEST_OK_CATS = ("Заявка создана: создание НСИ", "Заявка создана: изменение НСИ")
REQUEST_BLOCK_CATS = ("Заявка не создана: уже есть активные",
                      "Заявка не создана: есть ошибки",
                      "Заявка не создана: нет изменений")

_COMPILED_LOG_RULES = [(name, re.compile(p, re.IGNORECASE)) for name, p in CRM_LOG_RULES]


def classify_log_message(text):
    """Список категорий, подходящих сообщению (может быть несколько)."""
    if not isinstance(text, str) or not text.strip():
        return []
    return [name for name, rx in _COMPILED_LOG_RULES if rx.search(text)]


def classify_log_errors(date_from=None, date_to=None, object_type=None, top_n=12):
    """Классификация сообщений лога НСИ (stg.crm_log_events): сколько пришло,
    по скольким объектам созданы заявки, какие ошибки и почему заявки не созданы."""
    where, params, norm = event_filters(date_from, date_to, object_type)
    try:
        top_n = max(3, min(30, int(top_n)))
    except (TypeError, ValueError):
        top_n = 12

    # Настоящие сообщения: каждое событие с текстом, повторы считаются (n)
    rows = _run(f"""
        SELECT guid_crm::text AS id, message AS error_text, count(*) AS n
        FROM stg.crm_log_events
        WHERE {' AND '.join(where)} AND nullif(trim(message), '') IS NOT NULL
        GROUP BY 1, 2
        LIMIT {MAX_LOG_ROWS + 1}
    """, params)
    truncated = len(rows) > MAX_LOG_ROWS
    rows = rows[:MAX_LOG_ROWS]

    cat_msgs = Counter()          # категория -> сообщений
    cat_objs = defaultdict(set)   # категория -> {guid}
    obj_cats = {}                 # guid -> {категории}
    unc_count, unc_examples, seen_unc = 0, [], set()
    by_model = 0

    # Правила + ручная разметка + обученная модель (если есть) — см. errors/classifier.py
    from .errors.classifier import get_classifier
    clf = get_classifier()

    for r in rows:
        oid = r.get("id")
        text = r.get("error_text") or ""
        n = int(r.get("n") or 1)
        c = clf.classify(text)
        cats = c.categories
        if c.source in ("model", "label"):
            by_model += n
        if not cats:
            unc_count += n
            t = text.strip()
            if t and t not in seen_unc and len(unc_examples) < 20:
                seen_unc.add(t)
                unc_examples.append(t[:200])
            continue
        obj_cats.setdefault(oid, set()).update(cats)
        for c in cats:
            cat_msgs[c] += n
            cat_objs[c].add(oid)

    ok_objs = {o for o, cs in obj_cats.items() if cs.intersection(REQUEST_OK_CATS)}
    blocked_objs = {o for o, cs in obj_cats.items()
                    if o not in ok_objs and cs.intersection(REQUEST_BLOCK_CATS)}

    return {
        "filters": norm,
        "truncated": truncated,
        "total_messages": sum(int(r.get("n") or 1) for r in rows),
        "unique_objects": len({r.get("id") for r in rows if r.get("id")}),
        "objects_with_request": len(ok_objs),
        "created_new_objects": len(cat_objs.get(REQUEST_OK_CATS[0], ())),
        "created_change_objects": len(cat_objs.get(REQUEST_OK_CATS[1], ())),
        "objects_blocked": len(blocked_objs),
        "blocked_breakdown": sorted(
            ({"category": c, "objects": len(cat_objs[c])}
             for c in REQUEST_BLOCK_CATS if c in cat_objs),
            key=lambda x: -x["objects"]),
        "by_category": sorted(
            ({"category": c, "messages": n, "objects": len(cat_objs[c])}
             for c, n in cat_msgs.items()),
            key=lambda x: (-x["messages"], x["category"]))[:top_n],
        "unclassified_messages": unc_count,
        "unclassified_examples": unc_examples[:10],
        "classified_by_model": by_model,
    }

