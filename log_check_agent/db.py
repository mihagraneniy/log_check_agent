"""Подключение к DWH (Postgres). Параметры только из окружения (.env)."""

import os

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


def run(sql, params=None):
    conn = get_conn()
    try:
        with conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params or {})
            return cur.fetchall()
    finally:
        conn.close()   # «with conn» в psycopg2 только завершает транзакцию, но не закрывает
