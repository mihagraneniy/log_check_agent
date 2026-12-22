"""Догрузка логов в локальный DWH фоновой задачей с прогрессом по этапам.

План:
  • raw догружается с крайней ingest_date ВКЛЮЧИТЕЛЬНО по сегодня: последний день
    мог лечь не целиком, а load_day идемпотентна (delete дня + insert);
  • stg пересобирается с min(крайняя дата stg, начало догрузки raw) по сегодня —
    так закрывается и отставание stg от raw (дневной флоу stg не трогает);
  • view stg.v_crm_object_status пересобирать не нужно — он считается при чтении.
Дни без файлов пропускаются, существующие данные за них не удаляются.
На первой ошибке задача останавливается: следующий запуск начнёт с новой крайней даты.
"""

import logging
import re
import os
import threading
import time
from datetime import date, datetime, timedelta

log = logging.getLogger(__name__)

STAGES = (
    ("discover", "Поиск файлов на шаре"),
    ("read", "Чтение CSV"),
    ("raw", "Загрузка в raw"),
    ("stg", "Пересборка stg"),
)

# Автозапуск из вопросов не чаще, чем раз в N минут (если за сегодня файлов ещё нет)
COOLDOWN_SECONDS = int(os.getenv("CATCHUP_COOLDOWN_MIN", "15")) * 60
# С какой даты грузить, если raw пустой (иначе — ошибка: не грузим «всю шару» молча)
DEFAULT_START = os.getenv("CATCHUP_DEFAULT_START", "").strip()


class AlreadyRunning(RuntimeError):
    pass


def _days(d1: date, d2: date):
    d = d1
    while d <= d2:
        yield d
        d += timedelta(days=1)


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _safe(e):
    """Текст ошибки для фронта: без строк подключения, хостов и IP."""
    from ..guards import sanitize_output
    msg = sanitize_output(str(e))
    msg = re.sub(r'"[^"]*"', '"***"', msg)                        # psycopg2 кавычит хосты
    msg = re.sub(r"(?i)\b(host|hostaddr|server|сервер)\s*[=:]?\s*[\w.\-]+", r"\1 ***", msg)
    msg = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "***", msg)
    msg = re.sub(r"\\\\[^\\\s]+", r"\\\\***", msg)                # \\сервер\шара
    return msg[:300] or e.__class__.__name__


class EtlOps:
    """Реальные шаги ETL. В тестах подменяется заглушкой с тем же интерфейсом."""

    def __init__(self):
        self._engine = None

    @property
    def engine(self):
        if self._engine is None:
            from . import dwh_utils as dwu
            self._engine = dwu.connect_to_dwh()
        return self._engine

    def freshness(self):
        from .freshness import get_freshness
        return get_freshness()

    def discover(self, day):
        from .load_crm_logs import discover_day_files
        return discover_day_files(day)

    def read(self, files):
        from . import load_crm_logs as lcl
        raw = lcl.extract(files)
        lost = raw.attrs.get("lost_rows")
        df = lcl.transform(raw)
        lcl.check_no_null_dates(df)
        df.attrs["lost_rows"] = lost
        return df

    def load_raw(self, df, day):
        from . import load_crm_logs as lcl
        loaded = lcl.load_day(df, day, engine=self.engine)["loaded"]
        lcl.verify_day(day, loaded, engine=self.engine)
        return loaded

    def ensure_stg(self):
        from .stg_crm import ensure_stg
        ensure_stg(self.engine)

    def rebuild_stg_day(self, day):
        from .stg_crm import rebuild_period
        return rebuild_period(self.engine, day, day + timedelta(days=1), ensure=False)["inserted"]


class CatchupRunner:
    """Одна догрузка за раз на процесс. Состояние отдаётся фронту через status()."""

    def __init__(self, ops=None):
        self.ops = ops or EtlOps()
        self._lock = threading.Lock()
        self._job = None
        self._finished_at = 0.0

    # ---------------- Состояние ----------------
    def status(self):
        with self._lock:
            if self._job is None:
                return None
            job = dict(self._job)
            job["stages"] = [dict(s) for s in self._job["stages"]]
            job["days"] = [dict(d) for d in self._job["days"]]
            return job

    def running(self):
        with self._lock:
            return bool(self._job and self._job["status"] == "running")

    def in_cooldown(self):
        return time.monotonic() - self._finished_at < COOLDOWN_SECONDS

    def _update(self, **kw):
        with self._lock:
            self._job.update(kw)

    def _stage(self, key, **kw):
        with self._lock:
            for s in self._job["stages"]:
                if s["key"] == key:
                    s.update(kw)

    def _day(self, day, **kw):
        with self._lock:
            for d in self._job["days"]:
                if d["day"] == day.isoformat():
                    d.update(kw)

    # ---------------- План и запуск ----------------
    def plan(self, freshness, date_to=None):
        raw_max = (freshness.get("raw") or {}).get("max_date")
        stg_max = (freshness.get("stg") or {}).get("max_date")
        raw_min = (freshness.get("raw") or {}).get("min_date")
        if raw_max:
            d_from = date.fromisoformat(raw_max)
        elif DEFAULT_START:
            d_from = date.fromisoformat(DEFAULT_START)
        else:
            raise RuntimeError("raw.crm_logs_raw пустой: задайте CATCHUP_DEFAULT_START "
                               "или загрузите первый месяц через load_crm_logs_cli")
        d_to = min(date.fromisoformat(date_to) if date_to else date.today(), date.today())
        if stg_max:
            stg_from = min(date.fromisoformat(stg_max), d_from)
        else:                                   # stg пустой — собрать из всего raw
            stg_from = min(date.fromisoformat(raw_min), d_from) if raw_min else d_from
        return d_from, max(d_to, d_from), stg_from

    def start(self, date_to=None, reason="manual"):
        with self._lock:
            if self._job and self._job["status"] == "running":
                raise AlreadyRunning("Догрузка уже идёт")
            # Сразу помечаем запуск, чтобы параллельный запрос не стартовал вторую
            self._job = {"status": "running", "stages": [], "days": [],
                         "started_at": _now(), "reason": reason}
        try:
            fr = self.ops.freshness()
            d_from, d_to, stg_from = self.plan(fr, date_to)
        except Exception as e:  # noqa: BLE001
            self._fail(f"Не удалось спланировать догрузку: {_safe(e)}")
            raise
        days = list(_days(d_from, d_to))
        stg_days = list(_days(stg_from, d_to))
        with self._lock:
            self._job.update({
                "date_from": d_from.isoformat(), "date_to": d_to.isoformat(),
                "stg_from": stg_from.isoformat(), "finished_at": None,
                "message": f"Догрузка raw с {d_from} по {d_to}, пересборка stg с {stg_from}",
                "error": None,
                "stages": [{"key": k, "title": t, "done": 0,
                            "total": len(stg_days) if k == "stg" else len(days),
                            "status": "pending"} for k, t in STAGES],
                "days": [{"day": d.isoformat(), "files": None, "rows": None, "status": "pending"}
                         for d in days],
            })
        threading.Thread(target=self._run, args=(days, stg_days), daemon=True,
                         name="crm-catchup").start()
        return self.status()

    def _fail(self, msg):
        log.warning(msg)
        with self._lock:
            self._job["status"] = "error"
            self._job["error"] = msg
            self._job["finished_at"] = _now()
            for s in self._job["stages"]:
                if s["status"] == "running":
                    s["status"] = "error"
        self._finished_at = time.monotonic()

    # ---------------- Выполнение ----------------
    def _run(self, days, stg_days):
        stage = "discover"
        try:
            self._stage("discover", status="running")
            files = {}
            for i, d in enumerate(days, 1):
                files[d] = self.ops.discover(d)
                self._day(d, files=len(files[d]),
                          status="queued" if files[d] else "no_files")
                self._stage("discover", done=i)
            self._stage("discover", status="done")

            with_files = [d for d in days if files[d]]
            lost_total, lost_days = 0, []
            self._stage("read", total=len(with_files), status="running")
            self._stage("raw", total=len(with_files), status="running")
            for i, d in enumerate(with_files, 1):
                stage = "read"
                self._day(d, status="reading")
                df = self.ops.read(files[d])
                # Строки, которые не разобрал CSV-ридер: считаем, чтобы потери были видны
                lost = (getattr(df, "attrs", None) or {}).get("lost_rows") or 0
                if lost:
                    lost_total += lost
                    lost_days.append(d.isoformat())
                    self._day(d, lost=lost)
                self._stage("read", done=i)
                stage = "raw"
                self._day(d, status="loading")
                rows = self.ops.load_raw(df, d)
                del df
                self._day(d, rows=rows, status="loaded")
                self._stage("raw", done=i)
            self._stage("read", status="done")
            self._stage("raw", status="done")

            stage = "stg"
            self._stage("stg", status="running")
            self.ops.ensure_stg()
            for i, d in enumerate(stg_days, 1):
                self.ops.rebuild_stg_day(d)
                self._stage("stg", done=i)
            self._stage("stg", status="done")

            loaded = sum(1 for d in with_files)
            message = (f"Готово: загружено дней — {loaded} из {len(days)}, "
                       f"stg пересобран с {stg_days[0]} по {stg_days[-1]}")
            if lost_total:
                message += (f". ⚠️ Не разобрано строк CSV: {lost_total} "
                            f"(дни: {', '.join(lost_days)}) — в отчёты они не попали")
            self._update(status="done", finished_at=_now(), lost_rows=lost_total, message=message)
            self._finished_at = time.monotonic()
        except Exception as e:  # noqa: BLE001
            log.exception("Догрузка упала на этапе %s", stage)
            self._stage(stage, status="error")
            self._fail(f"Ошибка на этапе «{dict(STAGES)[stage]}»: {_safe(e)}")


runner = CatchupRunner()
