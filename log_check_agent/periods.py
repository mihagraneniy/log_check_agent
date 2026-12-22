"""Извлечение дат, периодов и типа объекта из текста пользователя."""

import re
from datetime import date, datetime, timedelta

from .common import (
    MONTH_NAMES,
    OBJECT_TYPE_HINTS,
    _ALL_TIME_RE,
    _ALL_TYPES_RE,
)

# ---------------- Извлечение дат из текста ----------------
def _valid_ymd(y, m, d):
    try:
        datetime(y, m, d)
        return True
    except ValueError:
        return False


def _month_from_word(word):
    """'сентября' -> 9. Отсекаем случайные слова вроде 'мастера'/'мачты'."""
    for stem, num in MONTH_NAMES.items():
        if word.startswith(stem) and len(word) <= len(stem) + 3:
            if stem == "ма" and word[-1] not in "яйе":
                continue
            return num
    return None


def parse_dates(text):
    """Извлекает даты -> [(iso, pos)] в порядке появления в тексте.
    Понимает: 2026-09-15 | 15-09-2026 | 15.09.2026 | 15/09/2026 |
              'за 15.09' | '15 сентября 2026' | сегодня | вчера | позавчера
    """
    text = text or ""
    today = date.today()
    found = []

    def add(y, m_, d_, pos):
        if m_ > 12 and d_ <= 12:
            m_, d_ = d_, m_
        if _valid_ymd(y, m_, d_):
            found.append((date(y, m_, d_).isoformat(), pos))

    # 1) ISO: 2026-09-15
    for m in re.finditer(r"\b(\d{4})-(\d{2})-(\d{2})\b", text):
        add(int(m.group(1)), int(m.group(2)), int(m.group(3)), m.start())

    # 2) ДД-ММ-ГГГГ / ДД.ММ.ГГГГ / ДД/ММ/ГГГГ (русская локаль — день первым)
    for m in re.finditer(r"\b(\d{1,2})[-./](\d{1,2})[-./](\d{4})\b", text):
        add(int(m.group(3)), int(m.group(2)), int(m.group(1)), m.start())

    # 3) ДД.ММ без года — только после предлога «за/с/по/на/до»
    low = text.lower()
    for m in re.finditer(r"(?:за|с|со|по|на|до)\s+(\d{1,2})[./](\d{1,2})(?![\d./])", low):
        add(today.year, int(m.group(2)), int(m.group(1)), m.start(1))

    # 4) «15 сентября 2026» / «15 сентября»
    for m in re.finditer(r"\b(\d{1,2})\s+([а-яё]+)(?:\s+(\d{4}))?\b", low):
        mon = _month_from_word(m.group(2))
        if mon:
            y = int(m.group(3)) if m.group(3) else today.year
            add(y, mon, int(m.group(1)), m.start())

    # 5) сегодня / вчера / позавчера
    for m in re.finditer(r"\b(позавчера|вчера|сегодня)\b", low):
        d = {"сегодня": today, "вчера": today - timedelta(days=1),
             "позавчера": today - timedelta(days=2)}[m.group(1)]
        found.append((d.isoformat(), m.start()))

    found.sort(key=lambda x: x[1])
    out, seen = [], set()
    for iso, pos in found:
        if pos in seen:
            continue
        seen.add(pos)
        out.append((iso, pos))
    return out


def _single_day(low, pos):
    """True, если перед датой стоит «за»/«на» — значит это один день."""
    return bool(re.search(r"(за|на)\s*$", low[max(0, pos - 4):pos]))


def _open_period(low, pos):
    """True, если перед датой стоит «с/со» — открытый период (только date_from)."""
    return bool(re.search(r"(?:^|\s)(?:с|со)\s*$", low[max(0, pos - 5):pos]))


# ---------------- Гибкие периоды (месяц/неделя/год без конкретного дня) ----------------
def _month_last_day(year, month):
    if month == 12:
        return date(year, 12, 31)
    return date(year, month + 1, 1) - timedelta(days=1)


def parse_period(text):
    """Период без конкретного дня -> (date_from_iso, date_to_iso) или None.
    Понимает: «за сентябрь», «в сентябре 2026», «за прошлый/текущий месяц»,
    «за прошлую/эту неделю», «за последние N дней», «за неделю/месяц»,
    «с начала месяца/года», «за 2026 год», «в 2026 году», «с сентября»."""
    low = (text or "").lower()
    today = date.today()

    # 1) относительные: последние N дней, неделя, месяц
    m = re.search(r"последн\w*\s+(\d{1,3})\s*(?:дн|сут)", low)
    if m:
        n = min(3650, max(1, int(m.group(1))))
        return (today - timedelta(days=n)).isoformat(), today.isoformat()
    if re.search(r"последн\w*\s+недел", low):
        return (today - timedelta(days=7)).isoformat(), today.isoformat()
    if re.search(r"последн\w*\s+месяц|за\s+месяц", low):
        return (today - timedelta(days=30)).isoformat(), today.isoformat()

    # 2) прошлые/текущие неделя, месяц, год; «с начала …»
    if re.search(r"прошл\w*\s+недел", low):
        monday = today - timedelta(days=today.weekday() + 7)
        return monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    if re.search(r"(?:эт|текущ)\w*\s+недел", low):
        monday = today - timedelta(days=today.weekday())
        return monday.isoformat(), today.isoformat()
    if re.search(r"прошл\w*\s+месяц", low):
        last_prev = today.replace(day=1) - timedelta(days=1)
        return last_prev.replace(day=1).isoformat(), last_prev.isoformat()
    if re.search(r"(?:эт|текущ)\w*\s+месяц|начал\w*\s+месяца", low):
        return today.replace(day=1).isoformat(), today.isoformat()
    if re.search(r"прошл\w*\s+год", low):
        y = today.year - 1
        return date(y, 1, 1).isoformat(), date(y, 12, 31).isoformat()
    if re.search(r"начал\w*\s+года", low):
        return date(today.year, 1, 1).isoformat(), today.isoformat()

    # 3) месяц (с годом или без): «за сентябрь», «в сентябре 2026»
    for stem, num in MONTH_NAMES.items():
        for m in re.finditer(rf"\b({stem}[а-яё]*)\b", low):
            word = m.group(1)
            if len(word) > len(stem) + 3:            # «мастер» — не май
                continue
            if stem == "ма" and word[-1] not in "яйе":
                continue
            before = low[max(0, m.start() - 4):m.start()]
            if re.search(r"\d\s*$", before):         # «15 сентября» — это день
                continue
            ym = re.match(rf"{stem}[а-яё]*(?:\s+года?)?\s+(\d{{4}})\b", low[m.start():])
            year = int(ym.group(1)) if ym else today.year
            first = date(year, num, 1)
            if not ym and first > today:             # «за сентябрь» в феврале → прошлый год
                year -= 1
                first = date(year, num, 1)
            if not (1990 <= year <= 2100) or not _valid_ymd(year, num, 1):
                continue
            # «с сентября» — открытый период: с 1 числа по сегодня
            if re.search(r"(?:^|\s)с(?:о)?\s*$", low[max(0, m.start() - 3):m.start()]):
                return first.isoformat(), max(today, first).isoformat()
            return first.isoformat(), _month_last_day(year, num).isoformat()

    # 4) год: «за 2026», «в 2026 году», «2026 год»
    for m in re.finditer(r"\b(\d{4})\b", low):
        s, e = m.start(), m.end()
        if s > 0 and low[s - 1] in "./-":            # часть полной даты: 15.09.2026
            continue
        if re.match(r"-\d", low[e:e + 2]):           # начало ISO-даты: 2026-09-15
            continue
        y = int(m.group(1))
        if not (1990 <= y <= 2100):
            continue
        after, before = low[e:e + 7], low[max(0, s - 8):s]
        if re.match(r"\s*г\b|\s*год\w*\b|\s*года?\b", after) or \
           re.search(r"(?:^|\s)(?:за|в|с)\s+$", before):
            return date(y, 1, 1).isoformat(), date(y, 12, 31).isoformat()
    return None


def enrich_args(args, text):
    """Дополняет аргументы модели датами/периодами/типом объекта из текста.
    Даты и тип из текста пользователя приоритетнее догадок модели."""
    args = dict(args or {})
    low = (text or "").lower()

    if not _ALL_TYPES_RE.search(low):
        hint_ot = next((ot for pat, ot in OBJECT_TYPE_HINTS if re.search(pat, low)), None)
        # модель часто по привычке ставит «Сделк» — перебиваем словом пользователя.
        # (в crm_cli перебивалось только нераспознанное значение, и «Сделк» оставалась)
        if hint_ot:
            args["object_type"] = hint_ot

    if _ALL_TIME_RE.search(low):                 # «за всё время» — даты убираем
        args.pop("date_from", None)
        args.pop("date_to", None)
        return args

    parsed = parse_dates(text)
    if parsed:
        args["date_from"] = parsed[0][0]
        if len(parsed) > 1:
            args["date_to"] = parsed[1][0]
        elif _single_day(low, parsed[0][1]):
            args["date_to"] = parsed[0][0]
        elif _open_period(low, parsed[0][1]):
            args.pop("date_to", None)
        return args

    period = parse_period(text)
    if period:
        args["date_from"], args["date_to"] = period
    return args
