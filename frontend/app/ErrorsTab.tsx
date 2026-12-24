"use client";

import { useCallback, useEffect, useState } from "react";
import type { CategoryStat, ClassifierStatus, ClusterInfo, ErrorStats, TypeStat } from "./types";

export const OBJECT_TYPES = [
  { value: "", label: "все типы" },
  { value: "Сделк", label: "сделки" },
  { value: "Контрагент", label: "контрагенты" },
  { value: "Физическ", label: "физлица" },
  { value: "Юридическ", label: "юрлица" },
];

const SOURCE: Record<CategoryStat["source"], string> = {
  rules: "правила",
  label: "разметка",
  cluster: "кластер",
  model: "модель",
  none: "—",
};

export async function call<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, { cache: "no-store", ...init });
  if (!r.ok) {
    const body = (await r.json().catch(() => ({}))) as { detail?: unknown };
    const detail = typeof body.detail === "string" ? body.detail : `код ${r.status}`;
    throw new Error(detail);
  }
  return (await r.json()) as T;
}

export const post = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const n = (x: number) => x.toLocaleString("ru-RU");
export const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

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
  period,
  onTrained,
}: {
  status: ClassifierStatus | null;
  period: { date_from: string; date_to: string };
  onTrained: (s: ClassifierStatus) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const meta = status?.meta;

  async function train() {
    setBusy(true);
    setError(null);
    try {
      onTrained(
        await call<ClassifierStatus>(
          "/api/errors/train",
          post({ date_from: period.date_from || null, date_to: period.date_to || null }),
        ),
      );
    } catch (e) {
      setError(msg(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="errors__card">
      <div className="errors__row">
        <h2>Модель классификатора</h2>
        <button type="button" onClick={train} disabled={busy}>
          {busy ? "Обучаю…" : status?.trained ? "Переобучить" : "Обучить"}
        </button>
      </div>
      {!status && <p className="hint">Узнаю состояние…</p>}
      {status && !meta && (
        <p className="errors__meta">
          Не обучена — работают только правила. Ручных меток: {status.labels}.
        </p>
      )}
      {meta && (
        <>
          <p className="errors__meta">
            Обучена {meta.trained_at.replace("T", " ").slice(0, 16)} · шаблонов с метками {n(meta.samples)} из{" "}
            {n(meta.templates)} (ручных {meta.manual_labels}
            {meta.clusters ? `, из паттернов ${n(meta.clustered_templates ?? 0)}` : ""}) · паттернов выработано{" "}
            {meta.clusters ?? 0} · порог уверенности {meta.threshold}
            {meta.metrics
              ? ` · точность ${Math.round(meta.metrics.accuracy * 100)}%, F1 ${meta.metrics.f1_macro} на ${meta.metrics.test_size} шаблонах`
              : " · мало данных для отложенной проверки"}
          </p>
          <div className="classes">
            {Object.entries(meta.classes).map(([c, k]) => (
              <span key={c}>
                {c}: {k}
              </span>
            ))}
          </div>
        </>
      )}
      {status?.clusters && (
        <Clusters
          items={status.clusters}
          categories={meta ? Object.keys(meta.classes) : []}
          onChange={onTrained}
        />
      )}
      <p className="hint">
        Учится на всех сообщениях stg за период из фильтра ниже (пусто — за всё время). Метки — правила, ваша
        разметка и паттерны, выработанные кластеризацией нераспознанных сообщений.
      </p>
      {error && <p className="job__error">{error}</p>}
    </div>
  );
}

function TypeTable({
  t,
  descriptions,
}: {
  t: TypeStat;
  descriptions: ErrorStats["descriptions"];
}) {
  return (
    <>
    <h3 className="counts__title">{t.object_type}</h3>
    <dl className="counts" aria-label={`Счётчики: ${t.object_type}`}>
      <div><dt>Записей</dt><dd>{n(t.records)}</dd></div>
      <div><dt>Объектов</dt><dd>{n(t.unique_objects)}</dd></div>
      <div><dt>Сообщений / разных</dt><dd>{n(t.total_messages)} / {n(t.unique_messages)}</dd></div>
      <div><dt>Ошибок / разных</dt><dd>{n(t.errors)} / {n(t.unique_errors)}</dd></div>
      <div title="Сколько раз приходит одно и то же сообщение (по шаблону)">
        <dt>Повтор сообщения</dt><dd>×{t.msg_repeat_avg} · макс ×{n(t.msg_repeat_max)}</dd>
      </div>
      <div title="Сколько раз одна и та же ошибка повторяется у одного объекта">
        <dt>Повтор ошибки у объекта</dt><dd>×{t.err_repeat_avg} · макс ×{n(t.err_repeat_max)}</dd>
      </div>
    </dl>
    <table className="stats">
      <caption>Категории</caption>
      <thead>
        <tr>
          <th>Категория</th>
          <th>Сообщений</th>
          <th>% всех</th>
          <th>Объектов</th>
          <th>% уникальных</th>
          <th>Источник</th>
        </tr>
      </thead>
      <tbody>
        <tr className="stats__total">
          <td>Итого по категориям</td>
          <td>{n(t.error_messages)}</td>
          <td>{t.share_error_messages}%</td>
          <td>{n(t.error_objects)}</td>
          <td>{t.share_error_objects}%</td>
          <td />
        </tr>
        {t.categories.map((c) => (
          <tr key={c.category}>
            <td>
              {c.category}
              {descriptions[c.category] && (
                <span className="stats__desc">{descriptions[c.category].text}</span>
              )}
            </td>
            <td>{n(c.messages)}</td>
            <td>{c.share_messages}%</td>
            <td>{n(c.objects)}</td>
            <td>{c.share_objects}%</td>
            <td>
              <span className={`src src--${c.source}`}>{SOURCE[c.source]}</span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
    </>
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
    <div className="errors__card">
      <h2>Нераспознанные шаблоны</h2>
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

export default function ErrorsTab() {
  const [status, setStatus] = useState<ClassifierStatus | null>(null);
  const [period, setPeriod] = useState({ date_from: "", date_to: "" });
  const [objectType, setObjectType] = useState("");
  const [errorsOnly, setErrorsOnly] = useState(true);
  const [stats, setStats] = useState<ErrorStats | null>(null);
  const [loading, setLoading] = useState(false);
  const [describing, setDescribing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [labeled, setLabeled] = useState(0);

  useEffect(() => {
    call<ClassifierStatus>("/api/errors/model").then(setStatus, (e) => setError(msg(e)));
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setStats(
        await call<ErrorStats>(
          "/api/errors/stats",
          post({
            date_from: period.date_from || null,
            date_to: period.date_to || null,
            object_type: objectType || null,
            errors_only: errorsOnly,
          }),
        ),
      );
    } catch (e) {
      setError(msg(e));
    } finally {
      setLoading(false);
    }
  }, [period, objectType, errorsOnly]);

  async function describe(force: boolean) {
    if (!stats) return;
    const items = stats.overall.categories
      .filter((c) => c.source !== "none" && (force || !stats.descriptions[c.category]))
      .slice(0, 10)
      .map((c) => ({ category: c.category, samples: stats.samples[c.category] ?? [] }));
    if (!items.length) return;
    setDescribing(true);
    setError(null);
    try {
      const r = await call<{ descriptions: ErrorStats["descriptions"] }>(
        "/api/errors/describe",
        post({ items, force }),
      );
      setStats({ ...stats, descriptions: { ...stats.descriptions, ...r.descriptions } });
    } catch (e) {
      setError(msg(e));
    } finally {
      setDescribing(false);
    }
  }

  const missing = stats
    ? stats.overall.categories.filter((c) => c.source !== "none" && !stats.descriptions[c.category]).length
    : 0;
  const categories = status?.meta ? Object.keys(status.meta.classes) : stats?.overall.categories.map((c) => c.category) ?? [];

  return (
    <section className="paper errors">
      <ModelCard
        status={status}
        period={period}
        onTrained={(s) => {
          setStatus(s);
          if (stats) void load();
        }}
      />

      <div className="errors__card">
        <h2>Статистика ошибок по типам объектов</h2>
        <div className="errors__row">
          <label>
            с
            <input
              type="date"
              value={period.date_from}
              onChange={(e) => setPeriod((p) => ({ ...p, date_from: e.target.value }))}
            />
          </label>
          <label>
            по
            <input
              type="date"
              value={period.date_to}
              onChange={(e) => setPeriod((p) => ({ ...p, date_to: e.target.value }))}
            />
          </label>
          <label>
            тип
            <select value={objectType} onChange={(e) => setObjectType(e.target.value)}>
              {OBJECT_TYPES.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          </label>
          <label className="check">
            <input type="checkbox" checked={errorsOnly} onChange={(e) => setErrorsOnly(e.target.checked)} />
            только ошибки
          </label>
          <button type="button" onClick={() => void load()} disabled={loading}>
            {loading ? "Считаю…" : "Показать"}
          </button>
        </div>
        <p className="hint">
          Доли — от всех сообщений типа и от уникальных объектов типа за период. Одно сообщение может попасть в
          несколько категорий.
        </p>
        {error && <p className="job__error">{error}</p>}
        {stats?.truncated && <p className="job__error">Данных очень много — обработана часть.</p>}
        {stats && (
          <>
            <div className="errors__row">
              <button type="button" onClick={() => void describe(false)} disabled={describing || missing === 0}>
                {describing ? "Модель пишет…" : missing ? `Описать моделью (${Math.min(missing, 10)})` : "Всё описано"}
              </button>
              <button type="button" onClick={() => void describe(true)} disabled={describing}>
                Переписать описания
              </button>
            </div>
            {stats.by_type.length > 1 && <TypeTable t={stats.overall} descriptions={stats.descriptions} />}
            {stats.by_type.map((t) => (
              <TypeTable key={t.object_type} t={t} descriptions={stats.descriptions} />
            ))}
            {!stats.by_type.length && <p className="hint">Сообщений за период нет.</p>}
          </>
        )}
      </div>

      {stats && (
        <Unknown
          key={labeled}
          items={stats.unknown_templates}
          categories={categories}
          onLabeled={() => call<ClassifierStatus>("/api/errors/model").then(setStatus, () => {})}
        />
      )}
      {stats && (
        <button type="button" className="settings__toggle" onClick={() => { setLabeled((k) => k + 1); void load(); }}>
          Пересчитать с учётом разметки
        </button>
      )}
    </section>
  );
}
