"""Детерминированный рендер ответов из данных БД (LLM цифры не пишет)."""

import json
from collections import Counter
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


def _plural(n, one, few, many):
    """1 попытка, 2 попытки, 5 попыток."""
    n = abs(int(n or 0))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _dt(value):
    """2026-11-30T16:27:06 -> 30.11.2026 16:27 (для протокола)."""
    text = str(value or "")
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?", text)
    if not m:
        return text
    y, mo, d, hh, mm = m.groups()
    return f"{d}.{mo}.{y}" + (f" {hh}:{mm}" if hh else "")


_MARKS = {"error": "❌", "fixed": "🔧", "success": "✅", "other": "⚠"}


def _human_period(f):
    """«за 23.12.2026» / «с 01.12.2026 по 23.12.2026» — для руководства, без ISO."""
    df, dt = f.get("date_from"), f.get("date_to")
    if df and dt and df == dt:
        return f"за {_dt(df)}"
    if df or dt:
        return (f"с {_dt(df)}" if df else "с начала") + (f" по {_dt(dt)}" if dt else " по сегодня")
    return "за всё время"


def _pct_of(part, whole):
    return f"{part / whole * 100:.0f}%" if whole else "0%"


def _verdict(failed, total):
    """Оценка обстановки по доле застрявших."""
    share = failed / total * 100 if total else 0
    if not failed:
        return "штатно", "всё, что пришло, обработано."
    if share < 2:
        return "штатно", "застрявших единицы, разобрать в рабочем порядке."
    if share < 10:
        return "требует внимания", "доля застрявших заметная — нужен разбор по главной причине."
    return "критично", "застревает каждый десятый объект и больше — нужна срочная реакция."


def render_status_overview(res):
    """Обстановка для руководства: итог, где застряло и почему, скорость, вывод."""
    if "error" in res:
        return "Докладываю: " + res["error"]
    f = res.get("filters", {})
    total = res.get("unique_objects", 0)
    cats = res.get("categories", {})
    k = {key: (cats.get(key) or {}).get("objects", 0) for key in ("success", "fixed", "error", "other")}
    passed = k["success"] + k["fixed"] + k["other"]
    failed = k["error"]
    flow = res.get("flow") or {}
    ftotal = flow.get("total") or {}

    lines = [f"Докладываю обстановку {_human_period(f)}{_filters_str(f)}."]
    warn = _period_warning(f)
    if warn:
        lines.append(warn)
    if not total:
        lines += ["", "Объектов за период не поступало."]
        return "\n".join(lines)

    status, advice = _verdict(failed, total)
    lines += ["", f"ИТОГ: {status}.",
              f"  Поступило объектов: {total}.",
              f"  Прошли: {passed} ({_pct_of(passed, total)})"
              + (f" — с первой попытки {k['success']}, после исправления {k['fixed']}" if k["fixed"] else "")
              + ".",
              f"  Застряли: {failed} ({_pct_of(failed, total)})."]

    # где застряло — по типам, только где есть застрявшие
    per_type = {}
    for g in res.get("by_object_type") or []:
        t = per_type.setdefault(g["object_type"], {"total": 0, "failed": 0})
        t["total"] += g["objects"]
        if classify_status(g["status"]) == "error":
            t["failed"] += g["objects"]
    stuck = sorted(((name, v) for name, v in per_type.items() if v["failed"]), key=lambda x: -x[1]["failed"])
    if stuck:
        lines += ["", "Где застряло:"]
        lines += [f"  • {name} — {v['failed']} из {v['total']} ({_pct_of(v['failed'], v['total'])})"
                  for name, v in stuck[:6]]
    reasons = res.get("top_reasons") or []
    if reasons:
        lines += ["", "Главные причины:"]
        lines += [f"  {i}. {_short(r, 90)} — {c} об." for i, (r, c) in enumerate(reasons, 1)]

    if ftotal:
        speed = [f"объект отправляют до ×{ftotal.get('max_attempts', 1)} раз (в среднем ×{ftotal.get('avg_attempts')})"]
        if ftotal.get("fix_avg_h") is not None:
            speed.insert(0, f"ошибку исправляют в среднем за {_dur(ftotal['fix_avg_h'])} "
                            f"(медиана {_dur(ftotal.get('fix_median_h'))})")
        lines += ["", "Скорость: " + "; ".join(speed) + "."]

    if len(per_type) > 1:
        lines += ["", "По типам:"]
        lines += [f"  • {name}: поступило {v['total']}, прошло {v['total'] - v['failed']}, застряло {v['failed']}"
                  for name, v in sorted(per_type.items(), key=lambda x: -x[1]["total"])]

    concl = advice
    if stuck and reasons:
        concl += f" Начать с: {stuck[0][0]}, причина №1 — «{_short(reasons[0][0], 70)}»."
    lines += ["", "Вывод: " + concl]
    return "\n".join(lines)


def render_top_errors(res):
    if "error" in res:
        return "Докладываю: " + res["error"]

    f = res.get("filters", {})
    rare = res.get("order") == "asc"
    kind = "самые редкие" if rare else "самые частые"
    src = ("по незаполненным полям" if res.get("source") == "fields"
           else "по сообщениям об ошибках")
    lines = [f"Докладываю: {kind} нарушения ({src}) {_period_str(f)}{_filters_str(f)}."]
    warn = _period_warning(f)
    if warn:
        lines.insert(1, warn)

    top = res.get("top") or []
    if not top:
        lines.append("Нарушений не выявлено.")
        return "\n".join(lines)

    distinct = res.get("distinct_errors", len(top))
    n_objs = res.get("total_objects_with_errors", 0)
    lines.append(f"Объектов с нарушениями: {n_objs} (включая уже исправленные).")

    if rare and distinct <= len(top):
        lines.append(f"Видов нарушений всего {distinct} — «редкие» совпадают с «частыми» "
                     f"(сортировка наоборот):")
    else:
        lines.append(f"Разных видов нарушений: {distinct}. Показываю {len(top)}:")

    for i, it in enumerate(top, 1):
        share = it["objects"] / n_objs * 100 if n_objs else 0
        lines.append(f"  {i}. {it['error']} — {it['objects']} об. ({share:.0f}%)")

    combos = res.get("combos") or []
    if combos and (res.get("distinct_combos", 0) > 1 or len(combos[0]["combo"]) > 1):
        lines += ["", "Как сочетаются на одних и тех же объектах:"]
        for cb in combos:
            parts = cb["combo"][:MAX_COMBO_ITEMS]
            tail = " + …" if len(cb["combo"]) > MAX_COMBO_ITEMS else ""
            lines.append(f"  • {' + '.join(parts)}{tail} — {cb['objects']} об.")
    if not rare:
        lines += ["", f"Заключение: главный нарушитель — «{top[0]['error']}», "
                      f"{top[0]['objects']} об."]
    return "\n".join(lines)


def render_errors_summary(res):
    total = res.get("total_objects", 0)
    f = res.get("filters", {})
    fixed = res.get("fixed_objects", 0)
    if not total:
        text = "Докладываю: " + res.get("message", "объектов не найдено.")
        if fixed:
            text += f"\nЗато исправилось за период: {fixed} об. — ошибки были, последняя попытка прошла."
        return text
    st = f.get("status") or ""
    lines = [f"Докладываю: {_period_str(f)}{_filters_str(f)} найдено "
             f"{total} {_plural(total, 'объект', 'объекта', 'объектов')}."]
    if st.strip().casefold() == "ошибка":
        lines.append("У всех последняя попытка в периоде закончилась ошибкой.")
    if fixed:
        lines.append(f"Ещё {fixed} об. ошибались, но последняя попытка прошла (исправлено).")
    if res.get("objects_with_missing_fields"):
        lines.append(f"С незаполненными полями: {res['objects_with_missing_fields']} об.")
    warn = _period_warning(f)
    if warn:
        lines.insert(1, warn)
    if res.get("top_missing_fields"):
        lines += ["", "Чаще всего не заполнено:"]
        lines += [f"  • {fld} — {c} об." for fld, c in res["top_missing_fields"][:5]]
    by_day = res.get("objects_by_last_day") or {}
    if len(by_day) > 1:
        lines += ["", "По дню последней попытки:"]
        lines += [f"  • {_dt(d)} — {c} об." for d, c in sorted(by_day.items())]
    if res.get("sample_guids"):
        lines += ["", "Фигуранты, свежие первыми (пришлите guid — подниму дело):"]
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
        lines.append(f"⚠ Без признака заявки: {others} об. (только ошибки без исхода).")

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
    blocked = res.get("blocked_breakdown") or []
    if res.get("objects_blocked") and blocked:
        lines += ["", f"Заключение: заявка не создана по {res['objects_blocked']} об., "
                      f"основная причина — «{blocked[0]['category']}»."]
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
        f"EVENT_ROWS: {res.get('db_rows', 0)}",
        f"PATH_EVENTS: {res.get('total_events', 0)}",
        f"ERROR_EVENTS: {res.get('total_errors', 0)}",
    ]
    if res.get("first_event"):
        lines.append(f"EVENT_TIME_RANGE: {res['first_event']} .. {res.get('last_event')}")
    else:
        lines.append("EVENT_TIME_RANGE: unavailable (path events contain no timestamps)")
    if res.get("requested_guid"):
        lines.append(f"MATCHED_BY: {res['requested_guid']} (запрошенный/новый guid)")
    ingest = res.get("ingest_range") or []
    if ingest:
        lines.append(f"INGEST_DATES: {ingest[0]} .. {ingest[-1]}")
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
            if ev.get("_ingest_date"):
                details.append(f"src={ev['_ingest_date']}#{ev.get('_src_row') or '?'}")
            lines.append(f"  {timestamp} | " + " | ".join(details))
    return "\n".join(lines)


def _error_detail(ev):
    """«поле ИНН: Контрольное число для ИНН» — суть нарушения на шаге."""
    parts = []
    if ev.get("field"):
        parts.append(f"поле {ev['field']}")
    detail = ev.get("message") or ev.get("place")
    if detail:
        parts.append(normalize_error_message(detail))
    return ": ".join(parts)


MAX_TIMELINE_GROUPS = 8      # строк хронологии: первые 2 группы и последние 6


def _times(n):
    return f"{n} {_plural(n, 'раз', 'раза', 'раз')}"


def _short(text, n=140):
    text = normalize_error_message(text or "")
    return text if len(text) <= n else text[: n - 1] + "…"


def _attempt_sig(att):
    """Подпись попытки: одинаковые подряд попытки сворачиваются в одну строку."""
    steps = att.get("steps") or []
    return tuple((_event_label(ev), _event_severity(ev) == "error",
                  _error_detail(ev) if _event_severity(ev) == "error" else "") for ev in steps)


def _group_attempts(attempts):
    groups = []
    for no, att in enumerate(attempts, 1):
        sig = _attempt_sig(att)
        if groups and groups[-1]["sig"] == sig:
            g = groups[-1]
            g["last_no"], g["t_last"] = no, att.get("timestamp") or g["t_last"]
        else:
            groups.append({"sig": sig, "first_no": no, "last_no": no,
                           "t_first": att.get("timestamp"), "t_last": att.get("timestamp")})
    return groups


def _attempt_ok(att):
    steps = att.get("steps") or []
    return bool(steps) and _event_severity(steps[-1]) != "error"


def _retrospective(attempts):
    """Ретроспектива одной-двумя строками: сколько попыток, чем кончались, когда ломалось."""
    n = len(attempts)
    bad = [a for a in attempts if not _attempt_ok(a)]
    if not bad:
        return [f"Ретроспектива: {n} {_plural(n, 'попытка', 'попытки', 'попыток')}, все прошли ✅."]
    first_bad = _dt(bad[0].get("timestamp"))
    last_bad = _dt(bad[-1].get("timestamp"))
    when = f" (с {first_bad} по {last_bad})" if first_bad and last_bad and first_bad != last_bad else \
        (f" ({first_bad})" if first_bad else "")
    # самая частая причина срыва
    reasons = Counter(next((_error_detail(ev) or _event_label(ev)
                            for ev in reversed(a.get("steps") or []) if _event_severity(ev) == "error"), "?")
                      for a in bad)
    reason, cnt = reasons.most_common(1)[0]
    line = (f"Ретроспектива: {n} {_plural(n, 'попытка', 'попытки', 'попыток')} — "
            f"✅ {n - len(bad)}, ❌ {len(bad)}{when}.")
    out = [line, f"Чаще всего срывалось на: {_short(reason)} — {_times(cnt)}" +
           (f" (видов причин: {len(reasons)})." if len(reasons) > 1 else ".")]
    return out


def _group_line(g):
    no = f"Попытка {g['first_no']}" if g["first_no"] == g["last_no"] else \
        f"Попытки {g['first_no']}–{g['last_no']}"
    t1, t2 = _dt(g["t_first"]), _dt(g["t_last"])
    when = f" ({t1})" if t1 and (t1 == t2 or g["first_no"] == g["last_no"]) else \
        (f" ({t1} — {t2})" if t1 and t2 else "")
    count = g["last_no"] - g["first_no"] + 1
    chain = " → ".join(("❌ " if err else "") + label for label, err, _ in g["sig"])
    ok = bool(g["sig"]) and not g["sig"][-1][1]
    out = [f"  {no}{when}: {chain}" + (" ✅" if ok else "") + (f"  ×{count}" if count > 1 else "")]
    out += [f"      ↳ {_short(detail)}" for _, err, detail in g["sig"] if err and detail]
    return out


def _timeline(attempts):
    groups = _group_attempts(attempts)
    title = "Хронология"
    if len(groups) < len(attempts):
        title += f" (одинаковые попытки подряд свёрнуты: {len(attempts)} → {len(groups)} строк)"
    lines = [title + ":"]
    if len(groups) <= MAX_TIMELINE_GROUPS:
        shown = [(g, None) for g in groups]
    else:
        head, tail = groups[:2], groups[-(MAX_TIMELINE_GROUPS - 2):]
        hidden = groups[2:len(groups) - len(tail)]
        n_hidden = sum(g["last_no"] - g["first_no"] + 1 for g in hidden)
        shown = [(g, None) for g in head] + [(None, f"  … пропущено {n_hidden} попыток "
                                                    f"(№{hidden[0]['first_no']}–{hidden[-1]['last_no']}) …")] + \
                [(g, None) for g in tail]
    for g, gap in shown:
        lines += [gap] if gap else _group_line(g)
    return lines


def render_object_details(res, mode="normal"):
    """Дело объекта: что установлено, хронология попыток, заключение."""
    if mode == "diagnostic":
        return render_object_diagnostic(res)
    if "error" in res:
        return "Докладываю: " + res["error"] + ". В деле не значится."

    events = res.get("events_timeline") or []
    attempts = build_processing_pipeline(events)
    n_err = res.get("total_errors", 0) or 0
    last_steps = attempts[-1].get("steps") if attempts else None
    last = last_steps[-1] if last_steps else None
    failed = last is not None and _event_severity(last) == "error"

    lines = [f"Докладываю по делу: {_single_noun(res.get('object_type'))} {res.get('guid')}."]
    if res.get("requested_guid"):
        lines.append(f"Найден по запрошенному guid {res['requested_guid']}.")
    if res.get("other_matches"):
        lines.append(f"⚠️ На этот guid ссылаются ещё {res['other_matches']} объект(а) — показан первый.")
    lines.append("")
    if last is None:
        lines.append("Установлено: событий обработки в логе не найдено.")
        if res.get("status"):
            lines.append(f"Статус в базе: «{res['status']}».")
    else:
        if failed:
            verdict = "обработку НЕ прошёл."
        elif n_err:
            verdict = "обработан, но по пути были нарушения."
        else:
            verdict = "обработан, нарушений не выявлено."
        lines.append("Установлено: объект " + verdict)
        when = _dt(last.get("t") or res.get("last_event"))
        lines.append(f"Последнее действие — «{_event_label(last)}»" + (f", {when}." if when else "."))
        n_ev = res.get("total_events", len(events)) or 0
        span = ""
        if res.get("first_event") and res.get("last_event"):
            span = f"С {_dt(res['first_event'])} по {_dt(res['last_event'])}: "
        lines.append(f"{span}{n_ev} {_plural(n_ev, 'событие', 'события', 'событий')}, "
                     f"нарушений: {n_err}.")

    if attempts:
        lines += [""] + _retrospective(attempts) + [""] + _timeline(attempts)

    if res.get("error_summary"):
        summary = res["error_summary"]
        lines += ["", "Нарушения:"]
        lines += [f"  • {_short(message)} — {_times(count)}" for message, count in summary[:5]]
        if len(summary) > 5:
            rest = sum(c for _, c in summary[5:])
            lines.append(f"  • … ещё {len(summary) - 5} вид(ов), {_times(rest)}")
    if res.get("affected_fields"):
        lines.append("Проблемные поля: " + ", ".join(res["affected_fields"]) + ".")

    if last is not None:
        if failed:
            concl = f"объект застрял на шаге «{_event_label(last)}»"
            if _error_detail(last):
                concl += f" ({_error_detail(last)})"
            concl += ". Исправить данные в источнике и отправить повторно."
        elif n_err:
            concl = "нарушения устранены, последняя попытка прошла. Дело можно закрывать."
        else:
            concl = "претензий к объекту нет. Дело закрыть."
        lines += ["", "Заключение: " + concl]
    return "\n".join(lines)


_SOURCE = {"rules": "правила", "label": "разметка", "cluster": "кластер", "model": "модель", "none": "—"}


def _descriptions(categories, limit=10):
    """[(категория, описание)] из кеша описаний (их пишет выбранная модель)."""
    try:
        from .errors.store import get_descriptions
        have = get_descriptions()
    except Exception:  # noqa: BLE001 — нет файла/папки: просто без описаний
        return []
    return [(c, have[c]["text"]) for c in categories[:limit] if c in have]


def _stats_block(b, scope):
    lines = [
        f"▌ {b['object_type']}: записей {b.get('records', b['total_messages'])} · "
        f"объектов {b['unique_objects']} · сообщений {b['total_messages']} "
        f"(разных {b.get('unique_messages', '—')}) · ошибок {b.get('errors', '—')} "
        f"(разных {b.get('unique_errors', '—')})",
    ]
    if b.get("msg_repeat_max"):
        rep = (f"  Повторяемость: одно сообщение — в среднем ×{b['msg_repeat_avg']}, "
               f"максимум ×{b['msg_repeat_max']}")
        if b.get("err_repeat_max"):
            rep += (f"; одна ошибка у одного объекта — в среднем ×{b['err_repeat_avg']}, "
                    f"максимум ×{b['err_repeat_max']}")
        lines.append(rep)
    lines.append(f"  {scope}: {b['error_messages']} сообщ. ({b['share_error_messages']}% всех) · "
                 f"{b['error_objects']} об. ({b['share_error_objects']}% уникальных)")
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
    lines.append("Доли: от всех сообщений типа и от уникальных объектов типа за период. "
                 "Одинаковыми считаются сообщения с одним шаблоном (guid, даты и числа не различаются).")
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
                     f" ({meta.get('samples', 0)} шаблонов, ручных меток: {clf.get('labels', 0)}, "
                     f"выработано паттернов: {meta.get('clusters', 0)}).")
    else:
        lines.append("Классификатор: только правила — модель ещё не обучена.")
    if unknown:
        lines.append(f"Нераспознанных шаблонов: {len(unknown)}+ — разметьте их на вкладке «Ошибки» "
                     "и переобучите модель.")
    lines.append("Одно сообщение может попасть в несколько категорий — доли в сумме бывают > 100%.")
    return "\n".join(lines)


def _dur(hours):
    """5.2 -> «5 ч», 0.3 -> «18 мин», 50 -> «2,1 сут»."""
    if hours is None:
        return "—"
    if hours < 1:
        return f"{max(round(hours * 60), 1)} мин"
    if hours < 48:
        return f"{hours:.0f} ч" if hours >= 10 else f"{hours:.1f} ч".replace(".", ",")
    return f"{hours / 24:.1f} сут".replace(".", ",")


def _flow_line(r, name_width=0):
    """Тип: объекты, исход, записи (уникальных) и метрики повторов/исправления — одной-двумя строками."""
    head = (f"{r['object_type']}: {r['objects']} об. — ✅ {r['ok']}"
            + (f" 🔧 {r['fixed']}" if r["fixed"] else "") + f" ❌ {r['failed']}"
            + (f" ({round(r['failed'] / r['objects'] * 100)}% в ошибке)" if r["objects"] and r["failed"] else ""))
    parts = [f"записей {r['events']} ({r['objects']})",
             f"ошибок {r['errors']} ({r['error_objects']})"]
    if r["requests"]:
        parts.append(f"заявок НСИ {r['request_events']} ({r['requests']})")
    out = [head, "    " + " · ".join(parts),
           f"    повторов макс ×{r['max_attempts']}, ср. ×{r['avg_attempts']} · с 1-й попытки {r['first_try_pct']}%"]
    if r.get("fix_avg_h") is not None:
        out.append(f"    исправление: ср. {_dur(r['fix_avg_h'])}, мед. {_dur(r['fix_median_h'])}, "
                   f"макс {_dur(r['fix_max_h'])} · срывов до успеха ср. {r['failed_before_fix']}")
    return out


def render_flow_stats(res):
    f = res.get("filters", {})
    lines = [f"Докладываю: поток в интеграцию {_period_str(f)}{_filters_str(f)}."]
    warn = _period_warning(f)
    if warn:
        lines.append(warn)
    types = res.get("by_type") or []
    if not types:
        lines.append("Объектов за период не поступало.")
        return "\n".join(lines)
    lines.append("✅ с первой попытки · 🔧 исправлено · ❌ в ошибке сейчас; в скобках — уникальных объектов.")
    width = max(len(r["object_type"]) for r in types + [res["total"]])
    blocks = ([res["total"]] if len(types) > 1 else []) + types
    for r in blocks:
        lines += [""] + ["  " + ln for ln in _flow_line(r, width)]

    days = res.get("days") or []
    if days:
        lines += ["", "По дням:" + (" (показаны последние)" if res.get("truncated_days") else "")]
        for d in days:
            tot = d["total"]
            per = "; ".join(f"{r['object_type']} {r['objects']}" + (f" (❌{r['failed']})" if r["failed"] else "")
                            for r in d["types"][:6])
            if len(d["types"]) > 6:
                per += f"; … ещё типов: {len(d['types']) - 6}"
            fix = f", исправление ср. {_dur(tot['fix_avg_h'])}" if tot.get("fix_avg_h") is not None else ""
            lines.append(f"  {_dt(d['day'])[:10]}: {tot['objects']} об., ❌ {tot['failed']}, "
                         f"повторов макс ×{tot['max_attempts']}{fix} — {per}")
    worst = max(types, key=lambda r: (r["failed"], r["objects"]))
    slow = max((r for r in types if r.get("fix_avg_h") is not None), key=lambda r: r["fix_avg_h"], default=None)
    concl = []
    if worst["failed"]:
        concl.append(f"больше всего застрявших — {worst['object_type']} ({worst['failed']} из {worst['objects']})")
    if slow is not None and len(types) > 1:
        concl.append(f"дольше всего чинят — {slow['object_type']} (в среднем {_dur(slow['fix_avg_h'])})")
    lines += ["", "Заключение: " + ("; ".join(concl) + ". Разбирать начинать с них." if concl
                                    else "всё, что пришло, обработано. Претензий нет.")]
    return "\n".join(lines)


RENDERERS = {
    "get_flow_stats": render_flow_stats,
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
    return "\n\n".join(parts)


def wrap_for_terminal(text, width=WRAP_WIDTH):
    """Перенос длинных строк для консоли; в веб-интерфейсе строки переносит браузер."""
    return "\n".join(_wrap_lines(text.split("\n"), width))
