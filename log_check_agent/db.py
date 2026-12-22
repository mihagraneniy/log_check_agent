"""Подключение к DWH (Postgres). Параметры только из окружения (.env)."""

import logging
import os
import threading

import psycopg2
import psycopg2.extras

from . import config  # noqa: F401  — загружает .env до чтения DWH_*


# Предохранитель: отчёт не должен висеть бесконечно (мс, 0 — без ограничения)
STATEMENT_TIMEOUT_MS = int(os.getenv("DWH_STATEMENT_TIMEOUT_MS", "120000") or 0)


def get_conn():
    return psycopg2.connect(
        options=f"-c statement_timeout={STATEMENT_TIMEOUT_MS}",
        user=os.getenv("DWH_USER"),
        password=os.getenv("DWH_PASSWORD"),
        host=os.getenv("DWH_HOST"),
        port=os.getenv("DWH_PORT"),
        dbname=os.getenv("DWH_DB"),
    )


# Колонки, которые появились в новых версиях. Догрузка добавляет их сама (stg_crm.STG_DDL),
# но отчёты могут спросить базу раньше первой догрузки — поэтому добавляем при первом запросе.
# ADD COLUMN без DEFAULT меняет только метаданные и проходит мгновенно на любом объёме.
MIGRATE_SQL = """
do $m$ begin
    if to_regclass('raw.crm_logs_raw') is not null then
        alter table raw.crm_logs_raw add column if not exists "src_row" bigint;
    end if;
    if to_regclass('stg.crm_log_events') is not null then
        alter table stg.crm_log_events add column if not exists src_row bigint;
    end if;
end $m$;
"""

_migrated = False
_migrate_lock = threading.Lock()
log = logging.getLogger(__name__)


def migrate():
    """Один раз за процесс досоздаёт новые колонки. Ошибку (например, нет прав на ALTER)
    не прячем — пишем в лог, отчёт тогда упадёт с понятной причиной."""
    global _migrated
    if _migrated:
        return
    with _migrate_lock:
        if _migrated:
            return
        conn = get_conn()
        try:
            with conn, conn.cursor() as cur:
                cur.execute(MIGRATE_SQL)
            _migrated = True
        except psycopg2.Error as e:
            log.warning("Не удалось досоздать колонку src_row: %s", e)
            _migrated = True   # не повторять на каждом запросе
        finally:
            conn.close()


def run(sql, params=None):
    migrate()
    conn = get_conn()
    try:
        with conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params or {})
            return cur.fetchall()
    finally:
        conn.close()   # «with conn» в psycopg2 только завершает транзакцию, но не закрывает
