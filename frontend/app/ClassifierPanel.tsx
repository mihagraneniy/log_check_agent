"use client";

import { useEffect, useState } from "react";
import { call, msg, n, post } from "./lib";
import type { ClassifierStatus, ClusterInfo, ErrorStats } from "./types";

// Классификатор ошибок — в «Настройках»: обучение, выработанные паттерны, ручная разметка
function Clusters({
  items,
  categories,
  onChange,
}: {
  items: ClusterInfo[];
  categories: string[];
  onChange: (s: ClassifierStatus) => void;
}) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  async function rename(c: ClusterInfo) {
    const new_name = (values[c.auto_name] ?? "").trim();
    if (!new_name) return;
    setError(null);
    try {
      onChange(await call<ClassifierStatus>("/api/errors/clusters/rename", post({ category: c.category, new_name })));
      setValues((v) => ({ ...v, [c.auto_name]: "" }));
    } catch (e) {
      setError(msg(e));
    }
  }

  if (!items.length) return null;
  const shown = open ? items : items.slice(0, 8);
  return (
    <div className="clusters">
      <h3>Выработанные паттерны ({items.length})</h3>
      <p className="hint">
        Группы похожих сообщений, которые не распознали правила и разметка. Дайте группе понятное имя или
        впишите существующую категорию — группа вольётся в неё. Имя сохранится при переобучении.
      </p>
      <ul className="unknown">
        {shown.map((c) => (
          <li key={c.auto_name}>
            <b>{c.category}</b>{" "}
            <span className="hint">
              {n(c.messages)} сообщ. · шаблонов {c.templates}
            </span>
            <code>{c.sample}</code>
            <div className="errors__row">
              <input
                type="text"
                list="cluster-categories"
                placeholder="новое имя или существующая категория"
                value={values[c.auto_name] ?? ""}
                onChange={(e) => setValues((v) => ({ ...v, [c.auto_name]: e.target.value }))}
              />
              <button type="button" onClick={() => void rename(c)} disabled={!(values[c.auto_name] ?? "").trim()}>
                Переименовать
              </button>
            </div>
          </li>
        ))}
      </ul>
      {items.length > 8 && (
        <button type="button" className="linkish" onClick={() => setOpen(!open)}>
          {open ? "свернуть" : `показать все (${items.length})`}
        </button>
      )}
      <datalist id="cluster-categories">
        {categories.map((c) => (
          <option key={c} value={c} />
        ))}
      </datalist>
      {error && <p className="job__error">{error}</p>}
    </div>
  );
}

function ModelCard({
  status,
  onTrained,
  onBusy,
}: {
  status: ClassifierStatus | null;
  onTrained: (s: ClassifierStatus) => void;
  onBusy?: (busy: boolean) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const meta = status?.meta;

  async function train() {
    setBusy(true);
    onBusy?.(true);
    setError(null);
    try {
      onTrained(await call<ClassifierStatus>("/api/errors/train", post({ date_from: null, date_to: null })));
    } catch (e) {
      setError(msg(e));
    } finally {
      setBusy(false);
      onBusy?.(false);
    }
  }

  return (
    <div className="errors__sub model">
      <h3>Модель</h3>
      <p className="model__about">
        Не нейросеть, а лёгкий статистический классификатор: сообщение без guid, дат и чисел разбирается на кусочки
        слов, и по ним модель угадывает категорию. Сначала срабатывают ваша разметка и правила, модель —
        только для того, что они не узнали. Если уверенность ниже порога, сообщение остаётся «не распознано»:
        лучше честно не узнать, чем приписать чужую категорию.
      </p>

      {!status && <p className="hint">Узнаю состояние…</p>}
      {status && (
        <dl className="model__facts">
          <div>
            <dt>Состояние</dt>
            <dd>
              {meta ? (
                <>
                  <span className="model__badge model__badge--ok">обучена</span>{" "}
                  {meta.trained_at.replace("T", " ").slice(0, 16).split(" ").map((x, i) => (i ? ` в ${x}` : x.split("-").reverse().join(".")))}
                </>
              ) : (
                <>
                  <span className="model__badge">не обучена</span> работают только правила и разметка
                </>
              )}
            </dd>
          </div>
          {meta && (
            <>
              <div>
                <dt>Выучено шаблонов</dt>
                <dd>
                  {n(meta.samples)} из {n(meta.templates)}{" "}
                  <span className="muted">
                    (из них ваша разметка {n(meta.manual_labels)}, паттерны {n(meta.clustered_templates ?? 0)}, остальное —
                    правила)
                  </span>
                </dd>
              </div>
              <div>
                <dt>Паттернов выработано</dt>
                <dd>{n(meta.clusters ?? 0)}</dd>
              </div>
              <div>
                <dt>Точность</dt>
                <dd>
                  {meta.metrics ? (
                    <>
                      {Math.round(meta.metrics.accuracy * 100)}%{" "}
                      <span className="muted">
                        на {n(meta.metrics.test_size)} отложенных шаблонах, F1 {meta.metrics.f1_macro}
                      </span>
                    </>
                  ) : (
                    <span className="muted">мало данных для проверки</span>
                  )}
                </dd>
              </div>
              <div>
                <dt>Порог уверенности</dt>
                <dd>{Math.round(meta.threshold * 100)}%</dd>
              </div>
            </>
          )}
          {!meta && (
            <div>
              <dt>Ручных меток</dt>
              <dd>{n(status.labels)}</dd>
            </div>
          )}
        </dl>
      )}
      {meta && Object.keys(meta.classes).length > 0 && (
        <details className="model__classes">
          <summary>Категории, которые модель знает ({Object.keys(meta.classes).length})</summary>
          <div className="classes">
            {Object.entries(meta.classes)
              .sort((x, y) => y[1] - x[1])
              .map(([c, k]) => (
                <span key={c}>
                  {c} · {k}
                </span>
              ))}
          </div>
        </details>
      )}

      <div className="model__action">
        <button type="button" onClick={train} disabled={busy}>
          {busy ? "Обучаю…" : status?.trained ? "Переобучить" : "Обучить"}
        </button>
        <span className="hint">
          Учится на всех сообщениях картотеки за всё время. Переобучайте после догрузки новых данных или ручной
          разметки.
        </span>
      </div>
      {error && <p className="job__error">{error}</p>}

      {status?.clusters && (
        <Clusters
          items={status.clusters}
          categories={meta ? Object.keys(meta.classes) : []}
          onChange={onTrained}
        />
      )}
    </div>
  );
}

function Unknown({
  items,
  categories,
  onLabeled,
}: {
  items: ErrorStats["unknown_templates"];
  categories: string[];
  onLabeled: () => void;
}) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);

  async function save(template: string) {
    const category = (values[template] ?? "").trim();
    if (!category) return;
    setError(null);
    try {
      await call("/api/errors/labels", post({ template, category }));
      setSaved((s) => ({ ...s, [template]: true }));
      onLabeled();
    } catch (e) {
      setError(msg(e));
    }
  }

  if (!items.length) return null;
  return (
    <div className="errors__sub">
      <h3>Нераспознанные шаблоны</h3>
      <p className="hint">
        Укажите категорию — существующую или новую. Разметка действует сразу; чтобы модель обобщила её на
        похожие сообщения, нажмите «Переобучить».
      </p>
      <datalist id="categories">
        {categories.map((c) => (
          <option key={c} value={c} />
        ))}
      </datalist>
      <ul className="unknown">
        {items.map((u) => (
          <li key={u.template}>
            <code>{u.template}</code>
            <div className="errors__row">
              <span className="hint">
                {n(u.messages)} сообщ. · {n(u.objects)} об.
              </span>
              <input
                type="text"
                list="categories"
                placeholder="категория"
                value={values[u.template] ?? ""}
                onChange={(e) => setValues((v) => ({ ...v, [u.template]: e.target.value }))}
                disabled={saved[u.template]}
              />
              <button
                type="button"
                onClick={() => void save(u.template)}
                disabled={saved[u.template] || !(values[u.template] ?? "").trim()}
              >
                {saved[u.template] ? "Размечено" : "Разметить"}
              </button>
            </div>
          </li>
        ))}
      </ul>
      {error && <p className="job__error">{error}</p>}
    </div>
  );
}

export default function ClassifierPanel({ onBusy }: { onBusy?: (busy: boolean) => void }) {
  const [status, setStatus] = useState<ClassifierStatus | null>(null);
  const [unknown, setUnknown] = useState<ErrorStats["unknown_templates"] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [key, setKey] = useState(0);

  const refresh = () => call<ClassifierStatus>("/api/errors/model").then(setStatus, (e) => setError(msg(e)));
  useEffect(() => {
    void refresh();
  }, []);

  async function loadUnknown() {
    setLoading(true);
    setError(null);
    try {
      const s = await call<ErrorStats>(
        "/api/errors/stats",
        post({ date_from: null, date_to: null, object_type: null, errors_only: true }),
      );
      setUnknown(s.unknown_templates);
      setKey((k) => k + 1);
    } catch (e) {
      setError(msg(e));
    } finally {
      setLoading(false);
    }
  }

  const categories = status?.meta ? Object.keys(status.meta.classes) : [];
  return (
    <section className="paper settings errors">
      <h2>Классификатор ошибок</h2>
      <p className="hint">
        Раскладывает сообщения об ошибках по категориям для «Сводки» и докладов. Трогать нужно, когда в сводке много
        «не распознано»: переобучите или разметьте шаблоны вручную.
      </p>
      <ModelCard status={status} onTrained={(s) => { setStatus(s); if (unknown) void loadUnknown(); }} onBusy={onBusy} />
      <div className="errors__row">
        <button type="button" onClick={() => void loadUnknown()} disabled={loading}>
          {loading ? "Ищу…" : unknown ? "Обновить нераспознанные" : "Показать нераспознанные шаблоны"}
        </button>
        {unknown && <span className="hint">{unknown.length ? `найдено: ${unknown.length}` : "всё распознано"}</span>}
      </div>
      {error && <p className="job__error">{error}</p>}
      {unknown && <Unknown key={key} items={unknown} categories={categories} onLabeled={() => void refresh()} />}
    </section>
  );
}
