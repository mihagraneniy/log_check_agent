"""Классификация ошибок: правила + обученная модель.

  • Правила (CRM_LOG_RULES из crm_data, бывшие classify_errors.DEFAULT_RULES в их числе)
    срабатывают первыми и могут дать несколько категорий одному сообщению.
  • Что правила не распознали — относит модель, если уверена (>= CLF_THRESHOLD).
  • Модель учится на шаблонах сообщений (normalize.to_template): метка — ручная
    разметка шаблона, а если её нет — первая сработавшая категория правил.
    Без ручной разметки модель знает только категории правил; новые категории
    появляются, когда размечаешь нераспознанные шаблоны.
"""

import logging
import math
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache

from .. import config
from . import store
from .normalize import to_template

log = logging.getLogger(__name__)

UNKNOWN = "Не распознано"
MIN_SAMPLES = 10


@dataclass
class Classification:
    categories: list = field(default_factory=list)
    source: str = "none"          # rules | label | model | none
    confidence: float = 0.0


def rule_labels(text):
    from ..crm_data import _COMPILED_LOG_RULES
    if not isinstance(text, str) or not text.strip():
        return []
    return [name for name, rx in _COMPILED_LOG_RULES if rx.search(text)]


class ErrorClassifier:
    def __init__(self, pipeline=None, labels=None, threshold=None):
        self.pipeline = pipeline
        self.labels = labels if labels is not None else {}
        self.threshold = config.CLF_THRESHOLD if threshold is None else threshold
        self._cache = lru_cache(maxsize=50_000)(self._classify_uncached)

    @property
    def trained(self):
        return self.pipeline is not None

    def _classify_uncached(self, text):
        cats = rule_labels(text)
        if cats:
            return Classification(cats, "rules", 1.0)
        tpl = to_template(text)
        if tpl in self.labels:                        # ручная разметка — без модели
            return Classification([self.labels[tpl]], "label", 1.0)
        if self.pipeline is not None and tpl:
            proba = self.pipeline.predict_proba([tpl])[0]
            i = int(proba.argmax())
            if proba[i] >= self.threshold:
                return Classification([str(self.pipeline.classes_[i])], "model", float(proba[i]))
        return Classification([], "none", 0.0)

    def classify(self, text) -> Classification:
        return self._cache(text if isinstance(text, str) else "")


_current = None
_current_lock = threading.Lock()


def get_classifier() -> ErrorClassifier:
    """Классификатор процесса; после обучения или разметки — reload()."""
    global _current
    with _current_lock:
        if _current is None:
            try:
                pipeline = store.load_model()
            except Exception as e:  # noqa: BLE001 — битый файл модели не должен ронять ответы
                log.warning("Модель классификатора не загружена: %s", e)
                pipeline = None
            _current = ErrorClassifier(pipeline, store.get_labels())
        return _current


def reload():
    global _current
    with _current_lock:
        _current = None
    return get_classifier()


def classify_message(text):
    """Категории сообщения для отчётов: правила, разметка или модель; [] — не распознано."""
    return get_classifier().classify(text).categories


# ---------------- Обучение ----------------
def build_dataset(message_counts, labels):
    """message_counts: [(текст, сколько раз)] -> шаблоны с метками и весами."""
    tpl_count, tpl_sample = Counter(), {}
    for text, n in message_counts:
        tpl = to_template(text)
        if not tpl:
            continue
        tpl_count[tpl] += int(n or 1)
        tpl_sample.setdefault(tpl, text)

    X, y, w, unlabeled = [], [], [], 0
    for tpl, n in tpl_count.items():
        label = labels.get(tpl)
        if label is None:
            cats = rule_labels(tpl_sample[tpl])
            label = cats[0] if cats else None
        if label is None:
            unlabeled += 1
            continue
        X.append(tpl)
        y.append(label)
        w.append(1.0 + math.log(n))       # частые шаблоны важнее, но без перекоса
    return X, y, w, {"templates": len(tpl_count), "unlabeled_templates": unlabeled}


def make_pipeline():
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    return Pipeline([
        ("tfidf", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5),
                                  sublinear_tf=True, lowercase=True)),
        ("clf", LogisticRegression(max_iter=2000, class_weight="balanced")),
    ])


def train(message_counts, labels=None, period=None):
    """Обучает и сохраняет модель. Возвращает метаданные (что показать на фронте)."""
    from sklearn.metrics import accuracy_score, f1_score
    from sklearn.model_selection import train_test_split

    labels = store.get_labels() if labels is None else labels
    X, y, w, info = build_dataset(message_counts, labels)
    classes = Counter(y)
    if len(X) < MIN_SAMPLES or len(classes) < 2:
        raise ValueError(f"Мало данных для обучения: шаблонов с метками {len(X)}, "
                         f"категорий {len(classes)} (нужно от {MIN_SAMPLES} и от 2)")

    metrics = None
    if min(classes.values()) >= 2 and len(X) >= 20:
        Xtr, Xte, ytr, yte, wtr, _ = train_test_split(
            X, y, w, test_size=0.2, stratify=y, random_state=42)
        p = make_pipeline()
        p.fit(Xtr, ytr, clf__sample_weight=wtr)
        pred = p.predict(Xte)
        metrics = {"accuracy": round(accuracy_score(yte, pred), 3),
                   "f1_macro": round(f1_score(yte, pred, average="macro"), 3),
                   "test_size": len(Xte)}

    pipeline = make_pipeline()
    pipeline.fit(X, y, clf__sample_weight=w)
    meta = {
        "trained_at": datetime.now().isoformat(timespec="seconds"),
        "period": period or {},
        "samples": len(X),
        "manual_labels": sum(1 for t in X if t in labels),
        "classes": dict(sorted(classes.items(), key=lambda kv: -kv[1])),
        "metrics": metrics,
        "threshold": config.CLF_THRESHOLD,
        **info,
    }
    store.save_model(pipeline, meta)
    reload()
    return meta


def fetch_message_counts(date_from=None, date_to=None, object_type=None):
    """Различные тексты сообщений с частотой — группировка на стороне БД."""
    from ..common import _norm_date
    from ..db import run
    where, params = ["message is not null"], {}
    df, dt = _norm_date(date_from), _norm_date(date_to)
    if df:
        where.append("ingest_date >= %(df)s")
        params["df"] = df
    if dt:
        where.append("ingest_date <= %(dt)s")
        params["dt"] = dt
    if object_type:
        where.append("coalesce(object_type,'') ILIKE %(ot)s")
        params["ot"] = f"%{object_type}%"
    rows = run(f"""
        SELECT message, count(*) AS n
        FROM stg.crm_log_events
        WHERE {' AND '.join(where)}
        GROUP BY message
        LIMIT {config.MAX_LOG_ROWS}
    """, params)
    return [(r["message"], r["n"]) for r in rows]


def status():
    meta = store.get_meta()
    return {"trained": meta is not None, "meta": meta,
            "labels": len(store.list_labels()), "threshold": config.CLF_THRESHOLD}
