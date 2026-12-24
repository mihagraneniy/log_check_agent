"use client";

import { useCallback, useState } from "react";
import { OBJECT_TYPES, SOURCE, call, dur, msg, n, pct, post, presets, ru } from "./lib";
import type { ErrorStats, FlowRow, FlowStats, TypeStat } from "./types";

// Вкладка «Сводка»: один фильтр — и поток в интеграцию, и нарушения по категориям.

function Kpi({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: "ok" | "bad" }) {
  return (
    <div className={`kpi${tone ? ` kpi--${tone}` : ""}`}>
      <div className="kpi__value">{value}</div>
      <div className="kpi__label">{label}</div>
      {note && <div className="kpi__note">{note}</div>}
    </div>
  );
}

function FlowKpis({ t }: { t: FlowRow }) {
  const passed = t.ok + t.fixed;
  return (
    <div className="kpis">
      <Kpi label="объектов пришло" value={n(t.objects)} note={`записей в логе ${n(t.events)}`} />
      <Kpi label="прошли" value={`${pct(passed, t.objects)}%`} note={`${n(passed)} об., после исправления ${n(t.fixed)}`} tone="ok" />
      <Kpi label="застряли" value={n(t.failed)} note={`${pct(t.failed, t.objects)}% — последняя попытка с ошибкой`} tone={t.failed ? "bad" : undefined} />
      <Kpi label="с первой попытки" value={t.first_try_pct == null ? "—" : `${t.first_try_pct}%`} note={`повторов до ×${n(t.max_attempts)}, в среднем ×${t.avg_attempts}`} />
      <Kpi
        label="исправляют за"
        value={dur(t.fix_avg_h)}
        note={t.fix_avg_h === null ? "исправленных нет" : `медиана ${dur(t.fix_median_h)}, максимум ${dur(t.fix_max_h)}`}
      />
    </div>
  );
}

function FlowRowCells({ r }: { r: FlowRow }) {
  const failedPct = pct(r.failed, r.objects);
  return (
    <>
      <td className="num">{n(r.objects)}</td>
      <td className="num ok">{n(r.ok)}</td>
      <td className="num">{r.fixed ? n(r.fixed) : "—"}</td>
      <td className={`num${r.failed ? " bad" : ""}`}>
        {n(r.failed)}
        {r.failed > 0 && <span className="muted"> · {failedPct}%</span>}
      </td>
      <td className="num">{r.first_try_pct == null ? "—" : `${r.first_try_pct}%`}</td>
      <td className="num" title={`в среднем ×${r.avg_attempts}`}>
        ×{n(r.max_attempts)}
      </td>
      <td className="num" title={r.fix_avg_h === null ? "" : `медиана ${dur(r.fix_median_h)}, максимум ${dur(r.fix_max_h)}`}>
        {dur(r.fix_avg_h)}
      </td>
      <td className="num muted" title="событий в логе (уникальных объектов) · ошибок (объектов) · заявок НСИ (объектов)">
        {n(r.events)} · {n(r.errors)} ({n(r.error_objects)}) · {n(r.request_events)} ({n(r.requests)})
      </td>
    </>
  );
}

const FLOW_HEAD = (
  <>
    <th className="num">Пришло</th>
    <th className="num" title="Ошибок не было">✅ С 1-й</th>
    <th className="num" title="Ошибки были, последняя попытка прошла">🔧 Испр.</th>
    <th className="num" title="Последняя попытка закончилась ошибкой">❌ Застряли</th>
    <th className="num" title="Доля объектов без единой ошибки">С 1-й попытки</th>
    <th className="num" title="Сколько раз отправляли один объект — максимум">Повторов, макс</th>
    <th className="num" title="От первой ошибки до первого успеха после последней ошибки — в среднем">Исправление</th>
    <th className="num" title="событий · ошибок (объектов) · заявок НСИ (объектов)">Записей · ошибок · заявок</th>
  </>
);

function FlowTables({ res, objectType }: { res: FlowStats; objectType: string }) {
  return (
    <>
      <table className="stats flow">
        <thead>
          <tr>
            <th>Тип объекта</th>
            {FLOW_HEAD}
          </tr>
        </thead>
        <tbody>
          {res.by_type.map((r) => (
            <tr key={r.object_type}>
              <td>{r.object_type}</td>
              <FlowRowCells r={r} />
            </tr>
          ))}
          {res.by_type.length > 1 && (
            <tr className="stats__total">
              <td>Всего</td>
              <FlowRowCells r={res.total} />
            </tr>
          )}
        </tbody>
      </table>
      {res.days.length > 0 && (
        <table className="stats flow">
          <caption>По дням{res.truncated_days ? " (последние)" : ""}</caption>
          <thead>
            <tr>
              <th>День / тип</th>
              {FLOW_HEAD}
            </tr>
          </thead>
          <tbody>
            {res.days.map((d) => [
              <tr key={d.day} className="stats__total">
                <td>{ru(d.day)}</td>
                <FlowRowCells r={d.total} />
              </tr>,
              ...(d.types.length > 1 || objectType === ""
                ? d.types.map((r) => (
                    <tr key={`${d.day}-${r.object_type}`}>
                      <td className="flow__sub">{r.object_type}</td>
                      <FlowRowCells r={r} />
                    </tr>
                  ))
                : []),
            ])}
          </tbody>
        </table>
      )}
    </>
  );
}

const TOP = 12;

function Violations({ stats, onDescribe, describing }: { stats: ErrorStats; onDescribe: (force: boolean) => void; describing: boolean }) {
  const [scope, setScope] = useState("");
  const [all, setAll] = useState(false);
  const t: TypeStat = stats.by_type.find((x) => x.object_type === scope) ?? stats.overall;
  const cats = [...t.categories].sort((a, b) => b.objects - a.objects || b.messages - a.messages);
  const shown = all ? cats : cats.slice(0, TOP);
  const maxObjects = Math.max(...cats.map((c) => c.objects), 1);
  const missing = stats.overall.categories.filter((c) => c.source !== "none" && !stats.descriptions[c.category]).length;

  return (
    <>
      {stats.by_type.length > 1 && (
        <div className="errors__row" role="tablist" aria-label="Тип объекта">
          {[{ object_type: "", label: "все типы" }, ...stats.by_type.map((x) => ({ object_type: x.object_type, label: x.object_type }))].map(
            (x) => (
              <button
                key={x.object_type || "all"}
                type="button"
                className={`chip ${scope === x.object_type ? "chip--on" : ""}`}
                onClick={() => setScope(x.object_type)}
              >
                {x.label}
              </button>
            ),
          )}
        </div>
      )}
      <p className="violations__sum">
        Ошибки у <b>{n(t.error_objects)}</b> из {n(t.unique_objects)} объектов ({t.share_error_objects}%). Сообщений об
        ошибках {n(t.errors)}, разных — {n(t.unique_errors)}. Одна ошибка у одного объекта повторяется в среднем ×
        {t.err_repeat_avg}, максимум ×{n(t.err_repeat_max)}; одно и то же сообщение приходит до ×{n(t.msg_repeat_max)}.
      </p>
      {!cats.length ? (
        <p className="hint">Ошибок за период нет.</p>
      ) : (
        <table className="stats violations">
          <thead>
            <tr>
              <th className="num">№</th>
              <th>Что не так</th>
              <th title="Уникальных объектов с этой ошибкой и их доля от всех объектов">Объектов</th>
              <th className="num" title="Сообщений с этой ошибкой и доля от всех сообщений">Сообщений</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((c, i) => (
              <tr key={c.category}>
                <td className="num muted">{i + 1}</td>
                <td>
                  {c.category}
                  <span className={`src src--${c.source}`} title="Откуда категория">
                    {SOURCE[c.source]}
                  </span>
                  {stats.descriptions[c.category] && <span className="stats__desc">{stats.descriptions[c.category].text}</span>}
                </td>
                <td className="violations__bar">
                  <span className="vbar">
                    <span className="vbar__track">
                      <span className="vbar__fill" style={{ width: `${Math.max((c.objects / maxObjects) * 100, 3)}%` }} />
                    </span>
                    <span className="vbar__label">
                      {n(c.objects)} <span className="muted">· {c.share_objects}%</span>
                    </span>
                  </span>
                </td>
                <td className="num">
                  {n(c.messages)} <span className="muted">· {c.share_messages}%</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="errors__row">
        {cats.length > TOP && (
          <button type="button" className="linkish" onClick={() => setAll((v) => !v)}>
            {all ? "свернуть" : `показать все (${cats.length})`}
          </button>
        )}
        <button type="button" onClick={() => onDescribe(false)} disabled={describing || missing === 0}>
          {describing ? "Модель пишет…" : missing ? `Пояснить моделью (${Math.min(missing, 10)})` : "Всё пояснено"}
        </button>
        <button type="button" className="linkish" onClick={() => onDescribe(true)} disabled={describing}>
          переписать пояснения
        </button>
      </div>
      <p className="hint">
        Одна ошибка может попасть в несколько категорий, поэтому доли не складываются в 100%.
        {stats.unknown_templates.length > 0 &&
          ` Нераспознанных шаблонов: ${stats.unknown_templates.length} — разметить их можно в «Настройках», раздел «Классификатор ошибок».`}
      </p>
    </>
  );
}

export default function StatsTab() {
  const [period, setPeriod] = useState(() => ({ date_from: presets()[1].from, date_to: presets()[1].to }));
  const [objectType, setObjectType] = useState("");
  const [byDay, setByDay] = useState(false);
  const [flow, setFlow] = useState<FlowStats | null>(null);
  const [stats, setStats] = useState<ErrorStats | null>(null);
  const [loading, setLoading] = useState(false);
  const [describing, setDescribing] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);

  const load = useCallback(async () => {
    setLoading(true);
    setErrors([]);
    const filters = {
      date_from: period.date_from || null,
      date_to: period.date_to || null,
      object_type: objectType || null,
    };
    const [f, s] = await Promise.allSettled([
      call<FlowStats>("/api/flow", post({ ...filters, by: byDay ? "day" : "total" })),
      call<ErrorStats>("/api/errors/stats", post({ ...filters, errors_only: true })),
    ]);
    const errs: string[] = [];
    if (f.status === "fulfilled") setFlow(f.value);
    else errs.push(`Поток: ${msg(f.reason)}`);
    if (s.status === "fulfilled") setStats(s.value);
    else errs.push(`Нарушения: ${msg(s.reason)}`);
    setErrors(errs);
    setLoading(false);
  }, [period, objectType, byDay]);

  async function describe(force: boolean) {
    if (!stats) return;
    const items = stats.overall.categories
      .filter((c) => c.source !== "none" && (force || !stats.descriptions[c.category]))
      .slice(0, 10)
      .map((c) => ({ category: c.category, samples: stats.samples[c.category] ?? [] }));
    if (!items.length) return;
    setDescribing(true);
    try {
      const r = await call<{ descriptions: ErrorStats["descriptions"] }>("/api/errors/describe", post({ items, force }));
      setStats({ ...stats, descriptions: { ...stats.descriptions, ...r.descriptions } });
    } catch (e) {
      setErrors([msg(e)]);
    } finally {
      setDescribing(false);
    }
  }

  const period_ =
    flow?.filters.date_from && flow.filters.date_from === flow.filters.date_to
      ? `за ${ru(flow.filters.date_from)}`
      : flow
        ? `${flow.filters.date_from ? `с ${ru(flow.filters.date_from)}` : ""}${flow.filters.date_to ? ` по ${ru(flow.filters.date_to)}` : ""}`
        : "";

  return (
    <section className="paper errors">
      <div className="errors__card filters">
        <div className="errors__row">
          {presets().map((p) => (
            <button
              key={p.label}
              type="button"
              className={`chip ${period.date_from === p.from && period.date_to === p.to ? "chip--on" : ""}`}
              onClick={() => setPeriod({ date_from: p.from, date_to: p.to })}
            >
              {p.label}
            </button>
          ))}
        </div>
        <div className="errors__row">
          <label>
            с
            <input type="date" value={period.date_from} onChange={(e) => setPeriod((p) => ({ ...p, date_from: e.target.value }))} />
          </label>
          <label>
            по
            <input type="date" value={period.date_to} onChange={(e) => setPeriod((p) => ({ ...p, date_to: e.target.value }))} />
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
            <input type="checkbox" checked={byDay} onChange={(e) => setByDay(e.target.checked)} />
            по дням
          </label>
          <button type="button" onClick={() => void load()} disabled={loading}>
            {loading ? "Считаю…" : "Показать"}
          </button>
        </div>
        {errors.map((e) => (
          <p key={e} className="job__error">
            {e}
          </p>
        ))}
      </div>

      {flow && (
        <div className="errors__card">
          <h2>Поток в интеграцию {period_}</h2>
          {!flow.by_type.length ? (
            <p className="hint">Объектов за период не поступало.</p>
          ) : (
            <>
              <FlowKpis t={flow.total} />
              <FlowTables res={flow} objectType={objectType} />
              <p className="hint">Статус — по последней попытке в периоде. Наведите на заголовок колонки — пояснение.</p>
            </>
          )}
        </div>
      )}

      {stats && (
        <div className="errors__card">
          <h2>Нарушения по категориям</h2>
          {stats.truncated && <p className="job__error">Данных очень много — обработана часть.</p>}
          <Violations stats={stats} onDescribe={(f) => void describe(f)} describing={describing} />
        </div>
      )}

      {!flow && !stats && !loading && <p className="hint">Выберите период и нажмите «Показать».</p>}
    </section>
  );
}
