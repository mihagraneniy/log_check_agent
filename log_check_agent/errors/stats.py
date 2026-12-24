"""Статистика ошибок по типу объекта за период (период — как у всех инструментов, common.EVENT_DAY).

По каждому типу и по всем типам вместе:
  записей          — все события типа за период;
  объектов         — уникальные guid;
  сообщений        — события с текстом; разных — по шаблону текста;
  ошибок           — события с severity=error; разных — по шаблону текста;
  повторяемость    — сколько раз приходит одно и то же сообщение (в среднем и максимум)
                     и сколько раз одна и та же ошибка повторяется у одного объекта.
«Одинаковые» сообщения — с одним шаблоном (normalize.to_template: guid, даты, числа и
значения в кавычках не различаются).

Категории: доля от всех сообщений типа и от уникальных объектов типа. Одно сообщение
может попасть в несколько категорий правил, поэтому доли в сумме бывают больше 100%.
"""

from collections import Counter, defaultdict

from .. import config
from ..common import event_filters, normalize_error_message
from .classifier import UNKNOWN, get_classifier, status
from .normalize import to_template

TYPE_FALLBACK = "(без типа)"
ALL_TYPES = "Все типы"
SAMPLES_PER_CATEGORY = 3
UNKNOWN_TEMPLATES_SHOWN = 20
NO_TEXT = "Ошибка без текста"         # префикс для ошибок без сообщения (категория — по нему)
COUNTED = ("error", "warning")   # что считается «ошибкой» для категорий при errors_only


def fetch(date_from=None, date_to=None, object_type=None):
    """(итоги по типам, строки (тип, guid, сообщение, severity, n), фильтры, обрезано ли)."""
    from ..db import run
    where, params, norm = event_filters(date_from, date_to, object_type)
    type_expr = f"coalesce(nullif(trim(object_type),''), '{TYPE_FALLBACK}')"
    cond = " AND ".join(where)
    totals = run(f"""
        SELECT {type_expr} AS object_type,
               count(*)                                   AS records,
               count(DISTINCT guid_crm)                   AS objects,
               count(*) FILTER (WHERE severity = 'error') AS errors
        FROM stg.crm_log_events WHERE {cond}
        GROUP BY 1
    """, params)
    # Ошибка без текста тоже ошибка: иначе сумма по категориям не сходится с числом ошибок
    msg_expr = (f"coalesce(nullif(trim(message), ''), CASE WHEN severity = 'error' THEN "
                f"'{NO_TEXT}: ' || coalesce(nullif(trim(place), ''), 'место не указано') END)")
    rows = run(f"""
        SELECT {type_expr} AS object_type, guid_crm::text AS guid_crm, {msg_expr} AS message,
               severity, count(*) AS n
        FROM stg.crm_log_events
        WHERE {cond} AND {msg_expr} IS NOT NULL
        GROUP BY 1, 2, 3, 4
        LIMIT {config.MAX_LOG_ROWS + 1}
    """, params)
    truncated = len(rows) > config.MAX_LOG_ROWS
    return totals, rows[:config.MAX_LOG_ROWS], norm, truncated


class _NoText:
    """Ошибка без сообщения: своя категория, а не «Не распознано»."""
    categories = [NO_TEXT]
    source = "rules"


def _pct(part, whole):
    return round(part / whole * 100, 1) if whole else 0.0


class _Acc:
    """Счётчики одного блока (типа или «все типы»)."""

    def __init__(self):
        self.messages = 0
        self.tpl = Counter()                 # шаблон -> сообщений
        self.err_tpl = Counter()             # шаблон ошибки -> событий
        self.err_pairs = Counter()           # (guid, шаблон ошибки) -> событий
        self.cat_msgs = Counter()
        self.cat_objs = defaultdict(set)
        self.counted_msgs = 0
        self.counted_objs = set()

    def add(self, guid, tpl, severity, n, cats):
        self.messages += n
        self.tpl[tpl] += n
        if severity == "error":
            self.err_tpl[tpl] += n
            self.err_pairs[(guid, tpl)] += n
        if cats is None:
            return
        self.counted_msgs += n
        if guid:
            self.counted_objs.add(guid)
        for cat in cats:
            self.cat_msgs[cat] += n
            if guid:
                self.cat_objs[cat].add(guid)


def aggregate(totals, rows, classifier=None, errors_only=True):
    """Чистая агрегация (без БД) — её же гоняют тесты.
    totals: object_type, records, objects, errors (records/errors можно не давать).
    rows: object_type, guid_crm, message, severity, n (без severity — считается ошибкой)."""
    clf = classifier or get_classifier()
    tot = {t["object_type"]: t for t in totals}
    acc = defaultdict(_Acc)
    overall = _Acc()
    src, samples = {}, defaultdict(list)
    unknown = defaultdict(lambda: [0, set()])
    cache = {}

    for r in rows:
        ot, guid, text, n = r["object_type"], r.get("guid_crm"), r.get("message"), int(r["n"])
        sev = str(r.get("severity") or "error").lower()
        tpl = to_template(text)
        cats = None
        if not errors_only or sev in COUNTED:
            if text not in cache:
                cache[text] = (_NoText() if isinstance(text, str) and text.startswith(NO_TEXT)
                               else clf.classify(text))
            c = cache[text]
            cats = c.categories or [UNKNOWN]
            for cat in cats:
                src.setdefault(cat, c.source)
                if len(samples[cat]) < SAMPLES_PER_CATEGORY and text:
                    short = normalize_error_message(text, max_len=200)
                    if short not in samples[cat]:
                        samples[cat].append(short)
            if not c.categories:
                u = unknown[tpl]
                u[0] += n
                if guid:
                    u[1].add(guid)
        acc[ot].add(guid, tpl, sev, n, cats)
        overall.add(guid, tpl, sev, n, cats)

    def block(name, a, t):
        objects = int(t.get("objects", 0))
        err_events = sum(a.err_pairs.values())
        cats = []
        for cat, m in a.cat_msgs.most_common():
            o = len(a.cat_objs[cat])
            cats.append({"category": cat, "source": src.get(cat, "none"),
                         "messages": m, "share_messages": _pct(m, a.messages),
                         "objects": o, "share_objects": _pct(o, objects)})
        return {
            "object_type": name,
            "records": int(t.get("records", a.messages)),
            "unique_objects": objects,
            "total_messages": a.messages,
            "unique_messages": len(a.tpl),
            "errors": int(t.get("errors", err_events)),
            "unique_errors": len(a.err_tpl),
            "msg_repeat_avg": round(a.messages / len(a.tpl), 1) if a.tpl else 0.0,
            "msg_repeat_max": max(a.tpl.values(), default=0),
            "err_repeat_avg": round(err_events / len(a.err_pairs), 1) if a.err_pairs else 0.0,
            "err_repeat_max": max(a.err_pairs.values(), default=0),
            "error_messages": a.counted_msgs,
            "error_objects": len(a.counted_objs),
            "share_error_messages": _pct(a.counted_msgs, a.messages),
            "share_error_objects": _pct(len(a.counted_objs), objects),
            "categories": cats,
        }

    types = sorted(set(tot) | set(acc),
                   key=lambda t: -int((tot.get(t) or {}).get("records", acc[t].messages)))
    by_type = [block(ot, acc[ot], tot.get(ot) or {}) for ot in types]
    # Итог: guid не делится между типами, поэтому объекты складываются
    all_t = {"records": sum(b["records"] for b in by_type),
             "objects": sum(b["unique_objects"] for b in by_type),
             "errors": sum(b["errors"] for b in by_type)}
    unknown_top = sorted(unknown.items(), key=lambda kv: -kv[1][0])[:UNKNOWN_TEMPLATES_SHOWN]
    return {
        "by_type": by_type,
        "overall": block(ALL_TYPES, overall, all_t),
        "samples": dict(samples),
        "unknown_templates": [{"template": t, "messages": v[0], "objects": len(v[1])}
                              for t, v in unknown_top],
    }


def get_error_stats(date_from=None, date_to=None, object_type=None, errors_only=True):
    totals, rows, norm, truncated = fetch(date_from, date_to, object_type)
    res = aggregate(totals, rows, errors_only=errors_only)
    res.update({"filters": norm, "errors_only": bool(errors_only), "truncated": truncated,
                "classifier": status()})
    return res
