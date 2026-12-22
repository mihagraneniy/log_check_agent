"""Статистика ошибок по типу объекта: доля от всех сообщений типа и от уникальных объектов типа.

Знаменатели считаются по ВСЕМ сообщениям типа за период (любой severity),
числитель — по сообщениям категории. Одно сообщение может попасть в несколько
категорий правил, поэтому доли по категориям в сумме бывают больше 100%.
"""

from collections import Counter, defaultdict

from .. import config
from ..common import _norm_date
from ..common import normalize_error_message
from .classifier import UNKNOWN, get_classifier, status
from .normalize import to_template

TYPE_FALLBACK = "(без типа)"
SAMPLES_PER_CATEGORY = 3
UNKNOWN_TEMPLATES_SHOWN = 20


def _filters(date_from, date_to, object_type):
    where, params = ["1=1"], {}
    df, dt = _norm_date(date_from), _norm_date(date_to)
    if df and dt and df > dt:
        df, dt = dt, df
    if df:
        where.append("ingest_date >= %(df)s")
        params["df"] = df
    if dt:
        where.append("ingest_date <= %(dt)s")
        params["dt"] = dt
    if object_type:
        where.append("coalesce(object_type,'') ILIKE %(ot)s")
        params["ot"] = f"%{object_type}%"
    return where, params, {"date_from": df, "date_to": dt, "object_type": object_type}


def fetch(date_from=None, date_to=None, object_type=None, errors_only=True):
    """(итоги по типам, строки (тип, guid, сообщение, severity, n), фильтры, обрезано ли)."""
    from ..db import run
    where, params, norm = _filters(date_from, date_to, object_type)
    type_expr = f"coalesce(nullif(trim(object_type),''), '{TYPE_FALLBACK}')"
    totals = run(f"""
        SELECT {type_expr} AS object_type, count(*) AS messages,
               count(DISTINCT guid_crm) AS objects
        FROM stg.crm_log_events WHERE {' AND '.join(where)}
        GROUP BY 1
    """, params)
    w = list(where)
    if errors_only:
        w.append("severity IN ('error', 'warning')")
    rows = run(f"""
        SELECT {type_expr} AS object_type, guid_crm, message, count(*) AS n
        FROM stg.crm_log_events WHERE {' AND '.join(w)}
        GROUP BY 1, 2, 3
        LIMIT {config.MAX_LOG_ROWS + 1}
    """, params)
    truncated = len(rows) > config.MAX_LOG_ROWS
    return totals, rows[:config.MAX_LOG_ROWS], norm, truncated


def aggregate(totals, rows, classifier=None):
    """Чистая агрегация (без БД) — её же гоняют тесты."""
    clf = classifier or get_classifier()
    tot = {t["object_type"]: (int(t["messages"]), int(t["objects"])) for t in totals}

    # тип -> категория -> счётчики
    msgs = defaultdict(Counter)
    objs = defaultdict(lambda: defaultdict(set))
    src = {}
    samples = defaultdict(list)
    err_msgs, err_objs = Counter(), defaultdict(set)
    unknown = defaultdict(lambda: [0, set()])

    for r in rows:
        ot, guid, text, n = r["object_type"], r.get("guid_crm"), r.get("message"), int(r["n"])
        c = clf.classify(text)
        cats = c.categories or [UNKNOWN]
        err_msgs[ot] += n
        if guid:
            err_objs[ot].add(guid)
        for cat in cats:
            msgs[ot][cat] += n
            if guid:
                objs[ot][cat].add(guid)
            src.setdefault(cat, c.source)
            if len(samples[cat]) < SAMPLES_PER_CATEGORY and text:
                short = normalize_error_message(text, max_len=200)
                if short not in samples[cat]:
                    samples[cat].append(short)
        if not c.categories:
            u = unknown[to_template(text)]
            u[0] += n
            if guid:
                u[1].add(guid)

    def block(ot, m_counter, o_sets, total_m, total_o, e_m, e_o):
        cats = []
        for cat, m in m_counter.most_common():
            o = len(o_sets[cat])
            cats.append({
                "category": cat, "source": src.get(cat, "none"),
                "messages": m, "share_messages": round(m / total_m * 100, 1) if total_m else 0.0,
                "objects": o, "share_objects": round(o / total_o * 100, 1) if total_o else 0.0,
            })
        return {"object_type": ot, "total_messages": total_m, "unique_objects": total_o,
                "error_messages": e_m, "error_objects": e_o,
                "share_error_messages": round(e_m / total_m * 100, 1) if total_m else 0.0,
                "share_error_objects": round(e_o / total_o * 100, 1) if total_o else 0.0,
                "categories": cats}

    types = sorted(set(tot) | set(msgs), key=lambda t: -tot.get(t, (0, 0))[0])
    by_type = [block(ot, msgs[ot], objs[ot], *tot.get(ot, (0, 0)),
                     err_msgs[ot], len(err_objs[ot])) for ot in types]

    # Итог по всем типам. Уникальные объекты — сумма по типам (guid не делится между типами).
    all_m, all_o = Counter(), defaultdict(set)
    for ot in msgs:
        all_m.update(msgs[ot])
        for cat, s in objs[ot].items():
            all_o[cat] |= s
    overall = block("Все типы", all_m, all_o,
                    sum(v[0] for v in tot.values()), sum(v[1] for v in tot.values()),
                    sum(err_msgs.values()), len(set().union(*err_objs.values()) if err_objs else set()))

    unknown_top = sorted(unknown.items(), key=lambda kv: -kv[1][0])[:UNKNOWN_TEMPLATES_SHOWN]
    return {
        "by_type": by_type,
        "overall": overall,
        "samples": {k: v for k, v in samples.items()},
        "unknown_templates": [{"template": t, "messages": v[0], "objects": len(v[1])}
                              for t, v in unknown_top],
    }


def get_error_stats(date_from=None, date_to=None, object_type=None, errors_only=True):
    totals, rows, norm, truncated = fetch(date_from, date_to, object_type, errors_only)
    res = aggregate(totals, rows)
    res.update({"filters": norm, "errors_only": bool(errors_only), "truncated": truncated,
                "classifier": status()})
    return res
