"use client";

import { useState } from "react";
import type { Freshness, LayerFreshness, LoadJob, LoadStage } from "./types";
import type { Voice } from "./voice";

function ru(iso: string | null | undefined): string {
  if (!iso) return "—";
  const [y, m, d] = iso.slice(0, 10).split("-");
  return d && m && y ? `${d}.${m}.${y}` : iso;
}

// Отставание в днях от сегодня; null — данных нет
function lagDays(max: string | null, today: string): number | null {
  if (!max) return null;
  return Math.round((Date.parse(today) - Date.parse(max)) / 86_400_000);
}

function lagText(lag: number | null): string {
  if (lag === null) return "пусто";
  if (lag <= 0) return "сегодня";
  if (lag === 1) return "вчера";
  return `−${lag} дн.`;
}

function stagePct(s: LoadStage): number {
  if (s.status === "done") return 100;
  return s.total > 0 ? Math.round((s.done / s.total) * 100) : 0;
}

// Компактная плашка слоя: «RAW по 21.12.2026 · вчера»
function Layer({ name, hint, f, today }: { name: string; hint: string; f: LayerFreshness; today: string }) {
  const lag = f.exists ? lagDays(f.max_date, today) : null;
  const level = lag === null ? "bad" : lag <= 1 ? "ok" : lag <= 3 ? "warn" : "bad";
  return (
    <span className={`layer layer--${level}`} title={`${hint}${f.exists ? `; данные с ${ru(f.min_date)}` : ""}`}>
      <span className="layer__name">{name}</span>
      <span className="layer__date">{f.exists ? `по ${ru(f.max_date)}` : "нет таблицы"}</span>
      <span className="layer__lag">{lagText(lag)}</span>
    </span>
  );
}

function Bar({ s, title }: { s: LoadStage; title: string }) {
  const pct = stagePct(s);
  return (
    <div className={`bar bar--${s.status}`}>
      <div className="bar__head">
        <span>{title}</span>
        <span className="bar__count">
          {s.total > 0 ? `${s.done} / ${s.total}` : s.status === "done" ? "нечего делать" : "…"}
        </span>
      </div>
      <div className="bar__track" role="progressbar" aria-label={title} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
        <div className="bar__fill" style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

// Одна строка о догрузке: общий прогресс + текущий этап; этапы — по «подробнее»
function JobStrip({ job, v, onClose }: { job: LoadJob; v: Voice; onClose: () => void }) {
  const [open, setOpen] = useState(false);
  const running = job.status === "running";
  const total = Math.round(job.stages.reduce((a, s) => a + stagePct(s), 0) / Math.max(job.stages.length, 1));
  const current = job.stages.find((s) => s.status === "running" || s.status === "error");
  const noFiles = job.days.filter((d) => d.status === "no_files").map((d) => ru(d.day));
  const period = job.date_from ? `${ru(job.date_from)} — ${ru(job.date_to)}` : "";

  let text: string;
  if (running) {
    text = `${v.jobRunning} ${period}: ${current ? v.stage(current).toLowerCase() : "готовлюсь"}`;
    if (current && current.total > 0) text += ` ${current.done}/${current.total}`;
  } else if (job.status === "done") {
    text = v.jobDone(job);
  } else {
    text = v.jobError(current ? v.stage(current) : null, job.error ?? "причина неизвестна");
  }

  return (
    <div className={`jobstrip jobstrip--${job.status}`} role="status">
      <div className="jobstrip__row">
        <span className="jobstrip__icon" aria-hidden>
          {running ? "⏳" : job.status === "done" ? "✅" : "❌"}
        </span>
        <span className="jobstrip__text">{text}</span>
        {running && <span className="jobstrip__pct">{total}%</span>}
        <button type="button" className="link" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
          {open ? "свернуть" : "подробнее"}
        </button>
        {!running && (
          <button type="button" className="link" onClick={onClose} aria-label="Скрыть">
            ✕
          </button>
        )}
      </div>
      {running && (
        <div className="bar__track bar__track--thin" role="progressbar" aria-label="Догрузка" aria-valuemin={0} aria-valuemax={100} aria-valuenow={total}>
          <div className="bar__fill bar__fill--running" style={{ width: `${total}%` }} />
        </div>
      )}
      {open && (
        <div className="jobstrip__details">
          {job.stg_from && (
            <p className="job__msg">
              {v.raw}: {period}, {v.stg} пересобирается с {ru(job.stg_from)}
            </p>
          )}
          {job.stages.map((s) => (
            <Bar key={s.key} s={s} title={v.stage(s)} />
          ))}
        </div>
      )}
      {!running && noFiles.length > 0 && <p className="job__msg">{v.noFiles}: {noFiles.join(", ")}</p>}
    </div>
  );
}

export default function Warehouse({
  freshness,
  error,
  job,
  starting,
  onLoad,
  v,
}: {
  v: Voice;
  freshness: Freshness | null;
  error: string | null;
  job: LoadJob | null;
  starting: boolean;
  onLoad: () => void;
}) {
  // Закрытую плашку итога не показываем, пока не начнётся новая догрузка
  const [hidden, setHidden] = useState<string | null>(null);
  const running = job?.status === "running";
  // stg отстал больше чем на день (или пуст) — кнопка зовёт догрузить
  const stgLag = freshness ? lagDays(freshness.stg.max_date, freshness.today) : 0;
  const stale = stgLag === null || stgLag > 1;
  return (
    <div className="dwh" aria-label="Актуальность локального DWH">
      <div className="dwh__row">
        <span className="dwh__title hand">{v.dwh}</span>
        {error && <span className="job__error">{error}</span>}
        {!freshness && !error && <span className="hint">{v.checkingDates}</span>}
        {freshness && (
          <>
            <Layer name={v.raw} hint={v.rawTitle} f={freshness.raw} today={freshness.today} />
            <Layer name={v.stg} hint={v.stgTitle} f={freshness.stg} today={freshness.today} />
          </>
        )}
        <button
          type="button"
          className={`dwh__load ${stale && !running ? "dwh__load--urgent" : ""}`}
          onClick={onLoad}
          disabled={running || starting || !freshness}
          title={v.loadTitle}
        >
          {running ? v.loading : starting ? v.starting : v.load}
        </button>
      </div>
      {job && job.started_at !== hidden && <JobStrip job={job} v={v} onClose={() => setHidden(job.started_at)} />}
    </div>
  );
}
