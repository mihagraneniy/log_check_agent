"""Подключение к DWH (Postgres). Параметры только из окружения (.env)."""

import os

import psycopg2
import psycopg2.extras

from . import config  # noqa: F401  — загружает .env до чтения DWH_*


def get_conn():
    return psycopg2.connect(
        user=os.getenv("DWH_USER"),
        password=os.getenv("DWH_PASSWORD"),
        host=os.getenv("DWH_HOST"),
        port=os.getenv("DWH_PORT"),
        dbname=os.getenv("DWH_DB"),
    )


def run(sql, params=None):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params or {})
            return cur.fetchall()
