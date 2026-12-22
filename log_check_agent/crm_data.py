"""Запросы к DWH: статусы объектов CRM и классификация лога НСИ."""

import re
from collections import Counter, defaultdict
from datetime import date, datetime

from .common import (
    _extract_missing,
    _norm_date,
    _parse_path,
    _path_error_keys,
    _period_str,
    classify_status,
    normalize_error_message,
)
from .config import MAX_COMBOS_SHOWN, MAX_LOG_ROWS
from .db import run as _run


def _build_filters(date_from=None, date_to=None, object_type=None, status=None):
    """Общие фильтры для запросов к stg.v_crm_object_status."""
    where = ["1=1"]
    params = {}
    df, dt = _norm_date(date_from), _norm_date(date_to)
    if df and dt and df > dt:
        df, dt = dt, df
    if df:
        where.append("last_ts::date >= %(df)s")
        params["df"] = df
    if dt:
        where.append("last_ts::date <= %(dt)s")
        params["dt"] = dt
    if object_type:
        where.append("coalesce(object_type,'') ILIKE %(ot)s")
        params["ot"] = f"%{object_type}%"
    if status:
        where.append("coalesce(status,'') ILIKE %(st)s")
        params["st"] = f"%{status}%"
    norm = {"date_from": df, "date_to": dt, "object_type": object_type, "status": status}
    return " AND ".join(where), params, norm


# ---------------- Инструменты: view stg.v_crm_object_status ----------------
def get_status_overview(date_from=None, date_to=None, object_type=None):
    """Сводка: сколько успешно / с ошибками, разбивка по типам объектов и статусам."""
    where, params, norm = _build_filters(date_from, date_to, object_type)
    base = f" FROM stg.v_crm_object_status WHERE {where}"

    tot = _run("SELECT count(*) AS rows, count(DISTINCT guid) AS objects" + base, params)[0]
    groups = _run(f"""
        SELECT coalesce(nullif(trim(object_type),''),'(без типа)') AS object_type,
               coalesce(nullif(trim(status),''),'(без статуса)')  AS status,
               count(*)            AS rows,
               count(DISTINCT guid) AS objects
        {base}
        GROUP BY 1, 2
        ORDER BY 1, 3 DESC
    """, params)

    cats = {k: {"rows": 0, "objects": 0} for k in ("success", "error", "other")}
    for g in groups:
        c = cats[classify_status(g["status"])]
        c["rows"] += g["rows"]
        c["objects"] += g["objects"]

    return {
        "filters": norm,
        "total_rows": tot["rows"],
        "unique_objects": tot["objects"],
        "categories": cats,
        "by_object_type": groups,
    }


def get_top_errors(date_from=None, date_to=None, object_type=None, status=None,
                   order="desc", top_n=10, source="fields"):
    """Самые частые (order=desc) или самые редкие (order=asc) ошибки + комбинации.
    source: 'fields' — незаполненные поля, 'messages' — сообщения ошибок из path."""
    where, params, norm = _build_filters(date_from, date_to, object_type, status)
    rows = _run(
        "SELECT guid, missing_fields, path FROM stg.v_crm_object_status "
        f"WHERE {where}", params
    )

    src = "messages" if str(source).lower().startswith(("mess", "path", "log")) else "fields"
    try:
        top_n = max(1, min(20, int(top_n)))
    except (TypeError, ValueError):
        top_n = 10
    rev = str(order).lower() != "asc"

    cnt_rows, cnt_objs = {}, {}
    per_obj = {}
    for r in rows:
        guid = r.get("guid")
        keys = (_path_error_keys(_parse_path(r.get("path"))) if src == "messages"
                else _extract_missing(r.get("missing_fields")))
        keys = [k for k in dict.fromkeys(keys) if k]
        if not keys:
            continue
        per_obj.setdefault(guid, set()).update(keys)
        for k in keys:
            cnt_rows[k] = cnt_rows.get(k, 0) + 1
            cnt_objs.setdefault(k, set()).add(guid)

    items = sorted(cnt_rows.items(),
                   key=lambda x: (-x[1], x[0]) if rev else (x[1], x[0]))[:top_n]

    combo_counter = {}
    for ks in per_obj.values():
        c = tuple(sorted(ks))
        combo_counter[c] = combo_counter.get(c, 0) + 1
    top_combos = sorted(combo_counter.items(), key=lambda x: (-x[1], x[0]))[:MAX_COMBOS_SHOWN]

    return {
        "filters": norm,
        "order": "desc" if rev else "asc",
        "source": src,
        "distinct_errors": len(cnt_rows),
        "distinct_combos": len(combo_counter),
        "total_occurrences": sum(cnt_rows.values()),
        "total_objects_with_errors": len(per_obj),
        "top": [{"error": k, "rows": v, "objects": len(cnt_objs.get(k, set()))}
                for k, v in items],
        "combos": [{"combo": list(c), "objects": n} for c, n in top_combos],
    }


def get_crm_errors(date_from=None, date_to=None, status="Ошибка", object_type=None):
    """Записи (по умолчанию со статусом «Ошибка») за период + агрегаты."""
    where, params, norm = _build_filters(date_from, date_to, object_type, status)
    rows = _run(f"""
        SELECT guid, last_ts::date AS d, missing_fields, path
        FROM stg.v_crm_object_status
        WHERE {where}
        ORDER BY last_ts
    """, params)

    if not rows:
        return {"total_rows": 0, "filters": norm,
                "message": f"записей не найдено ({_period_str(norm)})"}

    unique_guids = {r["guid"] for r in rows if r.get("guid")}
    rows_with_missing = sum(
        1 for r in rows if r.get("missing_fields") not in (None, [], "", "{}")
    )
    missing_counter = {}
    for r in rows:
        for f in _extract_missing(r.get("missing_fields")):
            missing_counter[f] = missing_counter.get(f, 0) + 1

    by_date = {}
    for r in rows:
        d = r.get("d")
        if isinstance(d, (date, datetime)):
            d = d.isoformat()
        by_date[str(d)] = by_date.get(str(d), 0) + 1

    return {
        "filters": norm,
        "total_rows": len(rows),
        "unique_guids": len(unique_guids),
        "rows_with_missing_fields": rows_with_missing,
        "top_missing_fields": sorted(missing_counter.items(), key=lambda x: -x[1])[:10],
        "rows_by_date": by_date,
        "sample_guids": list(unique_guids)[:10],
    }


def get_object_details(guid: str):
    sql = """
        SELECT last_ts, status, object_type, missing_fields, path
        FROM stg.v_crm_object_status
        WHERE guid = %s
        ORDER BY last_ts
    """
    rows = _run(sql, (guid,))
    if not rows:
        return {"error": f"Объект с guid={guid} не найден"}

    events = []
    for row_index, r in enumerate(rows, 1):
        path_events = _parse_path(r.get("path"))
        for path_index, ev in enumerate(path_events, 1):
            if isinstance(ev, dict):
                # Сохраняем все поля события из path: не теряем этапы пайплайна,
                # которые не являются ошибками или не входят в старую схему.
                item = dict(ev)
                item.setdefault("t", None)
                item.setdefault("event", None)
                item.setdefault("field", None)
                item.setdefault("place", None)
                item.setdefault("message", None)
                item.setdefault("severity", None)
                item["_row_index"] = row_index
                item["_path_index"] = path_index
                item["_db_last_ts"] = r.get("last_ts")
                events.append(item)

    # Не сортируем по timestamp: у соседних этапов время может совпадать.
    # Порядок в path сохраняет фактическую последовательность записи этапов.
    errors = [e for e in events if str(e.get("severity") or "").lower() == "error"]
    error_messages = {}
    for e in errors:
        msg = normalize_error_message(e.get("message") or e.get("place") or "?")
        error_messages[msg] = error_messages.get(msg, 0) + 1

    def iso(v):
        return v.isoformat() if isinstance(v, (date, datetime)) else v

    event_times = [iso(e.get("t")) for e in events if e.get("t")]
    db_times = [iso(r.get("last_ts")) for r in rows if r.get("last_ts")]

    return {
        "guid": guid,
        "object_type": rows[0].get("object_type"),
        "status": rows[-1].get("status"),
        "db_rows": len(rows),
        "db_row_time_range": [min(db_times), max(db_times)] if db_times else [],
        "first_event": min(event_times) if event_times else None,
        "last_event": max(event_times) if event_times else None,
        "total_events": len(events),
        "total_errors": len(errors),
        "affected_fields": sorted({e["field"] for e in errors if e.get("field")})[:15],
        # Из v9: незаполненные поля по всем строкам представления (нужны режиму /diag)
        "missing_fields": sorted({f for r in rows
                                  for f in _extract_missing(r.get("missing_fields"))}),
        "error_summary": sorted(error_messages.items(), key=lambda x: -x[1]),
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
    where, params = ["1=1"], {}
    df, dt = _norm_date(date_from), _norm_date(date_to)
    if df and dt and df > dt:
        df, dt = dt, df
    if df:
        where.append("ingest_date::date >= %(df)s")
        params["df"] = df
    if dt:
        where.append("ingest_date::date <= %(dt)s")
        params["dt"] = dt
    if object_type:
        where.append("coalesce(object_type,'') ILIKE %(ot)s")
        params["ot"] = f"%{object_type}%"
    try:
        top_n = max(3, min(30, int(top_n)))
    except (TypeError, ValueError):
        top_n = 12

    rows = _run(f"""
        SELECT DISTINCT guid_crm AS id, message AS error_text
        FROM stg.crm_log_events
        WHERE {' AND '.join(where)}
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
        c = clf.classify(text)
        cats = c.categories
        if c.source in ("model", "label"):
            by_model += 1
        if not cats:
            unc_count += 1
            t = text.strip()
            if t and t not in seen_unc and len(unc_examples) < 20:
                seen_unc.add(t)
                unc_examples.append(t[:200])
            continue
        obj_cats.setdefault(oid, set()).update(cats)
        for c in cats:
            cat_msgs[c] += 1
            cat_objs[c].add(oid)

    ok_objs = {o for o, cs in obj_cats.items() if cs.intersection(REQUEST_OK_CATS)}
    blocked_objs = {o for o, cs in obj_cats.items()
                    if o not in ok_objs and cs.intersection(REQUEST_BLOCK_CATS)}

    return {
        "filters": {"date_from": df, "date_to": dt, "object_type": object_type},
        "truncated": truncated,
        "total_messages": len(rows),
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

