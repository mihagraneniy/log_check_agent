"use client";

import type { Freshness, LayerFreshness, LoadJob, LoadStage } from "./types";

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
  return `отстаёт на ${lag} дн.`;
}

function Layer({ name, f, today }: { name: string; f: LayerFreshness; today: string }) {
  const lag = f.exists ? lagDays(f.max_date, today) : null;
  const level = lag === null ? "bad" : lag <= 1 ? "ok" : lag <= 3 ? "warn" : "bad";
  return (
    <div className={`layer layer--${level}`}>
      <span className="layer__name">{name}</span>
      <span className="layer__date">{f.exists ? `по ${ru(f.max_date)}` : "таблицы нет"}</span>
      <span className="layer__lag">{lagText(lag)}</span>
    </div>
  );
}

function Bar({ s }: { s: LoadStage }) {
  const pct = s.total > 0 ? Math.round((s.done / s.total) * 100) : s.status === "done" ? 100 : 0;
  return (
    <div className={`bar bar--${s.status}`}>
      <div className="bar__head">
        <span>{s.title}</span>
        <span className="bar__count">
          {s.total > 0 ? `${s.done} / ${s.total}` : s.status === "done" ? "нечего делать" : "…"}
        </span>
      </div>
      <div
        className="bar__track"
        role="progressbar"
        aria-label={s.title}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
      >
        <div className="bar__fill" style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

function Job({ job }: { job: LoadJob }) {
  const title =
    job.status === "running" ? "Идёт догрузка" : job.status === "done" ? "Догрузка завершена" : "Догрузка прервана";
  const period = job.date_from ? `raw: ${ru(job.date_from)} — ${ru(job.date_to)}, stg с ${ru(job.stg_from)}` : "";
  const noFiles = job.days.filter((d) => d.status === "no_files").map((d) => ru(d.day));
  return (
    <div className="job">
      <div className="job__title hand">
        {title}
        {period && <span className="job__period"> · {period}</span>}
      </div>
      {job.stages.map((s) => (
        <Bar key={s.key} s={s} />
      ))}
      {job.status === "error" && job.error && <p className="job__error">{job.error}</p>}
      {job.status === "done" && job.message && <p className="job__msg">{job.message}</p>}
      {job.status !== "running" && noFiles.length > 0 && (
        <p className="job__msg">Нет файлов на шаре: {noFiles.join(", ")}</p>
      )}
    </div>
  );
}

export default function Warehouse({
  freshness,
  error,
  job,
  starting,
  onLoad,
}: {
  freshness: Freshness | null;
  error: string | null;
  job: LoadJob | null;
  starting: boolean;
  onLoad: () => void;
}) {
  const running = job?.status === "running";
  return (
    <section className="paper warehouse" aria-label="Актуальность локального DWH">
      <div className="warehouse__head">
        <span className="hand warehouse__title">Актуальность DWH</span>
        <button type="button" onClick={onLoad} disabled={running || starting || !freshness}>
          {running ? "Догружаю…" : "Догрузить"}
        </button>
      </div>
      {error && <p className="job__error">{error}</p>}
      {!freshness && !error && <p className="hint">Сверяю даты…</p>}
      {freshness && (
        <div className="layers">
          <Layer name="raw" f={freshness.raw} today={freshness.today} />
          <Layer name="stg" f={freshness.stg} today={freshness.today} />
        </div>
      )}
      {job && <Job job={job} />}
    </section>
  );
}
