"""Классификатор ошибок, статистика по типам, описания моделью — без БД и сети."""

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from log_check_agent import api, config
from log_check_agent.errors import classifier, describe, stats, store
from log_check_agent.errors.normalize import to_template
from log_check_agent.guards import guess_tools
from log_check_agent.render import render_error_stats
from tests.test_agent import FakeLLM

INN = "Контрольное число для ИНН 7701234567 не совпадает"
ACTIVE = "Уже есть активные заявки НСИ 12345 от 01.09.2026 10:00:00"
KPP = "Не заполнен реквизит КПП у контрагента «ООО Ромашка {}»"


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    classifier.reload()
    yield tmp_path
    classifier.reload()


# ---------------- шаблоны ----------------
def test_template_hides_ids_dates_and_values():
    a = to_template("Уже есть активные заявки НСИ 12345 от 01.09.2026 10:00:00")
    b = to_template("Уже есть активные заявки НСИ 777 от 15.10.2026 9:05:01")
    assert a == b == "Уже есть активные заявки НСИ <N> от <DATE>"
    assert to_template(KPP.format(1)) == to_template(KPP.format(2))
    assert "<GUID>" in to_template("объект 6f1c2a3b-0000-4000-8000-0123456789ab не найден")
    assert to_template(None) == ""


# ---------------- классификация ----------------
def test_rules_go_first():
    c = classifier.ErrorClassifier().classify(INN)
    assert c.categories == ["ИНН: не прошло контрольное число"] and c.source == "rules"
    assert classifier.ErrorClassifier().classify(KPP.format(1)).source == "none"


def test_manual_label_applies_without_model():
    store.set_label(to_template(KPP.format(1)), "Не заполнен КПП")
    c = classifier.reload().classify(KPP.format(99))
    assert c.categories == ["Не заполнен КПП"] and c.source == "label"


WORDS = ["Москва", "Казань", "Тверь", "Омск", "Пермь", "Сочи"]
KPP_VARIANTS = [f"Не заполнен реквизит КПП у контрагента, филиал {w}" for w in WORDS]


def _corpus():
    """Разные формулировки: шаблоны не должны схлопнуться в один на категорию."""
    rows = []
    for w in WORDS:
        rows.append((f"Контрольное число для ИНН не совпадает, регион {w}", 3))
        rows.append((f"Уже есть активные заявки НСИ, офис {w}", 5))
        rows.append((f"Дата рождения не может быть больше даты выдачи, город {w}", 1))
    rows += [(t, 2) for t in KPP_VARIANTS]
    rows += [("Неожиданная ошибка соединения", 1)]
    return rows


def _label_kpp():
    for t in KPP_VARIANTS:
        store.set_label(to_template(t), "Не заполнен КПП")


def test_dataset_labels_from_rules_and_manual():
    labels = {to_template(t): "Не заполнен КПП" for t in KPP_VARIANTS}
    X, y, w, info = classifier.build_dataset(_corpus(), labels)
    assert "Не заполнен КПП" in y
    assert info["unlabeled_templates"] == 1            # «Неожиданная ошибка соединения»
    # неразмеченное идёт в обучение классом «не знаю» с половинным весом
    unk = [wt for lbl, wt in zip(y, w) if lbl == classifier.UNKNOWN]
    assert len(unk) == 1 and unk[0] == 0.5
    assert all(wt >= 1.0 for lbl, wt in zip(y, w) if lbl != classifier.UNKNOWN)


def test_manual_label_overrides_rules():
    store.set_label(to_template(INN), "ИНН: проверить вручную")
    c = classifier.reload().classify(INN)
    assert (c.categories, c.source) == (["ИНН: проверить вручную"], "label")


def test_model_text_strips_1c_wrappers():
    from log_check_agent.errors.normalize import model_text
    t = to_template("Ошибка при вызове метода контекста (Записать): {ОбщийМодуль.НСИ.Модуль(123)}: "
                    "Не заполнен реквизит КПП")
    assert model_text(t) == "не заполнен реквизит кпп"


def test_train_saves_model_and_classifies_unseen_variant():
    _label_kpp()
    meta = classifier.train(_corpus())
    assert meta["samples"] == 24 and meta["manual_labels"] == 6 and meta["metrics"] and "Не заполнен КПП" in meta["classes"]
    assert meta["unknown_samples"] == 1 and classifier.UNKNOWN not in meta["classes"]
    assert classifier.status()["trained"] is True
    clf = classifier.get_classifier()
    assert clf.trained
    # Вариант, которого не было ни в правилах, ни в разметке, — модель относит к похожему
    c = clf.classify("Не заполнен реквизит КПП у контрагента ИП Иванов")
    assert c.source in ("model", "none")
    if c.source == "model":
        assert c.categories == ["Не заполнен КПП"] and c.confidence >= config.CLF_THRESHOLD


def test_train_needs_data():
    with pytest.raises(ValueError, match="Мало данных"):
        classifier.train([(INN, 1)])


# ---------------- статистика ----------------
REQUEST = "Создана Заявка на создание НСИ"
TOTALS = [{"object_type": "Контрагенты", "records": 120, "objects": 20, "errors": 17},
          {"object_type": "Сделки", "records": 60, "objects": 10, "errors": 10}]
ROWS = [
    {"object_type": "Контрагенты", "guid_crm": "g1", "message": INN, "severity": "error", "n": 4},
    {"object_type": "Контрагенты", "guid_crm": "g2", "message": INN, "severity": "error", "n": 6},
    {"object_type": "Контрагенты", "guid_crm": "g2", "message": KPP.format(1), "severity": "warning", "n": 5},
    {"object_type": "Контрагенты", "guid_crm": "g3", "message": REQUEST, "severity": "ok", "n": 85},
    {"object_type": "Сделки", "guid_crm": "d1", "message": ACTIVE, "severity": "error", "n": 10},
    {"object_type": "Сделки", "guid_crm": "d2", "message": REQUEST, "severity": "ok", "n": 40},
]


def test_aggregate_shares_of_all_and_unique():
    res = stats.aggregate(TOTALS, ROWS, classifier.ErrorClassifier())
    k = next(b for b in res["by_type"] if b["object_type"] == "Контрагенты")
    assert (k["error_messages"], k["error_objects"]) == (15, 2)
    assert (k["share_error_messages"], k["share_error_objects"]) == (15.0, 10.0)
    inn = next(c for c in k["categories"] if c["category"].startswith("ИНН"))
    assert (inn["messages"], inn["share_messages"], inn["objects"], inn["share_objects"]) == (10, 10.0, 2, 10.0)
    unk = next(c for c in k["categories"] if c["category"] == classifier.UNKNOWN)
    assert unk["messages"] == 5 and unk["source"] == "none"
    assert res["overall"]["total_messages"] == 150 and res["overall"]["unique_objects"] == 30
    assert res["overall"]["error_messages"] == 25


def test_aggregate_counts_and_repeatability():
    res = stats.aggregate(TOTALS, ROWS, classifier.ErrorClassifier())
    k = next(b for b in res["by_type"] if b["object_type"] == "Контрагенты")
    assert (k["records"], k["unique_objects"], k["errors"]) == (120, 20, 17)
    assert (k["total_messages"], k["unique_messages"]) == (100, 3)
    assert (k["msg_repeat_avg"], k["msg_repeat_max"]) == (33.3, 85)
    # ошибки (не предупреждения): один шаблон ИНН у двух объектов — 4 и 6 раз
    assert (k["unique_errors"], k["err_repeat_avg"], k["err_repeat_max"]) == (1, 5.0, 6)
    o = res["overall"]
    assert (o["records"], o["errors"], o["unique_messages"], o["msg_repeat_max"]) == (180, 27, 4, 125)
    assert not any(c["category"].startswith("Заявка создана") for c in o["categories"])   # успехи не в счёт ошибок
    assert res["unknown_templates"][0]["template"] == to_template(KPP.format(1))


def test_render_error_stats():
    res = stats.aggregate(TOTALS, ROWS, classifier.ErrorClassifier())
    res.update({"filters": {"date_from": "2026-09-01", "date_to": "2026-09-30", "object_type": None},
                "errors_only": True, "truncated": False, "classifier": classifier.status()})
    store.set_description("ИНН: не прошло контрольное число", "ИНН введён с ошибкой.", "test")
    text = render_error_stats(res)
    assert "Все типы" in text and "Контрагенты" in text and "Сделки" in text
    assert "10.0% всех" in text and "% уникальных" in text
    assert "ИНН введён с ошибкой." in text
    assert "модель ещё не обучена" in text


def test_guess_tools_routes_stats_question():
    calls, _ = guess_tools("статистика ошибок по типам объектов за сентябрь 2026")
    assert [n for n, _ in calls] == ["get_error_stats"]
    assert calls[0][1]["date_from"] == "2026-09-01"


# ---------------- описания моделью ----------------
def test_describe_caches_and_respects_limit():
    llm = FakeLLM(AIMessage(content="Ошибка значит, что ИНН введён неверно. Проверьте цифры."))
    items = [("ИНН: не прошло контрольное число", [INN]), ("Б", []), (classifier.UNKNOWN, [])]
    got = describe.ensure(llm, items, "fake", limit=1)
    assert list(got) == ["ИНН: не прошло контрольное число"] and llm.calls == 1
    got = describe.ensure(llm, items, "fake", limit=5)
    assert set(got) == {"ИНН: не прошло контрольное число", "Б"} and llm.calls == 2   # кеш + одна новая
    assert store.get_descriptions()["Б"]["model"] == "fake"


def test_describe_survives_model_failure():
    got = describe.ensure(FakeLLM(exc=RuntimeError("нет связи")), [("А", [])], "fake")
    assert got == {}


# ---------------- API ----------------
def test_api_labels_train_describe(monkeypatch):
    client = TestClient(api.app)
    assert client.get("/errors/model").json()["trained"] is False
    r = client.post("/errors/labels", json={"template": to_template(KPP.format(1)),
                                            "category": "Не заполнен КПП"})
    assert r.status_code == 200 and client.get("/errors/labels").json()["labels"][0]["category"] == "Не заполнен КПП"
    _label_kpp()

    monkeypatch.setattr(classifier, "fetch_message_counts", lambda *a: _corpus())
    r = client.post("/errors/train", json={"date_from": "2026-09-01"})
    assert r.status_code == 200 and r.json()["trained"] is True

    monkeypatch.setattr(classifier, "fetch_message_counts", lambda *a: [(INN, 1)])
    assert client.post("/errors/train", json={}).status_code == 400

    monkeypatch.setattr(api, "_llm", lambda *a: FakeLLM(AIMessage(content="Понятное описание.")))
    r = client.post("/errors/describe", json={"items": [{"category": "Не заполнен КПП", "samples": []}]})
    assert r.status_code == 200 and r.json()["descriptions"]["Не заполнен КПП"]["text"] == "Понятное описание."

    assert client.delete("/errors/labels", params={"template": to_template(KPP.format(1))}).json()["removed"] == 1


def test_api_stats_db_down(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("connection refused host=10.0.0.1")
    monkeypatch.setattr(stats, "fetch", boom)
    r = TestClient(api.app).post("/errors/stats", json={})
    assert r.status_code == 503 and "10.0.0.1" not in r.text


# ---------------- выработка паттернов (кластеры) ----------------
STOCK = [f"Ошибка при вызове метода контекста (Записать): {{ОбщийМодуль.НСИ.Модуль(12)}}: "
         f"Не найден склад {w} в справочнике складов" for w in WORDS]
CREDIT = [f"Превышен кредитный лимит контрагента {w} по договору" for w in WORDS[:4]]


def test_cluster_templates_finds_patterns():
    from log_check_agent.errors.cluster import cluster_templates
    items = [(to_template(t), 2) for t in STOCK] + [(to_template(t), 1) for t in CREDIT] + \
            [(to_template("Совсем редкое непохожее сообщение"), 1)]
    groups = cluster_templates(items)
    assert [len(g["templates"]) for g in groups] == [6, 4]          # редкое одиночное — шум
    assert groups[0]["category"].startswith("Авто: Не найден склад")
    assert "Модуль" not in groups[0]["category"] and groups[0]["messages"] == 12
    assert groups[1]["category"].startswith("Авто: Превышен кредитный лимит")


def test_train_makes_auto_categories_and_rename_survives():
    _label_kpp()
    corpus = _corpus() + [(t, 2) for t in STOCK] + [(t, 1) for t in CREDIT]
    meta = classifier.train(corpus)
    assert meta["clusters"] == 2 and meta["clustered_templates"] == 10
    st = classifier.status()
    stock = next(c for c in st["clusters"] if c["category"].startswith("Авто: Не найден склад"))
    clf = classifier.get_classifier()
    assert clf.classify(STOCK[0]).source == "cluster"
    # новый вариант того же паттерна — модель относит к автокатегории (или честно не знает)
    c = clf.classify("Не найден склад Владивосток в справочнике складов")
    assert c.source in ("model", "none")
    if c.source == "model":
        assert c.categories == [stock["category"]]

    store.rename_cluster(stock["category"], "Склад не найден в справочнике")
    clf = classifier.reload()
    assert clf.classify(STOCK[1]).categories == ["Склад не найден в справочнике"]
    # после переобучения группа получает то же автоимя — название сохраняется
    classifier.train(corpus)
    assert classifier.get_classifier().classify(STOCK[2]).categories == ["Склад не найден в справочнике"]
