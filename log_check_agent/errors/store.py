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


# ---------------- Автокатегории (кластеры) ----------------
# clusters.json: {"clusters": [{category, templates, messages}], "aliases": {авто-имя: имя от вас}}
# Переименования (aliases) переживают переобучение: если группа снова получит то же
# автоимя, к ней применится ваше название.
def _clusters_raw():
    return _read_json("clusters.json", {"clusters": [], "aliases": {}})


def get_clusters() -> dict:
    with _lock:
        return _clusters_raw()


def save_clusters(clusters):
    with _lock:
        data = _clusters_raw()
        data["clusters"] = clusters
        _write_json("clusters.json", data)


def get_aliases() -> dict:
    with _lock:
        return _clusters_raw().get("aliases", {})


def get_auto_labels() -> dict:
    """{шаблон: категория} по кластерам, с учётом переименований."""
    with _lock:
        data = _clusters_raw()
    aliases = data.get("aliases", {})
    return {t: aliases.get(c["category"], c["category"])
            for c in data.get("clusters", []) for t in c["templates"]}


def rename_cluster(category, new_name):
    """Переименовать автокатегорию или влить её в существующую (new_name — её имя)."""
    category, new_name = (category or "").strip(), (new_name or "").strip()
    if not category or not new_name:
        raise ValueError("Нужны старое и новое имя")
    with _lock:
        data = _clusters_raw()
        aliases = data.setdefault("aliases", {})
        # category может быть уже переименованной: ищем исходные автоимена
        sources = [k for k, v in aliases.items() if v == category]
        if any(c["category"] == category for c in data.get("clusters", [])):
            sources.append(category)
        if not sources:
            raise ValueError(f"Нет такой автокатегории: {category}")
        for src in sources:
            if src == new_name:
                aliases.pop(src, None)
            else:
                aliases[src] = new_name
        _write_json("clusters.json", data)
    return len(sources)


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
