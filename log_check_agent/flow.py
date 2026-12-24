"""Поток в интеграцию: сколько объектов каждого типа пришло за период (или по дням)
и чем закончилась их обработка.

Объект попадает в день/период, если у него там были события (common.EVENT_DAY).
Статус — по последнему событию объекта в этом дне/периоде, как во всех отчётах:
  успешно    — ошибок не было;
  исправлено — ошибки были, последняя попытка прошла;
  в ошибке   — последняя попытка закончилась ошибкой.
Заявки НСИ — объекты, по которым в логе есть «Создана Заявка на создание/изменение НСИ».
"""

from .common import EVENT_DAY, EVENT_ORDER_DESC, event_filters

TYPE_FALLBACK = "(без типа)"
MAX_DAYS = 62            # по дням — не больше двух месяцев, дальше только итог

_REQUEST_RX = r"Создана\s+Заявка\s+на\s+(создание|изменение)\s+НСИ"


def _sql(where, by_day):
    grp = f"{EVENT_DAY}" if by_day else "NULL::date"
    return f"""
        WITH obj AS (
            SELECT {grp}                                             AS day,
                   coalesce(nullif(trim(object_type), ''), '{TYPE_FALLBACK}') AS object_type,
                   guid_crm,
                   count(*)                                          AS events,
                   count(*) FILTER (WHERE severity = 'error')        AS errors,
                   bool_or(message ~* '{_REQUEST_RX}')               AS request,
                   (array_agg(severity ORDER BY {EVENT_ORDER_DESC}))[1] AS last_severity
            FROM stg.crm_log_events
            WHERE {' AND '.join(where)}
            GROUP BY 1, 2, 3
        )
        SELECT day, object_type,
               count(*)                                                   AS objects,
               sum(events)::bigint                                        AS events,
               sum(errors)::bigint                                        AS errors,
               count(*) FILTER (WHERE errors = 0 AND last_severity <> 'error') AS ok,
               count(*) FILTER (WHERE errors > 0 AND last_severity <> 'error') AS fixed,
               count(*) FILTER (WHERE last_severity = 'error')            AS failed,
               count(*) FILTER (WHERE request)                            AS requests
        FROM obj
        GROUP BY 1, 2
        ORDER BY 1, objects DESC
    """


_KEYS = ("objects", "events", "errors", "ok", "fixed", "failed", "requests")


def _row(r):
    return {"object_type": r["object_type"], **{k: int(r[k] or 0) for k in _KEYS}}


def _sum(rows, name):
    total = {"object_type": name, **{k: 0 for k in _KEYS}}
    for r in rows:
        for k in _KEYS:
            total[k] += r[k]
    return total


def get_flow_stats(date_from=None, date_to=None, object_type=None, by="total"):
    from .db import run
    where, params, norm = event_filters(date_from, date_to, object_type)
    by_day = by == "day"
    rows = run(_sql(where, by_day), params)

    by_type = [_row(r) for r in rows if not by_day]
    days, truncated = [], False
    if by_day:
        grouped = {}
        for r in rows:
            grouped.setdefault(r["day"], []).append(_row(r))
        keys = sorted(grouped)
        if len(keys) > MAX_DAYS:
            truncated, keys = True, keys[-MAX_DAYS:]
        days = [{"day": d.isoformat(), "types": grouped[d], "total": _sum(grouped[d], "Всего")}
                for d in keys]
        # итог по типам за весь период: объект, приходивший в разные дни, считается в каждом дне,
        # поэтому для периода отдельно считаем уникальные объекты
        by_type = [_row(r) for r in run(_sql(where, False), params)]
    return {
        "filters": norm,
        "by": "day" if by_day else "total",
        "by_type": by_type,
        "total": _sum(by_type, "Всего"),
        "days": days,
        "truncated_days": truncated,
    }
