"""Выработка паттернов: кластеризация шаблонов, которые не распознали ни правила, ни разметка.

Похожие по словам шаблоны (доля общих слов, без служебных обёрток 1С)
собираются в группы. Группа, набравшая хотя бы MIN_MESSAGES сообщений, становится
автокатегорией «Авто: <суть самого частого шаблона>». Модель учится на ней так же,
как на категориях правил, и относит к ней новые похожие сообщения. Автокатегорию
можно переименовать или влить в существующую (store.rename_cluster).
"""

import re

from .normalize import model_text, strip_wrappers

PREFIX = "Авто: "
MIN_MESSAGES = 3          # меньше — шум, остаётся «не распознано»
DISTANCE = 0.5            # 1 − косинусная близость, ниже — в одну группу
MAX_TEMPLATES = 3000      # самые частые; матрица близости — MAX² чисел
NAME_LEN = 70

_PLACEHOLDERS = re.compile(r"«<VAL>»|\"<VAL>\"|'<VAL>'|<GUID>|<DATE>|<EMAIL>|<PHONE>|<N>")


def display_name(template) -> str:
    """Человеческое имя группы: шаблон без обёрток 1С и заглушек, обрезанный по слову."""
    s = _PLACEHOLDERS.sub("…", strip_wrappers(template))
    s = re.sub(r"(?:…\s*){2,}", "… ", s)
    s = re.sub(r"\s+", " ", s).strip(" :.,;-…")
    s = s[:1].upper() + s[1:]
    if len(s) > NAME_LEN:
        s = s[:NAME_LEN].rsplit(" ", 1)[0] + "…"
    return s or "без текста"


# Служебные слова не должны склеивать разные по смыслу сообщения
_STOP = frozenset("""для при или что как это был была было были нет есть уже его она они
оно так также все всех по под над без про через после перед между если чем then the and""".split())


def _vectors(texts):
    """Мешок слов (есть/нет), нормированный: косинус = доля общих слов.
    Без IDF: уникальное имя или значение в сообщении не должно разводить варианты одной ошибки."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    try:
        vec = TfidfVectorizer(analyzer="word", token_pattern=r"(?u)\b[^\W\d_]{3,}\b",
                              stop_words=list(_STOP), use_idf=False, binary=True)
        return vec.fit_transform(texts)
    except ValueError:                             # одни цифры/заглушки — слов нет
        vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), use_idf=False)
        return vec.fit_transform(texts)


def cluster_templates(items, taken_names=(), min_messages=MIN_MESSAGES, distance=DISTANCE):
    """items: [(шаблон, сколько сообщений)] без метки.
    -> [{"category", "templates", "messages"}] по убыванию сообщений."""
    items = sorted(((t, int(n)) for t, n in items if t), key=lambda x: -x[1])[:MAX_TEMPLATES]
    if not items:
        return []
    if len(items) == 1:
        groups = [[0]]
    else:
        from sklearn.cluster import AgglomerativeClustering
        X = _vectors([model_text(t) for t, _ in items])
        sim = (X @ X.T).toarray()                  # строки TF-IDF нормированы: это косинус
        dist = (1.0 - sim).clip(min=0.0)
        for i in range(len(items)):
            dist[i, i] = 0.0                       # шаблон без слов: нулевой вектор, но с собой он совпадает
        labels = AgglomerativeClustering(n_clusters=None, metric="precomputed", linkage="average",
                                         distance_threshold=distance).fit_predict(dist)
        by = {}
        for i, lbl in enumerate(labels):
            by.setdefault(int(lbl), []).append(i)
        groups = list(by.values())

    used = set(taken_names)
    out = []
    for idx in groups:
        messages = sum(items[i][1] for i in idx)
        if messages < min_messages:
            continue
        idx.sort(key=lambda i: -items[i][1])
        name = PREFIX + display_name(items[idx[0]][0])
        base, k = name, 2
        while name in used:
            name, k = f"{base} ({k})", k + 1
        used.add(name)
        out.append({"category": name, "templates": [items[i][0] for i in idx], "messages": messages})
    out.sort(key=lambda c: -c["messages"])
    return out
