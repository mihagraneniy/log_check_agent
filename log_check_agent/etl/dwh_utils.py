"""
Утилиты для работы с DWH: подключение, чтение CSV через DuckDB,
чистка, DDL, заливка, удаления, проверки.
"""

import os
import re
from datetime import date
from urllib.parse import quote_plus

import duckdb
import pandas as pd
from sqlalchemy import create_engine, text

from dotenv import load_dotenv

load_dotenv()  # подхватывает .env из текущей папки, если он есть


# ============================================================
# Подключение к DWH
# ============================================================
def connect_to_dwh(
    user: str | None = None,
    password: str | None = None,
    host: str | None = None,
    port: str | None = None,
    database: str | None = None,
):
    """SQLAlchemy engine для PostgreSQL. Приоритет: аргументы >
    переменные окружения (DWH_USER, DWH_PASSWORD, DWH_HOST, DWH_PORT, DWH_DB) > ничего."""
    required = {
        "user":     (user,     "DWH_USER"),
        "password": (password, "DWH_PASSWORD"),
        "host":     (host,     "DWH_HOST"),
        "port":     (port,     "DWH_PORT"),
        "database": (database, "DWH_DB"),
    }
    resolved = {}
    for key, (arg, env_name) in required.items():
        value = arg or os.getenv(env_name)
        if value is None:
            raise ValueError(
                f"Не задан параметр подключения к DWH: передайте аргумент "
                f"'{key}' или определите переменную {env_name} (.env / окружение)"
            )
        resolved[key] = value

    url = (
        # Драйвер явно: SQLAlchemy 2.1 для «postgresql://» по умолчанию берёт psycopg 3, а у нас psycopg2
        f"postgresql+psycopg2://{quote_plus(resolved['user'])}:{quote_plus(resolved['password'])}"
        f"@{resolved['host']}:{resolved['port']}/{resolved['database']}"
    )
    return create_engine(url)


def test_connect(engine) -> str:
    with engine.connect() as conn:
        version = conn.execute(text("SELECT version()")).fetchone()[0]
    print("✅ Успех!", version[:50])
    return version


# ============================================================
# Чтение CSV через DuckDB
# ============================================================
CSV_DEFAULTS = dict(
    delim=";",
    header=True,
    quote='"',
    escape='"',
    encoding="utf-8",
    all_varchar=True,
    ignore_errors=True,
    null_padding=True,
    union_by_name=True,
    strict_mode=False,
)


def read_csv_duckdb(files: list[str], add_filename: bool = False, **overrides) -> pd.DataFrame:
    """Читает набор CSV в pandas одним запросом DuckDB.
    add_filename=True добавляет колонку filename с исходным путём файла."""
    if not files:
        raise FileNotFoundError("Список файлов пуст")

    params = {**CSV_DEFAULTS, **overrides, "filename": add_filename}
    options = ", ".join(f"{k} = ${k}" for k in params)
    query = f"SELECT * FROM read_csv($files, {options})"

    con = duckdb.connect()
    try:
        df = con.execute(query, {"files": files, **params}).df()
    finally:
        con.close()

    print(f"Прочитано строк: {len(df)}, колонок: {len(df.columns)}")
    return df


# ============================================================
# Чистка df
# ============================================================
def drop_auto_columns(df: pd.DataFrame, prefix: str = "column") -> pd.DataFrame:
    """Удаляет служебные колонки от лишних разделителей (column0, column1, ...)."""
    junk = [c for c in df.columns if str(c).startswith(prefix)]
    if junk:
        print(f"Удаляем служебные колонки: {junk}")
        df = df.drop(columns=junk)
    return df


# ============================================================
# ingest_date из пути к файлу
# ============================================================
_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")


def extract_date_from_path(path: str) -> date:
    """Достаёт дату YYYY-MM-DD из имени папки с файлом
    (...\\2026-09\\2026-09-01\\file.csv -> 2026-09-01)."""
    parent = os.path.basename(os.path.dirname(path))
    m = _DATE_RE.search(parent)
    if not m:
        raise ValueError(f"Не удалось извлечь дату из пути: {path}")
    return date.fromisoformat(m.group(0))


def add_ingest_date(
    df: pd.DataFrame,
    source_col: str = "filename",
    col_name: str = "ingest_date",
    drop_source: bool = True,
) -> pd.DataFrame:
    """Добавляет колонку с датой из пути каждого файла.
    Падает с примерами, если дату извлечь не удалось."""
    if source_col not in df.columns:
        raise ValueError(f"Нет колонки '{source_col}' — читайте CSV с add_filename=True")
    df = df.copy()
    dates = df[source_col].map(extract_date_from_path)

    n_bad = int(dates.isna().sum())
    if n_bad:
        examples = df.loc[dates.isna(), source_col].head(3).tolist()
        raise ValueError(f"Не удалось извлечь дату из {n_bad} путей, примеры: {examples}")

    df[col_name] = dates
    if drop_source:
        df = df.drop(columns=[source_col])
    return df


# ============================================================
# DDL и заливка
# ============================================================
def ensure_table(
    engine,
    schema: str,
    table: str,
    df: pd.DataFrame,
    col_types: dict[str, str] | None = None,
    replace: bool = True,
) -> None:
    """replace=True  — дропнуть и создать заново (ВСЕ данные таблицы теряются).
    replace=False — создать, если нет; недостающие колонки добавить через ALTER."""
    col_types = col_types or {}
    cols_ddl = ",\n    ".join(f'"{c}" {col_types.get(c, "TEXT")}' for c in df.columns)

    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}";'))

        if replace:
            conn.execute(text(f'DROP TABLE IF EXISTS "{schema}"."{table}";'))
            conn.execute(text(f'CREATE TABLE "{schema}"."{table}" (\n    {cols_ddl}\n);'))
            action = "пересоздана"
        else:
            conn.execute(text(
                f'CREATE TABLE IF NOT EXISTS "{schema}"."{table}" (\n    {cols_ddl}\n);'
            ))
            existing = {
                r[0] for r in conn.execute(
                    text("""SELECT column_name FROM information_schema.columns
                            WHERE table_schema = :s AND table_name = :t"""),
                    {"s": schema, "t": table},
                )
            }
            missing = [c for c in df.columns if c not in existing]
            for c in missing:
                conn.execute(text(
                    f'ALTER TABLE "{schema}"."{table}" '
                    f'ADD COLUMN "{c}" {col_types.get(c, "TEXT")};'
                ))
            if missing:
                print(f"  добавлены недостающие колонки: {missing}")
            action = "готова"

    print(f"Таблица {schema}.{table} {action}")


def load_df(engine, df: pd.DataFrame, schema: str, table: str, chunksize: int = 5000) -> int:
    df.to_sql(
        name=table,
        con=engine,
        schema=schema,
        if_exists="append",
        index=False,
        chunksize=chunksize,
        method="multi",
    )
    print(f"Залито {len(df)} строк в {schema}.{table}")
    return len(df)


# ============================================================
# Удаления
# ============================================================
def delete_where(engine, schema: str, table: str, where: str, params: dict | None = None) -> int:
    """DELETE по произвольному условию. Возвращает число удалённых строк."""
    with engine.begin() as conn:
        res = conn.execute(
            text(f'DELETE FROM "{schema}"."{table}" WHERE {where}'), params or {}
        )
        return res.rowcount


def delete_day(engine, schema: str, table: str, date_col: str, day: date) -> int:
    """Удаляет строки за один день."""
    return delete_where(engine, schema, table,
                        where=f'"{date_col}" = :d', params={"d": day})


def delete_month(engine, schema: str, table: str, date_col: str, year: int, month: int) -> int:
    """Удаляет строки за месяц [YYYY-MM-01, следующий месяц)."""
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return delete_where(engine, schema, table,
                        where=f'"{date_col}" >= :d1 AND "{date_col}" < :d2',
                        params={"d1": start, "d2": end})


# ============================================================
# Проверки
# ============================================================
def get_row_count(engine, schema: str, table: str,
                  where: str | None = None, params: dict | None = None) -> int:
    """COUNT(*) с опциональным WHERE и именованными параметрами."""
    query = f'SELECT COUNT(*) FROM "{schema}"."{table}"'
    if where:
        query += f"\nWHERE {where}"
    with engine.begin() as conn:
        return conn.execute(text(query), params or {}).scalar()


def fetch_sample(engine, schema: str, table: str, limit: int = 2) -> list:
    with engine.begin() as conn:
        return conn.execute(
            text(f'SELECT * FROM "{schema}"."{table}" LIMIT :n'), {"n": limit}
        ).fetchall()
