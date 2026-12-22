"""Файлы классификатора в DATA_DIR: ручная разметка, модель, описания категорий."""

import json
import os
import threading
from datetime import datetime

from .. import config

_lock = threading.Lock()


def path(name):
    return os.path.join(config.DATA_DIR, name)


def _read_json(name, default):
    try:
        with open(path(name), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def _write_json(name, data):
    os.makedirs(config.DATA_DIR, exist_ok=True)
    tmp = path(name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path(name))       # атомарно: файл не бывает наполовину записан


def _now():
    return datetime.now().isoformat(timespec="seconds")


# ---------------- Ручная разметка шаблонов ----------------
def get_labels() -> dict:
    """{шаблон: категория}"""
    with _lock:
        return {r["template"]: r["category"] for r in _read_json("labels.json", [])}


def list_labels() -> list:
    with _lock:
        return _read_json("labels.json", [])


def set_label(template, category):
    template, category = (template or "").strip(), (category or "").strip()
    if not template or not category:
        raise ValueError("Нужны шаблон и категория")
    with _lock:
        rows = [r for r in _read_json("labels.json", []) if r["template"] != template]
        rows.append({"template": template, "category": category, "added_at": _now()})
        _write_json("labels.json", rows)
    return len(rows)


def delete_label(template):
    with _lock:
        rows = _read_json("labels.json", [])
        left = [r for r in rows if r["template"] != template]
        _write_json("labels.json", left)
    return len(rows) - len(left)


# ---------------- Описания категорий ----------------
def get_descriptions() -> dict:
    with _lock:
        return _read_json("descriptions.json", {})


def set_description(category, text, model):
    with _lock:
        data = _read_json("descriptions.json", {})
        data[category] = {"text": text, "model": model, "generated_at": _now()}
        _write_json("descriptions.json", data)


# ---------------- Метаданные модели ----------------
MODEL_FILE = "error_clf.joblib"
META_FILE = "error_clf.json"


def get_meta():
    with _lock:
        return _read_json(META_FILE, None)


def save_model(pipeline, meta):
    import joblib
    os.makedirs(config.DATA_DIR, exist_ok=True)
    with _lock:
        tmp = path(MODEL_FILE) + ".tmp"
        joblib.dump(pipeline, tmp)
        os.replace(tmp, path(MODEL_FILE))
        _write_json(META_FILE, meta)


def load_model():
    import joblib
    try:
        return joblib.load(path(MODEL_FILE))
    except FileNotFoundError:
        return None
