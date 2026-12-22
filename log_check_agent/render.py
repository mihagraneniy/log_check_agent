"""Детерминированный рендер ответов из данных БД (LLM цифры не пишет)."""

import json
import re
import textwrap

from .common import (
    _filters_str,
    _period_str,
    _period_warning,
    _plural_noun,
    _single_noun,
    classify_status,
    normalize_error_message,
)
from .config import MAX_COMBO_ITEMS, MAX_EVENTS_SHOWN, WRAP_WIDTH


def render_status_overview(res):
    if "error" in res:
        return "Докладываю: " + res["error"]
    f = res.get("filters", {})
    lines = [f"Докладываю: сводка по статусам {_period_str(f)}{_filters_str(f)}.",
             f"Всего записей: {res['total_rows']} по {res['unique_objects']} уникальным объектам."]
    warn = _period_warning(f)
    if warn:
        lines.insert(1, warn)
    cats = res.get("categories", {})
    s, e, o = cats.get("success", {}), cats.get("error", {}), cats.get("other", {})
    lines.append(f"✅ Успешно: {s.get('rows', 0)} зап. ({s.get('objects', 0)} об.)")
    lines.append(f"❌ С ошибками: {e.get('rows', 0)} зап. ({e.get('objects', 0)} об.)")
    if o.get("rows"):
        lines.append(f"⚪️ Другие статусы: {o.get('rows')} зап. ({o.get('objects', 0)} об.)")
    groups = res.get("by_object_type") or []
    if groups:
        lines += ["", "Разбивка по типам объектов:"]
        cur = None
        for g in groups:
            if g["object_type"] != cur:
                cur = g["object_type"]
                lines.append(f"  • {cur}:")
            kind = classify_status(g["status"])
            mark = "❌" if kind == "error" else ("✅" if kind == "success" else "⚪️")
            lines.append(f"      {mark} {g['status']} — {g['rows']} зап. ({g['objects']} об.)")
        lines.append("")
        lines.append("(число объектов суммируется по группам)")
    return "\n".join(lines)


def render_top_errors(res):
    if "error" in res:
        return "Докладываю: " + res["error"]

    f = res.get("filters", {})
    rare = res.get("order") == "asc"
    kind = "самые редкие" if rare else "самые частые"
    src = ("по незаполненным полям" if res.get("source") == "fields"
           else "по сообщениям из лога (path)")
    lines = [f"Докладываю: {kind} ошибки ({src}) {_period_str(f)}{_filters_str(f)}."]
    warn = _period_warning(f)
    if warn:
        lines.insert(1, warn)

    top = res.get("top") or []
    if not top:
        lines.append("Ошибок не найдено.")
        return "\n".join(lines)

    distinct = res.get("distinct_errors", len(top))
    n_objs = res.get("total_objects_with_errors", 0)
    lines.append(f"Объектов с ошибками: {n_objs}.")

    if rare and distinct <= len(top):
        lines.append(f"Видов ошибок всего {distinct} — «редкие» совпадают с «частыми» "
                     f"(сортировка наоборот):")
    else:
        lines.append(f"Уникальных видов ошибок: {distinct}. Показываю {len(top)}:")

    for i, it in enumerate(top, 1):
        share = it["objects"] / n_objs * 100 if n_objs else 0
        lines.append(f"  {i}. {it['error']} — {it['rows']} зап. "
                     f"({it['objects']} об., {share:.0f}% объектов)")

    combos = res.get("combos") or []
    if combos and (res.get("distinct_combos", 0) > 1 or len(combos[0]["combo"]) > 1):
        lines += ["", "Как сочетаются на одних и тех же объектах:"]
        for cb in combos:
            parts = cb["combo"][:MAX_COMBO_ITEMS]
            tail = " + …" if len(cb["combo"]) > MAX_COMBO_ITEMS else ""
            lines.append(f"  • {' + '.join(parts)}{tail} — {cb['objects']} об.")
    return "\n".join(lines)


def render_errors_summary(res):
    if res.get("total_rows", 0) == 0:
        return "Докладываю: " + res.get("message", "записей нет.")
    f = res.get("filters", {})
    lines = [
        f"Докладываю: {_period_str(f)}{_filters_str(f)} найдено "
        f"{res['total_rows']} записей по {res['unique_guids']} уникальным {_plural_noun(f)}.",
        f"Из них {res['rows_with_missing_fields']} содержат незаполненные поля.",
    ]
    warn = _period_warning(f)
    if warn:
        lines.insert(1, warn)
    if res.get("top_missing_fields"):
        lines += ["", "Наиболее часто отсутствуют:"]
        lines += [f"  • {fld} — {c} раз" for fld, c in res["top_missing_fields"][:5]]
    if res.get("rows_by_date"):
        lines += ["", "Распределение по датам:"]
        lines += [f"  • {d} — {c} записей" for d, c in sorted(res["rows_by_date"].items())]
    if res.get("sample_guids"):
        lines += ["", "Примеры объектов (можно запросить детали по guid):"]
        lines += [f"  • {g}" for g in res["sample_guids"][:5]]
    return "\n".join(lines)


def render_log_classification(res):
    if "error" in res:
        return "Докладываю: " + res["error"]
    f = res.get("filters", {})
    lines = [f"Докладываю: классификация лога НСИ {_period_str(f)}{_filters_str(f)}."]
    warn = _period_warning(f)
    if warn:
        lines.insert(1, warn)
    if res.get("truncated"):
        lines.insert(1, "⚠️ Лог очень большой — обработана часть данных, цифры занижены.")
    if res.get("total_messages", 0) == 0:
        lines.append("Сообщений за период не найдено.")
        return "\n".join(lines)

    lines.append(f"Пришло сообщений: {res['total_messages']} "
                 f"по {res['unique_objects']} уникальным {_plural_noun(f)}.")
    lines.append(f"✅ Заявки созданы по {res['objects_with_request']} объектам "
                 f"(создание НСИ: {res['created_new_objects']}, "
                 f"изменение НСИ: {res['created_change_objects']}).")
    if res.get("objects_blocked"):
        lines.append(f"⛔ Заявка НЕ создана по {res['objects_blocked']} объектам:")
        for b in res.get("blocked_breakdown") or []:
            lines.append(f"    • {b['category']} — {b['objects']} об.")
    others = (res.get("unique_objects", 0)
              - res.get("objects_with_request", 0)
              - res.get("objects_blocked", 0))
    if others > 0:
        lines.append(f"⚪️ Без признака заявки: {others} об. (только ошибки без исхода).")

    cats = res.get("by_category") or []
    if cats:
        lines += ["", "Категории (сообщений / объектов):"]
        for i, c in enumerate(cats, 1):
            lines.append(f"  {i}. {c['category']} — {c['messages']} сообщ. / {c['objects']} об.")

    total, unc = res.get("total_messages", 0), res.get("unclassified_messages", 0)
    if total:
        cov = (total - unc) / total * 100
        icon = "✅" if unc == 0 else "⚠️"
        by_model = res.get("classified_by_model", 0)
        how = f"правила + модель/разметка ({by_model} сообщ.)" if by_model else "правила"
        lines.append(f"{icon} Покрытие ({how}): {cov:.1f}% (не распознано {unc} из {total}).")
    descs = _descriptions([c["category"] for c in cats])
    if descs:
        lines += ["", "Что это значит:"]
        lines += [f"  • {c} — {d}" for c, d in descs]
    ex = res.get("unclassified_examples") or []
    if ex:
        lines += ["", "Примеры нераспознанных сообщений:"]
        lines += [f"  • {e}" for e in ex[:5]]
    return "\n".join(lines)


def _event_label(ev):
    """Человекочитаемое название шага пайплайна."""
    name = str(ev.get("event") or ev.get("stage") or ev.get("status") or "Событие").strip()
    return name or "Событие"


def _event_severity(ev):
    value = str(ev.get("severity") or "").strip().lower()
    if value in ("error", "ошибка", "failed", "fail"):
        return "error"
    if value in ("ok", "success", "успешно", "warning", "warn", "info"):
        return value
    return "info"


def build_processing_pipeline(events):
    """Строит попытки обработки из полной последовательности path.

    Новая попытка начинается на событии «Создание». Если явного начала
    нет, события остаются в общей попытке. Timestamp не используется для
    определения порядка: при совпадении времени важен порядок в path.
    """
    attempts = []
    current = None
    for ev in events or []:
        label = _event_label(ev)
        if label.casefold() == "создание":
            if current:
                attempts.append(current)
            current = {"timestamp": ev.get("t"), "steps": []}
        if current is None:
            current = {"timestamp": ev.get("t"), "steps": []}
        current["steps"].append(ev)
        if _event_severity(ev) == "error":
            attempts.append(current)
            current = None
    if current:
        attempts.append(current)
    return attempts


def render_object_diagnostic(res):
    """Подробная техническая диагностика объекта (режим /diag, перенесён из v9).
    Время события из path и время строки БД выводятся раздельно."""
    if "error" in res:
        return "Объект не найден: " + res["error"]

    tl = res.get("events_timeline") or []
    lines = [
        "OBJECT DIAGNOSTICS",
        f"GUID: {res.get('guid') or '—'}",
        f"TYPE: {res.get('object_type') or 'тип не определён'}",
        f"CURRENT_STATUS: {res.get('status') or 'неизвестен'}",
        f"DB_ROWS: {res.get('db_rows', 0)}",
        f"PATH_EVENTS: {res.get('total_events', 0)}",
        f"ERROR_EVENTS: {res.get('total_errors', 0)}",
    ]
    if res.get("first_event"):
        lines.append(f"EVENT_TIME_RANGE: {res['first_event']} .. {res.get('last_event')}")
    else:
        lines.append("EVENT_TIME_RANGE: unavailable (path events contain no timestamps)")
    db_range = res.get("db_row_time_range") or []
    if db_range:
        lines.append(f"DB_ROW_TIME_RANGE: {db_range[0]} .. {db_range[-1]}")
    if res.get("missing_fields"):
        lines += ["MISSING_FIELDS:"] + [f"  - {field}" for field in res["missing_fields"]]
    if res.get("affected_fields"):
        lines += ["ERROR_FIELDS:"] + [f"  - {field}" for field in res["affected_fields"]]
    if res.get("error_summary"):
        lines.append("ERROR_SIGNATURES:")
        lines += [f"  - [{count}] {message}" for message, count in res["error_summary"]]
    if tl:
        shown = tl[-MAX_EVENTS_SHOWN:]
        lines.append(f"EVENTS (showing {len(shown)} of {len(tl)}; path order):")
        for ev in shown:
            timestamp = ev.get("t") or "NO_EVENT_TIMESTAMP"
            severity = (ev.get("severity") or "info").upper()
            details = [f"severity={severity}", f"event={ev.get('event') or '?'}"]
            stage = ev.get("stage") or ev.get("step")
            if stage:
                details.append(f"stage={stage}")
            if ev.get("field"):
                details.append(f"field={ev['field']}")
            if ev.get("place"):
                details.append(f"place={ev['place']}")
            if ev.get("message"):
                details.append(f"message={normalize_error_message(ev['message'], max_len=300)}")
            if ev.get("_row_index"):
                details.append(f"row={ev['_row_index']}/{ev.get('_path_index')}")
            if not ev.get("t") and ev.get("_db_last_ts"):
                details.append(f"db_row_ts={ev['_db_last_ts']}")
            lines.append(f"  {timestamp} | " + " | ".join(details))
    return "\n".join(lines)


def render_object_details(res, mode="normal"):
    if mode == "diagnostic":
        return render_object_diagnostic(res)
    if "error" in res:
        return "Докладываю: " + res["error"]

    events = res.get("events_timeline") or []
    attempts = build_processing_pipeline(events)

    # Статус последней попытки определяется по последнему событию
    if attempts and attempts[-1].get("steps"):
        last_event = attempts[-1]["steps"][-1]

        if _event_severity(last_event) == "error":
            last_attempt_status = "Ошибка"
        else:
            last_attempt_status = _event_label(last_event)
    else:
        last_attempt_status = res.get("status") or "Неизвестно"

    lines = [
        f"OBJECT: {_single_noun(res.get('object_type'))} {res.get('guid')}",
        f"CURRENT STATUS: {last_attempt_status}",
        f"DB ROWS: {res.get('db_rows', 0)} | PIPELINE EVENTS: {res.get('total_events', 0)} | ERROR EVENTS: {res.get('total_errors', 0)}",
    ]
    if res.get("first_event") or res.get("last_event"):
        lines.append(f"Период событий: {res.get('first_event')} .. {res.get('last_event')}")
    db_range = res.get("db_row_time_range") or []
    if db_range:
        lines.append(f"Время строк представления БД: {db_range[0]} .. {db_range[-1]}")

    events = res.get("events_timeline") or []
    if events:
        attempts = build_processing_pipeline(events)
        lines += ["", f"PIPELINE / ИСТОРИЯ ОБРАБОТКИ ({len(attempts)} попыток):"]
        shown_attempts = attempts[-MAX_EVENTS_SHOWN:]
        for attempt_no, attempt in enumerate(shown_attempts, 1):
            t = str(attempt.get("timestamp") or "")[:19].replace("T", " ")
            lines.append("")
            lines.append(f"  Попытка {attempt_no}" + (f" — {t}" if t else ""))
            steps = attempt.get("steps") or []
            for step_no, ev in enumerate(steps):
                severity = _event_severity(ev)
                marker = "❌" if severity == "error" else ("✅" if severity in ("ok", "success") else "•")
                label = _event_label(ev)
                prefix = "    " if step_no == 0 else "      ↓ "
                detail = ev.get("message") or ev.get("place")
                line = f"{prefix}{marker} {label}"
                if ev.get("field"):
                    line += f" [поле: {ev['field']}]"
                if detail:
                    line += f" — {normalize_error_message(detail) if severity == 'error' else str(detail)}"
                lines.append(line)

    if res.get("error_summary"):
        lines += ["", "Сводка ошибок:"]
        lines += [f"  • {message} — {count} раз" for message, count in res["error_summary"][:10]]
    if res.get("affected_fields"):
        lines += ["", "Проблемные поля:"]
        lines += [f"  • {field}" for field in res["affected_fields"]]

    return "\n".join(lines)


_SOURCE = {"rules": "правила", "label": "разметка", "model": "модель", "none": "—"}


def _descriptions(categories, limit=10):
    """[(категория, описание)] из кеша описаний (их пишет выбранная модель)."""
    try:
        from .errors.store import get_descriptions
        have = get_descriptions()
    except Exception:  # noqa: BLE001 — нет файла/папки: просто без описаний
        return []
    return [(c, have[c]["text"]) for c in categories[:limit] if c in have]


def _stats_block(b, scope):
    lines = [f"▌ {b['object_type']}: всего {b['total_messages']} сообщ. "
             f"по {b['unique_objects']} уникальным объектам",
             f"  {scope}: {b['error_messages']} сообщ. ({b['share_error_messages']}% всех) · "
             f"{b['error_objects']} об. ({b['share_error_objects']}% уникальных)"]
    for i, c in enumerate(b["categories"][:10], 1):
        lines.append(f"  {i}. {c['category']} — {c['messages']} сообщ. ({c['share_messages']}% всех) · "
                     f"{c['objects']} об. ({c['share_objects']}% уникальных) "
                     f"[{_SOURCE.get(c['source'], c['source'])}]")
    if len(b["categories"]) > 10:
        lines.append(f"  … и ещё категорий: {len(b['categories']) - 10}")
    return lines


def render_error_stats(res):
    if "error" in res:
        return "Докладываю: " + res["error"]
    f = res.get("filters", {})
    lines = [f"Докладываю: статистика ошибок {_period_str(f)}{_filters_str(f)}."]
    warn = _period_warning(f)
    if warn:
        lines.append(warn)
    if res.get("truncated"):
        lines.append("⚠️ Данных очень много — обработана часть, цифры занижены.")
    by_type = res.get("by_type") or []
    if not by_type:
        lines.append("Сообщений за период не найдено.")
        return "\n".join(lines)

    scope = "ошибки и предупреждения" if res.get("errors_only", True) else "все сообщения"
    lines.append("Доли: от всех сообщений типа и от уникальных объектов типа за период.")
    blocks = ([res["overall"]] if len(by_type) > 1 else []) + by_type
    for b in blocks:
        lines += [""] + _stats_block(b, scope)

    descs = _descriptions([c["category"] for c in res["overall"]["categories"]])
    if descs:
        lines += ["", "Что это значит:"]
        lines += [f"  • {c} — {d}" for c, d in descs]

    unknown = res.get("unknown_templates") or []
    clf = (res.get("classifier") or {})
    meta = clf.get("meta") or {}
    lines.append("")
    if clf.get("trained"):
        lines.append(f"Классификатор: правила + модель от {meta.get('trained_at', '?')[:16].replace('T', ' ')}"
                     f" ({meta.get('samples', 0)} шаблонов, ручных меток: {clf.get('labels', 0)}).")
    else:
        lines.append("Классификатор: только правила — модель ещё не обучена.")
    if unknown:
        lines.append(f"Нераспознанных шаблонов: {len(unknown)}+ — разметьте их на вкладке «Ошибки» "
                     "и переобучите модель.")
    lines.append("Одно сообщение может попасть в несколько категорий — доли в сумме бывают > 100%.")
    return "\n".join(lines)


RENDERERS = {
    "get_error_stats": render_error_stats,
    "get_crm_errors": render_errors_summary,
    "get_status_overview": render_status_overview,
    "get_top_errors": render_top_errors,
    "get_object_details": render_object_details,
    "classify_log_errors": render_log_classification,
}


# ---------------- Перенос длинных строк и склейка разделов ----------------
def _wrap_lines(lines, width=WRAP_WIDTH):
    out = []
    for ln in lines:
        if not ln.strip() or len(ln) <= width:
            out.append(ln)
            continue
        indent = re.match(r"\s*", ln).group(0)
        out.extend(textwrap.wrap(
            ln, width=width, subsequent_indent=indent + "    ",
            break_long_words=False, break_on_hyphens=False,
        ) or [ln])
    return out


def _top_sig(res):
    return tuple(sorted((it.get("error", ""), it.get("rows", 0))
                        for it in res.get("top") or []))


def render_combined(executed, mode="normal"):
    """executed: [(имя_инструмента, аргументы, результат)].
    mode: "normal" — отчёт, "diagnostic" — подробная диагностика объектов."""
    sig_idx = {}
    parts = []
    for name, args, res in executed:
        if (name == "get_top_errors" and "error" not in res
                and (res.get("top") or [])):
            sig = _top_sig(res)
            if sig in sig_idx:
                rarest = min(res["top"], key=lambda it: (it["rows"], it["error"]))
                parts[sig_idx[sig]] += (
                    f"\n\nСамая редкая из них: «{rarest['error']}» — "
                    f"{rarest['rows']} зап. ({rarest['objects']} об.)."
                )
                continue
            sig_idx[sig] = len(parts)
        r = RENDERERS.get(name)
        if name == "get_object_details":
            body = render_object_details(res, mode=mode)
        else:
            body = r(res) if r else json.dumps(res, ensure_ascii=False, default=str)
        parts.append(body)

    if len(parts) > 1:
        parts = [f"───── Раздел {i} ─────\n{p}" for i, p in enumerate(parts, 1)]
    text = "\n\n".join(parts)
    return "\n".join(_wrap_lines(text.split("\n")))
