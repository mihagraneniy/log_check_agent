"use client";

import { useCallback, useState } from "react";
import { OBJECT_TYPES, call, msg, n, post } from "./ErrorsTab";
import type { FlowRow, FlowStats } from "./types";

// Даты в поле <input type="date"> — YYYY-MM-DD
// Местная дата, не UTC: после полуночи по Москве «сегодня» должно быть сегодня
const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const ru = (s: string) => s.split("-").reverse().join(".");

function presets() {
  const today = new Date();
  const back = (days: number) => iso(new Date(today.getTime() - days * 86_400_000));
  const monthStart = iso(new Date(today.getFullYear(), today.getMonth(), 1));
  return [
    { label: "сегодня", from: iso(today), to: iso(today) },
    { label: "вчера", from: back(1), to: back(1) },
    { label: "7 дней", from: back(6), to: iso(today) },
    { label: "с начала месяца", from: monthStart, to: iso(today) },
  ];
}

function Cells({ r }: { r: FlowRow }) {
  const pct = r.objects ? Math.round((r.failed / r.objects) * 100) : 0;
  return (
    <>
      <td>{n(r.objects)}</td>
      <td className="ok">{n(r.ok)}</td>
      <td>{r.fixed ? n(r.fixed) : "—"}</td>
      <td className={r.failed ? "bad" : ""}>
        {n(r.failed)}
        {r.failed > 0 && <span className="flow__pct"> {pct}%</span>}
      </td>
      <td>{r.requests ? n(r.requests) : "—"}</td>
      <td className="muted">{n(r.events)}</td>
    </>
  );
}

const HEAD_CELLS = (
  <>
    <th>Объектов</th>
    <th title="Ошибок не было">✅ Успешно</th>
    <th title="Ошибки были, последняя попытка прошла">🔧 Исправлено</th>
    <th title="Последняя попытка закончилась ошибкой">❌ В ошибке</th>
    <th>Заявок НСИ</th>
    <th>Событий</th>
  </>
);

// Вкладка «Поток»: что и сколько отдано в интеграцию по каждому типу объектов
export default function FlowTab() {
  const [period, setPeriod] = useState(() => ({ date_from: presets()[1].from, date_to: presets()[1].to }));
  const [objectType, setObjectType] = useState("");
  const [byDay, setByDay] = useState(false);
  const [res, setRes] = useState<FlowStats | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setRes(
        await call<FlowStats>(
          "/api/flow",
          post({
            date_from: period.date_from || null,
            date_to: period.date_to || null,
            object_type: objectType || null,
            by: byDay ? "day" : "total",
          }),
        ),
      );
    } catch (e) {
      setError(msg(e));
    } finally {
      setLoading(false);
    }
  }, [period, objectType, byDay]);

  return (
    <section className="paper errors">
      <div className="errors__card">
        <h2>Поток в интеграцию</h2>
        <p className="hint">
          Сколько объектов каждого типа пришло и чем закончилась их обработка. Статус — по последней попытке в
          выбранном периоде.
        </p>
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
        {error && <p className="job__error">{error}</p>}
        {res && !res.by_type.length && <p className="hint">Объектов за период не поступало.</p>}
        {res && res.by_type.length > 0 && (
          <>
            <table className="stats flow">
              <caption>
                Итого {res.filters.date_from ? `с ${ru(res.filters.date_from)}` : ""}
                {res.filters.date_to ? ` по ${ru(res.filters.date_to)}` : ""}
              </caption>
              <thead>
                <tr>
                  <th>Тип</th>
                  {HEAD_CELLS}
                </tr>
              </thead>
              <tbody>
                {res.by_type.length > 1 && (
                  <tr className="stats__total">
                    <td>Всего</td>
                    <Cells r={res.total} />
                  </tr>
                )}
                {res.by_type.map((r) => (
                  <tr key={r.object_type}>
                    <td>{r.object_type}</td>
                    <Cells r={r} />
                  </tr>
                ))}
              </tbody>
            </table>
            {res.days.length > 0 && (
              <table className="stats flow">
                <caption>По дням{res.truncated_days ? " (последние)" : ""}</caption>
                <thead>
                  <tr>
                    <th>День / тип</th>
                    {HEAD_CELLS}
                  </tr>
                </thead>
                <tbody>
                  {res.days.map((d) => [
                    <tr key={d.day} className="stats__total">
                      <td>{ru(d.day)}</td>
                      <Cells r={d.total} />
                    </tr>,
                    ...(d.types.length > 1 || objectType === ""
                      ? d.types.map((r) => (
                          <tr key={`${d.day}-${r.object_type}`}>
                            <td className="flow__sub">{r.object_type}</td>
                            <Cells r={r} />
                          </tr>
                        ))
                      : []),
                  ])}
                </tbody>
              </table>
            )}
          </>
        )}
      </div>
    </section>
  );
}
