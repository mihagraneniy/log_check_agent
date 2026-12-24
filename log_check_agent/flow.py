"""Поток в интеграцию: сколько объектов каждого типа пришло за период (или по дням)
и чем закончилась их обработка.

Объект попадает в день/период, если у него там были события (common.EVENT_DAY).
Статус — по последнему событию объекта в этом дне/периоде, как во всех отчётах:
  успешно    — ошибок не было (прошёл с первой попытки);
  исправлено — ошибки были, последняя попытка прошла;
  в ошибке   — последняя попытка закончилась ошибкой.

Счётчики идут парами «записей (уникальных объектов)»: событий и объектов, ошибок и
объектов с ошибкой, заявок НСИ и объектов с заявкой.
Повторы — сколько раз объект отправляли (попыток = событий «Создание», минимум 1).
Время исправления — от первой ошибки объекта до первого успешного события после
его последней ошибки; считается только по исправленным объектам.
"""

from .common import EVENT_DAY, EVENT_ORDER_DESC, event_filters

TYPE_FALLBACK = "(без типа)"
TOTAL = "Всего"
MAX_DAYS = 62            # по дням — не больше двух месяцев

_REQUEST_RX = r"Создана\s+Заявка\s+на\s+(создание|изменение)\s+НСИ"
_FIX_SECONDS = "extract(epoch FROM recovered_ts - first_err_ts)"
_FIXED = "errors > 0 AND last_severity <> 'error' AND recovered_ts IS NOT NULL"


def _sql(where, by_day, by_type):
    day = EVENT_DAY if by_day else "NULL::date"
    ot = f"coalesce(nullif(trim(object_type), ''), '{TYPE_FALLBACK}')" if by_type else f"'{TOTAL}'"
    return f"""
        WITH ev AS (
            SELECT {day} AS day, {ot} AS object_type, guid_crm, severity, session_ts, ingest_date,
                   src_row, event_id, event_type, message,
                   max(session_ts) FILTER (WHERE severity = 'error')
                       OVER (PARTITION BY {day}, guid_crm) AS last_err_ts
            FROM stg.crm_log_events
            WHERE {' AND '.join(where)}
        ),
        obj AS (
            SELECT day, object_type, guid_crm,
                   count(*)                                                      AS events,
                   count(*) FILTER (WHERE severity = 'error')                    AS errors,
                   greatest(count(*) FILTER (WHERE lower(trim(event_type)) = 'создание'), 1) AS attempts,
                   count(*) FILTER (WHERE message ~* '{_REQUEST_RX}')            AS request_events,
                   (array_agg(severity ORDER BY {EVENT_ORDER_DESC}))[1]          AS last_severity,
                   min(session_ts) FILTER (WHERE severity = 'error')             AS first_err_ts,
                   min(session_ts) FILTER (WHERE severity <> 'error' AND session_ts > last_err_ts)
                                                                                  AS recovered_ts
            FROM ev
            GROUP BY 1, 2, 3
        )
        SELECT day, object_type,
               count(*)                                                    AS objects,
               sum(events)::bigint                                         AS events,
               sum(errors)::bigint                                         AS errors,
               count(*) FILTER (WHERE errors > 0)                          AS error_objects,
               count(*) FILTER (WHERE errors = 0 AND last_severity <> 'error') AS ok,
               count(*) FILTER (WHERE errors > 0 AND last_severity <> 'error') AS fixed,
               count(*) FILTER (WHERE last_severity = 'error')             AS failed,
               sum(request_events)::bigint                                 AS request_events,
               count(*) FILTER (WHERE request_events > 0)                  AS requests,
               max(attempts)                                               AS max_attempts,
               avg(attempts)                                               AS avg_attempts,
               avg(errors) FILTER (WHERE {_FIXED})                         AS failed_before_fix,
               avg({_FIX_SECONDS}) FILTER (WHERE {_FIXED}) / 3600          AS fix_avg_h,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY {_FIX_SECONDS})
                   FILTER (WHERE {_FIXED}) / 3600                          AS fix_median_h,
               max({_FIX_SECONDS}) FILTER (WHERE {_FIXED}) / 3600          AS fix_max_h
        FROM obj
        GROUP BY 1, 2
        ORDER BY 1, objects DESC
    """


_INTS = ("objects", "events", "errors", "error_objects", "ok", "fixed", "failed",
         "request_events", "requests", "max_attempts")
_FLOATS = ("avg_attempts", "failed_before_fix", "fix_avg_h", "fix_median_h", "fix_max_h")


def _row(r):
    out = {"object_type": r["object_type"]}
    out.update({k: int(r[k] or 0) for k in _INTS})
    out.update({k: (round(float(r[k]), 1) if r[k] is not None else None) for k in _FLOATS})
    out["first_try_pct"] = round(out["ok"] / out["objects"] * 100) if out["objects"] else 0
    return out


def _empty_total():
    return _row({"object_type": TOTAL, **{k: 0 for k in _INTS}, **{k: None for k in _FLOATS}})


def get_flow_stats(date_from=None, date_to=None, object_type=None, by="total"):
    from .db import run
    where, params, norm = event_filters(date_from, date_to, object_type)
    by_day = by == "day"

    by_type = [_row(r) for r in run(_sql(where, False, True), params)]
    total_rows = run(_sql(where, False, False), params)
    total = _row(total_rows[0]) if total_rows else _empty_total()

    days, truncated = [], False
    if by_day:
        types_by_day, total_by_day = {}, {}
        for r in run(_sql(where, True, True), params):
            types_by_day.setdefault(r["day"], []).append(_row(r))
        for r in run(_sql(where, True, False), params):
            total_by_day[r["day"]] = _row(r)
        keys = sorted(types_by_day)
        if len(keys) > MAX_DAYS:
            truncated, keys = True, keys[-MAX_DAYS:]
        days = [{"day": d.isoformat(), "types": types_by_day[d], "total": total_by_day.get(d, _empty_total())}
                for d in keys]
    return {
        "filters": norm,
        "by": "day" if by_day else "total",
        "by_type": by_type,
        "total": total,
        "days": days,
        "truncated_days": truncated,
    }
