"""Догрузка без шары и DWH: шаги ETL подменены заглушкой."""

import time
from datetime import date, timedelta

import pytest

from log_check_agent.etl.catchup import AlreadyRunning, CatchupRunner
from log_check_agent.etl.freshness import stale_for

TODAY = date.today()


def iso(days_ago):
    return (TODAY - timedelta(days=days_ago)).isoformat()


class FakeOps:
    def __init__(self, raw_max, stg_max, no_files=(), fail_on=None, raw_min=None):
        self.fr = {"raw": {"max_date": raw_max, "min_date": raw_min or raw_max},
                   "stg": {"max_date": stg_max}}
        self.no_files, self.fail_on = set(no_files), fail_on
        self.loaded, self.rebuilt, self.ensured = [], [], 0

    def freshness(self):
        return self.fr

    def discover(self, day):
        return [] if day.isoformat() in self.no_files else [f"{day}.csv"]

    def read(self, files):
        return files

    def load_raw(self, df, day):
        if day.isoformat() == self.fail_on:
            raise RuntimeError('connection to server at "dwh.local" (10.1.2.3) failed')
        self.loaded.append(day.isoformat())
        return 10

    def ensure_stg(self):
        self.ensured += 1

    def rebuild_stg_day(self, day):
        self.rebuilt.append(day.isoformat())
        return 5


def wait(runner, timeout=5):
    end = time.monotonic() + timeout
    while runner.running() and time.monotonic() < end:
        time.sleep(0.01)
    return runner.status()


def test_raw_from_last_date_inclusive_stg_from_min():
    ops = FakeOps(raw_max=iso(3), stg_max=iso(5), no_files={iso(0)})
    runner = CatchupRunner(ops)
    runner.start()
    job = wait(runner)
    assert job["status"] == "done"
    # последний загруженный день грузится заново; сегодня без файлов — пропуск
    assert ops.loaded == [iso(3), iso(2), iso(1)]
    # stg догоняет и своё отставание (с 5 дней назад), DDL — один раз
    assert ops.rebuilt == [iso(d) for d in range(5, -1, -1)]
    assert ops.ensured == 1
    stages = {s["key"]: (s["done"], s["total"], s["status"]) for s in job["stages"]}
    assert stages == {"discover": (4, 4, "done"), "read": (3, 3, "done"),
                      "raw": (3, 3, "done"), "stg": (6, 6, "done")}
    assert [d["status"] for d in job["days"]][-1] == "no_files"


def test_error_stops_and_hides_connection_details():
    ops = FakeOps(raw_max=iso(2), stg_max=iso(2), fail_on=iso(1))
    runner = CatchupRunner(ops)
    runner.start()
    job = wait(runner)
    assert job["status"] == "error"
    assert ops.loaded == [iso(2)] and ops.rebuilt == []      # дальше не пошли
    assert "dwh.local" not in job["error"] and "10.1.2.3" not in job["error"]
    assert next(s for s in job["stages"] if s["key"] == "raw")["status"] == "error"


def test_second_start_is_rejected_while_running():
    ops = FakeOps(raw_max=iso(1), stg_max=iso(1))
    ops.read = lambda files: time.sleep(0.2) or files
    runner = CatchupRunner(ops)
    runner.start()
    with pytest.raises(AlreadyRunning):
        runner.start()
    wait(runner)


def test_empty_raw_needs_start_date():
    runner = CatchupRunner(FakeOps(raw_max=None, stg_max=None))
    with pytest.raises(RuntimeError):
        runner.start()
    assert runner.status()["status"] == "error"


def test_stale_for():
    fr = {"stg": {"max_date": "2026-09-30"}}
    assert stale_for(fr, "2026-10-01")
    assert not stale_for(fr, "2026-09-30")
    assert not stale_for(fr, None)
    assert stale_for({"stg": {"max_date": None}}, "2026-01-01")


def test_dwh_engine_uses_psycopg2():
    """SQLAlchemy 2.1 для «postgresql://» по умолчанию берёт psycopg 3, которого нет в зависимостях."""
    from log_check_agent.etl.dwh_utils import connect_to_dwh
    engine = connect_to_dwh(user="u", password="p@ss", host="h", port="5432", database="d")
    assert engine.dialect.driver == "psycopg2"
