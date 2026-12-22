"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Major, { type Mood } from "./Major";
import type { AskResponse, Freshness, LoadJob } from "./types";
import SettingsTab from "./SettingsTab";
import Warehouse from "./Warehouse";
import ErrorsTab from "./ErrorsTab";

const POLL_MS = 1500;

// Номер «дела» стабилен для одного и того же вопроса
function caseNumber(text: string): string {
  let h = 7;
  for (const ch of text) h = (h * 31 + ch.charCodeAt(0)) % 99991;
  return String(h).padStart(5, "0");
}

// Частые вопросы — одним щелчком
const EXAMPLES = [
  "Обстановка за вчера",
  "Самые частые ошибки за последние 7 дней",
  "Статистика ошибок по типам за прошлый месяц",
  "Сколько заявок создано по контрагентам за сегодня",
];

const TOOL_NAMES: Record<string, string> = {
  get_status_overview: "сводка статусов",
  get_top_errors: "топ ошибок",
  get_crm_errors: "записи с ошибками",
  classify_log_errors: "лог НСИ",
  get_object_details: "пайплайн объекта",
  get_error_stats: "статистика ошибок",
};

export default function Home() {
  const [question, setQuestion] = useState("");
  const [diagnostic, setDiagnostic] = useState(false);
  const [result, setResult] = useState<AskResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [tab, setTab] = useState<"ask" | "errors" | "settings">("ask");
  const [copied, setCopied] = useState(false);
  const answerRef = useRef<HTMLElement>(null);
  const formRef = useRef<HTMLFormElement>(null);

  // Новый ответ — сразу в поле зрения
  useEffect(() => {
    if (result || error) answerRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [result, error]);

  // ——— актуальность DWH и догрузка ———
  const [freshness, setFreshness] = useState<Freshness | null>(null);
  const [freshError, setFreshError] = useState<string | null>(null);
  const [job, setJob] = useState<LoadJob | null>(null);
  const [starting, setStarting] = useState(false);

  const loadFreshness = useCallback(async () => {
    try {
      const r = await fetch("/api/freshness", { cache: "no-store" });
      if (!r.ok) throw new Error(r.status === 503 ? "хранилище недоступно" : `код ${r.status}`);
      const f = (await r.json()) as Freshness;
      setFreshness(f);
      setJob(f.job);
      setFreshError(null);
    } catch (err) {
      setFreshError(`Не удалось сверить даты: ${err instanceof Error ? err.message : String(err)}`);
    }
  }, []);

  // При открытии — сразу актуальность
  useEffect(() => {
    void loadFreshness();
  }, [loadFreshness]);

  // Пока идёт догрузка — опрашиваем статус; по окончании перечитываем даты
  const running = job?.status === "running";
  useEffect(() => {
    if (!running) return;
    const t = setInterval(async () => {
      try {
        const r = await fetch("/api/load", { cache: "no-store" });
        const j = ((await r.json()) as { job: LoadJob | null }).job;
        setJob(j);
        if (j?.status !== "running") void loadFreshness();
      } catch {
        /* временная потеря связи — попробуем на следующем тике */
      }
    }, POLL_MS);
    return () => clearInterval(t);
  }, [running, loadFreshness]);

  async function startLoad() {
    setStarting(true);
    try {
      const r = await fetch("/api/load", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      if (r.status === 409) {
        await loadFreshness();
        return;
      }
      setJob(((await r.json()) as { job: LoadJob | null }).job);
    } catch (err) {
      setFreshError(`Догрузка не запущена: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setStarting(false);
    }
  }

  // Любая поломка — связь со штабом, хранилище, догрузка — майор в ярости
  const broken = Boolean(error || freshError || job?.status === "error");
  const mood: Mood = loading
    ? "thinking"
    : broken
      ? "error"
      : result
        ? result.grounded
          ? "found"
          : "shrug"
        : "idle";

  async function ask(e?: React.FormEvent, text?: string) {
    e?.preventDefault();
    const q = (text ?? question).trim();
    if (!q || loading) return;
    if (text) setQuestion(text);
    setLoading(true);
    setError(null);
    setCopied(false);
    try {
      const r = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: q, diagnostic }),
      });
      if (!r.ok) {
        const body = (await r.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail ?? `штаб ответил кодом ${r.status}`);
      }
      const res = (await r.json()) as AskResponse;
      setResult(res);
      if (res.load_started) void loadFreshness(); // покажет прогресс догрузки
    } catch (err) {
      setResult(null);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  return (
    <main>
      <header className="topbar">
        <div className="topbar__portrait">
          <Major mood={mood} />
        </div>
        <div className="topbar__main">
          <div className="topbar__title">
            <h1>Товарищ Майор</h1>
            <span className="topbar__motto hand">Чего нет в хранилище — того не было.</span>
          </div>
          <Warehouse freshness={freshness} error={freshError} job={job} starting={starting} onLoad={startLoad} />
        </div>
      </header>

      <nav className="tabs">
        <button type="button" className={`tabs__tab ${tab === "ask" ? "tabs__tab--active" : ""}`} onClick={() => setTab("ask")}>
          Вопрос
        </button>
        <button type="button" className={`tabs__tab ${tab === "errors" ? "tabs__tab--active" : ""}`} onClick={() => setTab("errors")}>
          Ошибки
        </button>
        <button type="button" className={`tabs__tab ${tab === "settings" ? "tabs__tab--active" : ""}`} onClick={() => setTab("settings")}>
          Настройки
        </button>
      </nav>

      {tab === "errors" && <ErrorsTab />}
      {tab === "settings" && <SettingsTab />}

      {tab === "ask" && (<>
      <form ref={formRef} className="paper statement" onSubmit={ask}>
        <label htmlFor="q" className="hand">
          Изложите суть вопроса, гражданин:
        </label>
        <textarea
          id="q"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Например: статистика ошибок по типам за сентябрь 2026"
          rows={3}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) e.currentTarget.form?.requestSubmit();
          }}
        />
        <div className="examples" aria-label="Частые вопросы">
          {EXAMPLES.map((ex) => (
            <button key={ex} type="button" className="chip" disabled={loading} onClick={() => void ask(undefined, ex)}>
              {ex}
            </button>
          ))}
        </div>
        <div className="statement__footer">
          <label className="check">
            <input
              type="checkbox"
              checked={diagnostic}
              onChange={(e) => setDiagnostic(e.target.checked)}
            />
            подробная диагностика объекта
          </label>
          <span className="hint">Ctrl+Enter — доложить без промедления</span>
          <button type="submit" disabled={loading || !question.trim()}>
            {loading ? "Поднимаю логи…" : "Доложить"}
          </button>
        </div>
      </form>

      <section ref={answerRef} className="answer" aria-live="polite">
      {loading && <p className="status hand">Товарищ майор поднимает логи…</p>}

      {error && !loading && (
        <p className="paper status status--error">
          <b>Связь со штабом потеряна:</b> {error}
        </p>
      )}

      {result && !loading && (
        <article className="folder">
          <div className="folder__tab hand">Дело № {caseNumber(result.question)}</div>
          <div className="folder__body">
            <span className={`stamp ${result.grounded ? "stamp--ok" : "stamp--no"}`}>
              {result.grounded ? "Из хранилища" : "В деле не значится"}
            </span>
            <p className="folder__question">«{result.question}»</p>
            {result.notice && <p className="folder__notice">⚠️ {result.notice}</p>}
            <div className="folder__answer">
              <pre className="report">{result.answer}</pre>
            </div>
            <div className="folder__actions">
              <button
                type="button"
                className="link"
                onClick={() => {
                  void navigator.clipboard?.writeText(result.answer).then(() => setCopied(true));
                }}
              >
                {copied ? "скопировано" : "скопировать доклад"}
              </button>
              <button
                type="button"
                className="link"
                onClick={() => {
                  formRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
                  formRef.current?.querySelector("textarea")?.focus();
                }}
              >
                новый вопрос ↑
              </button>
            </div>
            <p className="folder__tools">
              {result.tools.length > 0 &&
                `Поднято: ${result.tools.map((t) => TOOL_NAMES[t] ?? t).join(", ")} · `}
              Модель: {result.provider === "local" ? "локальная" : "LiteLLM"} ({result.model})
            </p>
          </div>
        </article>
      )}
      </section>
      </>)}

      <footer className="hand">Все вопросы фиксируются. Данные — из локального DWH.</footer>
    </main>
  );
}
