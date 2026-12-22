"""ETL-логика загрузки логов CRM за день: файлы с сетевой шары -> raw.crm_logs_raw.
Перенесено из agent/load_crm_logs.py (дневная часть); корень шары — из CRM_LOGS_ROOT.
"""

import csv
import glob
import os
from datetime import date

import pandas as pd

from . import dwh_utils as dwu

# ------------------------------------------------------------
# Конфигурация
# ------------------------------------------------------------
# Корень шары с протоколами: <root>\ГГГГ\ГГГГ-ММ\ГГГГ-ММ-ДД\*.csv
LOGS_ROOT = os.getenv("CRM_LOGS_ROOT", "").strip()
SCHEMA = "raw"
TABLE = "crm_logs_raw"
DATE_COL = "ingest_date"
SRC_COL = "src_row"   # номер строки в дне (файлы по имени, строки по порядку) — порядок этапов

EXPECTED_COLS = [
    "ДатаСеанса",
    "GuidCRM",
    "GuidCRMЗапрашиваемый",
    "GuidCRMNew",
    "ВидОбъекта",
    "ТипСобытия",
    "МестоВозникновения",
    "ДополнительныйПараметр",
    "ТекстСообщения",
]


# ------------------------------------------------------------
# Extract
# ------------------------------------------------------------
def day_base_path(day: date, root: str | None = None) -> str:
    """Папка месяца на шаре: <root>\\ГГГГ\\ГГГГ-ММ (как в crm_logs_flow)."""
    root = root or LOGS_ROOT
    if not root:
        raise RuntimeError("Не задан CRM_LOGS_ROOT — путь к шаре с протоколами загрузки (см. .env.example)")
    return os.path.join(root, str(day.year), f"{day.year}-{day.month:02d}")


def discover_day_files(day: date, root: str | None = None) -> list[str]:
    """CSV ровно за один день; дня без файлов — пустой список, не ошибка."""
    try:
        return discover_files(day_base_path(day, root), f"{day.isoformat()}*",
                              until_date=day, from_date=day)
    except FileNotFoundError:
        return []


def discover_files(
    base_path: str,
    folder_pattern: str,
    until_date: date | None = None,
    from_date: date | None = None,
) -> list[str]:
    """Непустые CSV в дневных подпапках.
    Фильтр периода: from_date <= дата папки <= until_date."""
    files = glob.glob(os.path.join(base_path, folder_pattern, "*.csv"))
    files = sorted(f for f in files if os.path.isfile(f) and os.path.getsize(f) > 0)

    if until_date is not None or from_date is not None:
        kept = []
        for f in files:
            try:
                d = dwu.extract_date_from_path(f)
            except ValueError:
                print(f"  пропускаем (нет даты в пути): {f}")
                continue
            if until_date and d > until_date:
                continue
            if from_date and d < from_date:
                continue
            kept.append(f)
        files = kept

    if not files:
        raise FileNotFoundError(
            f"Нет CSV-файлов в {base_path} (период: {from_date}..{until_date})"
        )
    print(f"Найдено файлов: {len(files)}")
    for f in files[:3]:
        print("  ", f)
    return files


def count_csv_rows(files: list[str]) -> int:
    """Сколько строк данных в файлах на самом деле (модуль csv понимает кавычки и
    переносы строк внутри полей). Нужен, чтобы заметить строки, которые DuckDB
    молча отбросил (ignore_errors=True)."""
    total = 0
    for f in files:
        with open(f, encoding="utf-8-sig", newline="") as fh:
            rows = sum(1 for row in csv.reader(fh, delimiter=";", quotechar='"') if any(row))
        total += max(rows - 1, 0)   # минус заголовок
    return total


def extract(files: list[str]) -> pd.DataFrame:
    """Читает все CSV одним запросом DuckDB (+ колонка filename).
    В df.attrs["lost_rows"] — сколько строк файлов не попало в df."""
    files = sorted(files)
    df = dwu.read_csv_duckdb(files, add_filename=True)
    try:
        df.attrs["lost_rows"] = max(count_csv_rows(files) - len(df), 0)
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        print(f"Не удалось пересчитать строки файлов: {e}")
        df.attrs["lost_rows"] = None
    return df


# ------------------------------------------------------------
# Transform
# ------------------------------------------------------------
def transform(df: pd.DataFrame) -> pd.DataFrame:
    """Чистка служебных колонок + ingest_date + контроль схемы."""
    df = dwu.drop_auto_columns(df)
    df = dwu.add_ingest_date(df, source_col="filename", col_name=DATE_COL)

    missing = [c for c in EXPECTED_COLS if c not in df.columns]
    if missing:
        raise ValueError(f"В данных не найдены колонки: {missing}")

    # Порядок строк как в файлах: DuckDB сохраняет порядок вставки
    df[SRC_COL] = range(1, len(df) + 1)
    final_cols = [DATE_COL] + EXPECTED_COLS + [SRC_COL]
    extra = [c for c in df.columns if c not in final_cols]
    if extra:
        print(f"Лишние колонки будут удалены: {extra}")

    print(f"Итоговые колонки: {final_cols}, строк: {len(df)}")
    return df[final_cols]


def check_no_null_dates(df: pd.DataFrame) -> None:
    """Контроль transform: в df не должно быть пустых дат."""
    n = int(df[DATE_COL].isna().sum())
    if n:
        raise RuntimeError(f"В df {n} строк с пустым {DATE_COL} — transform сломан")


# ------------------------------------------------------------
# Load / Verify: день (для ежедневного Prefect-флоу)
# ------------------------------------------------------------
def load_day(df: pd.DataFrame, day: date, recreate: bool = False, engine=None) -> dict:
    """Заливка ОДНОГО дня: чистятся сироты и строки этого дня, потом insert."""
    if engine is None:
        engine = dwu.connect_to_dwh()
        dwu.test_connect(engine)

    dwu.ensure_table(engine, SCHEMA, TABLE, df,
                     col_types={DATE_COL: "DATE", SRC_COL: "BIGINT"}, replace=recreate)

    orphans = deleted = 0
    if not recreate:
        orphans = dwu.delete_where(engine, SCHEMA, TABLE, where=f'"{DATE_COL}" IS NULL')
        if orphans:
            print(f"Удалено строк-сирот без {DATE_COL}: {orphans}")
        deleted = dwu.delete_day(engine, SCHEMA, TABLE, DATE_COL, day)
        print(f"Удалено старых строк за {day}: {deleted}")

    loaded = dwu.load_df(engine, df, SCHEMA, TABLE)
    return {"deleted_orphans": orphans, "deleted_old": deleted, "loaded": loaded}


def verify_day(day: date, expected_rows: int, engine=None) -> dict:
    engine = engine or dwu.connect_to_dwh()
    in_table = dwu.get_row_count(
        engine, SCHEMA, TABLE, where=f'"{DATE_COL}" = :d', params={"d": day}
    )
    if in_table != expected_rows:
        raise RuntimeError(f"Расхождение: залили {expected_rows}, в таблице за {day} {in_table}")

    nulls = dwu.get_row_count(engine, SCHEMA, TABLE, where=f'"{DATE_COL}" IS NULL')
    if nulls:
        raise RuntimeError(f"В таблице {nulls} строк с пустым {DATE_COL}")

    print(f"Проверка пройдена: {in_table} строк за {day}, пустых дат: 0")
    return {"rows_in_table": in_table}