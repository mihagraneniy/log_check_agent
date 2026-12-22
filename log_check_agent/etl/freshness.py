"""Актуальность локального DWH: до какой даты загружены raw и stg.

Смотрим по ingest_date (дата папки на шаре), а не по времени событий:
именно по ней работают загрузка и пересборка stg. raw и stg проверяем
отдельно — дневной Prefect-флоу пересобирает только raw, stg может отставать.
"""

from datetime import date

from ..db import run

TABLES = {"raw": "raw.crm_logs_raw", "stg": "stg.crm_log_events"}


def _iso(v):
    return v.isoformat() if isinstance(v, date) else (str(v) if v else None)


def get_freshness() -> dict:
    exists = run("SELECT to_regclass(%(r)s) IS NOT NULL AS raw, "
                 "to_regclass(%(s)s) IS NOT NULL AS stg",
                 {"r": TABLES["raw"], "s": TABLES["stg"]})[0]
    out = {"today": date.today().isoformat()}
    for key, table in TABLES.items():
        if not exists[key]:
            out[key] = {"exists": False, "min_date": None, "max_date": None, "rows_last_day": 0}
            continue
        # Имя таблицы — из константы выше, не из ввода пользователя
        row = run(f"SELECT min(ingest_date) AS mn, max(ingest_date) AS mx FROM {table}")[0]
        rows_last = 0
        if row["mx"] is not None:
            rows_last = run(f"SELECT count(*) AS n FROM {table} WHERE ingest_date = %(d)s",
                            {"d": row["mx"]})[0]["n"]
        out[key] = {"exists": True, "min_date": _iso(row["mn"]),
                    "max_date": _iso(row["mx"]), "rows_last_day": rows_last}
    return out


def stale_for(freshness: dict, until_iso: str | None) -> bool:
    """Нужна ли догрузка, чтобы ответить за период по until_iso включительно."""
    if not until_iso:
        return False
    stg_max = (freshness.get("stg") or {}).get("max_date")
    return stg_max is None or until_iso > stg_max
