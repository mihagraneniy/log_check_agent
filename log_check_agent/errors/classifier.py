"""Классификация ошибок: правила + обученная модель.

  • Ручная разметка шаблона главнее всего: ею можно поправить и ошибку правил.
  • Правила (CRM_LOG_RULES из crm_data) — дальше; могут дать несколько категорий.
  • Дальше — автокатегории: при обучении шаблоны без метки кластеризуются (errors.cluster),
    крупные группы становятся категориями «Авто: …» (их можно переименовать).
  • Что не распознали ни разметка, ни правила, ни кластеры — относит модель, если уверена.
  • Модель учится на шаблонах сообщений (normalize.to_template): метка — ручная
    разметка, иначе первая категория правил. Шаблоны без метки идут в обучение
    отдельным классом «Не распознано»: так модель умеет сказать «не знаю», а не
    приписывает любое незнакомое сообщение ближайшей известной категории.
    Признаки — шаблон без служебных обёрток 1С (normalize.model_text).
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
from .normalize import model_text, to_template

log = logging.getLogger(__name__)

UNKNOWN = "Не распознано"
MIN_SAMPLES = 10


@dataclass
class Classification:
    categories: list = field(default_factory=list)
    source: str = "none"          # label | rules | cluster | model | none
    confidence: float = 0.0


def _rule_names():
    from ..crm_data import _COMPILED_LOG_RULES
    return _COMPILED_LOG_RULES


def rule_labels(text):
    from ..crm_data import _COMPILED_LOG_RULES
    if not isinstance(text, str) or not text.strip():
        return []
    return [name for name, rx in _COMPILED_LOG_RULES if rx.search(text)]


class ErrorClassifier:
    def __init__(self, pipeline=None, labels=None, threshold=None, auto=None, aliases=None):
        self.pipeline = pipeline
        self.labels = labels if labels is not None else {}
        self.auto = auto or {}            # шаблон -> автокатегория (кластер)
        self.aliases = aliases or {}      # автоимя -> ваше имя
        self.threshold = config.CLF_THRESHOLD if threshold is None else threshold
        self._cache = lru_cache(maxsize=50_000)(self._classify_uncached)

    @property
    def trained(self):
        return self.pipeline is not None

    def _classify_uncached(self, text):
        tpl = to_template(text)
        if tpl in self.labels:                        # ручная разметка — главнее правил
            return Classification([self.labels[tpl]], "label", 1.0)
        cats = rule_labels(text)
        if cats:
            return Classification(cats, "rules", 1.0)
        if tpl in self.auto:
            return Classification([self.auto[tpl]], "cluster", 1.0)
        if self.pipeline is not None and tpl:
            proba = self.pipeline.predict_proba([tpl])[0]
            i = int(proba.argmax())
            label = str(self.pipeline.classes_[i])
            if label != UNKNOWN and proba[i] >= self.threshold:
                return Classification([self.aliases.get(label, label)], "model", float(proba[i]))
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
            _current = ErrorClassifier(pipeline, store.get_labels(),
                                       auto=store.get_auto_labels(), aliases=store.get_aliases())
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
def _templates(message_counts):
    tpl_count, tpl_sample = Counter(), {}
    for text, n in message_counts:
        tpl = to_template(text)
        if not tpl:
            continue
        tpl_count[tpl] += int(n or 1)
        tpl_sample.setdefault(tpl, text)
    return tpl_count, tpl_sample


def _known_label(tpl, sample, labels):
    label = labels.get(tpl)
    if label is None:
        cats = rule_labels(sample)
        label = cats[0] if cats else None
    return label


def unlabeled_templates(message_counts, labels):
    """[(шаблон, сколько)] — то, что не распознали ни разметка, ни правила: материал для кластеров."""
    tpl_count, tpl_sample = _templates(message_counts)
    return [(t, n) for t, n in tpl_count.items() if _known_label(t, tpl_sample[t], labels) is None]


def build_dataset(message_counts, labels, auto=None):
    """message_counts: [(текст, сколько раз)] -> шаблоны с метками и весами.
    auto — {шаблон: автокатегория} из кластеризации."""
    auto = auto or {}
    tpl_count, tpl_sample = _templates(message_counts)

    X, y, w, unlabeled = [], [], [], 0
    for tpl, n in tpl_count.items():
        label = _known_label(tpl, tpl_sample[tpl], labels)
        if label is None:
            label = auto.get(tpl)
        weight = 1.0 + math.log(n)        # частые шаблоны важнее, но без перекоса
        if label is None:
            # «не знаю» — тоже класс, но с меньшим весом: неразмеченное ≠ точно чужое
            unlabeled += 1
            label, weight = UNKNOWN, weight * 0.5
        X.append(tpl)
        y.append(label)
        w.append(weight)
    return X, y, w, {"templates": len(tpl_count), "unlabeled_templates": unlabeled}


def make_pipeline():
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    return Pipeline([
        ("tfidf", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5),
                                  sublinear_tf=True, preprocessor=model_text)),
        ("clf", LogisticRegression(max_iter=2000, class_weight="balanced")),
    ])


def train(message_counts, labels=None, period=None):
    """Обучает и сохраняет модель. Возвращает метаданные (что показать на фронте)."""
    from sklearn.metrics import accuracy_score, f1_score
    from sklearn.model_selection import train_test_split

    from .cluster import cluster_templates

    labels = store.get_labels() if labels is None else labels
    # 1) выработка паттернов: группы похожих нераспознанных шаблонов -> автокатегории
    taken = set(labels.values()) | {name for name, _ in _rule_names()}
    clusters = cluster_templates(unlabeled_templates(message_counts, labels), taken_names=taken)
    aliases = store.get_aliases()
    auto = {t: aliases.get(c["category"], c["category"]) for c in clusters for t in c["templates"]}
    # 2) обучение на правилах, разметке и автокатегориях; остальное — класс «не знаю»
    X, y, w, info = build_dataset(message_counts, labels, auto)
    classes = Counter(y)
    known = {c: n for c, n in classes.items() if c != UNKNOWN}
    labeled = sum(known.values())
    if labeled < MIN_SAMPLES or len(known) < 2:
        raise ValueError(f"Мало данных для обучения: шаблонов с метками {labeled}, "
                         f"категорий {len(known)} (нужно от {MIN_SAMPLES} и от 2). "
                         "Разметьте нераспознанные шаблоны на вкладке «Ошибки».")

    metrics = None
    if len(X) >= 20:
        Xtr, Xte, ytr, yte, wtr, _ = train_test_split(
            X, y, w, test_size=0.2, random_state=42,
            stratify=y if min(classes.values()) >= 2 else None)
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
        "samples": labeled,
        "unknown_samples": classes.get(UNKNOWN, 0),
        "manual_labels": sum(1 for t in X if t in labels),
        "clusters": len(clusters),
        "clustered_templates": len(auto),
        "classes": dict(sorted(known.items(), key=lambda kv: -kv[1])),
        "metrics": metrics,
        "threshold": config.CLF_THRESHOLD,
        **info,
    }
    store.save_clusters(clusters)
    store.save_model(pipeline, meta)
    reload()
    return meta


def fetch_message_counts(date_from=None, date_to=None, object_type=None):
    """Различные тексты сообщений с частотой за период (день события — как во всех отчётах).
    Самые частые — первыми: при обрезке по MAX_LOG_ROWS теряются редкие, а не случайные."""
    from ..common import event_filters
    from ..db import run
    where, params, _ = event_filters(date_from, date_to, object_type)
    where.append("nullif(trim(message), '') IS NOT NULL")
    rows = run(f"""
        SELECT message, count(*) AS n
        FROM stg.crm_log_events
        WHERE {' AND '.join(where)}
        GROUP BY message
        ORDER BY n DESC
        LIMIT {config.MAX_LOG_ROWS}
    """, params)
    return [(r["message"], r["n"]) for r in rows]


def status():
    meta = store.get_meta()
    clusters = store.get_clusters()
    aliases = clusters.get("aliases", {})
    return {"trained": meta is not None, "meta": meta,
            "labels": len(store.list_labels()), "threshold": config.CLF_THRESHOLD,
            "clusters": [{"category": aliases.get(c["category"], c["category"]), "auto_name": c["category"],
                          "templates": len(c["templates"]), "messages": c["messages"],
                          "sample": c["templates"][0]}
                         for c in clusters.get("clusters", [])][:50]}
