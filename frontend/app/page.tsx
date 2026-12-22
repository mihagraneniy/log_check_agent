"use client";

import { useState } from "react";
import Major, { type Mood } from "./Major";
import type { AskResponse } from "./types";

// Номер «дела» стабилен для одного и того же вопроса
function caseNumber(text: string): string {
  let h = 7;
  for (const ch of text) h = (h * 31 + ch.charCodeAt(0)) % 99991;
  return String(h).padStart(5, "0");
}

const TOOL_NAMES: Record<string, string> = {
  get_status_overview: "сводка статусов",
  get_top_errors: "топ ошибок",
  get_crm_errors: "записи с ошибками",
  classify_log_errors: "лог НСИ",
  get_object_details: "пайплайн объекта",
};

export default function Home() {
  const [question, setQuestion] = useState("");
  const [diagnostic, setDiagnostic] = useState(false);
  const [result, setResult] = useState<AskResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const mood: Mood = loading
    ? "thinking"
    : error
      ? "shrug"
      : result
        ? result.grounded
          ? "found"
          : "shrug"
        : "idle";

  async function ask(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const r = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, diagnostic }),
      });
      if (!r.ok) throw new Error(`штаб ответил кодом ${r.status}`);
      setResult((await r.json()) as AskResponse);
    } catch (err) {
      setResult(null);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  return (
    <main>
      <header className="hero">
        <div className="hero__portrait">
          <Major mood={mood} />
        </div>
        <div className="hero__text">
          <h1>Товарищ Майор</h1>
          <p className="hero__motto">
            Проверяет логи CRM.
            <br />
            Чего нет в хранилище — того не было.
          </p>
        </div>
      </header>

      <form className="paper statement" onSubmit={ask}>
        <label htmlFor="q" className="hand">
          Изложите суть вопроса, гражданин:
        </label>
        <textarea
          id="q"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Например: ошибки по контрагентам за сентябрь 2026"
          rows={3}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) e.currentTarget.form?.requestSubmit();
          }}
        />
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

      {loading && <p className="status hand">Товарищ майор поднимает логи…</p>}

      {error && (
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
            <div className="folder__answer">
              <pre className="report">{result.answer}</pre>
            </div>
            {result.tools.length > 0 && (
              <p className="folder__tools">
                Поднято: {result.tools.map((t) => TOOL_NAMES[t] ?? t).join(", ")}
              </p>
            )}
          </div>
        </article>
      )}

      <footer className="hand">Все вопросы фиксируются. Данные — из локального DWH.</footer>
    </main>
  );
}
