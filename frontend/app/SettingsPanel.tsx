"use client";

import { useEffect, useState } from "react";
import type { ProviderId, Settings } from "./types";

async function detail(r: Response): Promise<string> {
  try {
    const body = (await r.json()) as { detail?: string };
    return body.detail ?? `код ${r.status}`;
  } catch {
    return `код ${r.status}`;
  }
}

// Настройки: какой моделью отвечает агент — LiteLLM-прокси или локальная GGUF
export default function SettingsPanel({ onChange }: { onChange?: (s: Settings) => void }) {
  const [open, setOpen] = useState(false);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/settings", { cache: "no-store" })
      .then(async (r) => {
        if (!r.ok) throw new Error(await detail(r));
        const s = (await r.json()) as Settings;
        if (!Array.isArray(s.providers)) throw new Error("API не отдаёт настройки модели");
        setSettings(s);
        onChange?.(s);
      })
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, [onChange]);

  async function choose(id: ProviderId) {
    if (!settings || id === settings.provider) return;
    setSaving(true);
    setError(null);
    try {
      const r = await fetch("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider: id }),
      });
      if (!r.ok) throw new Error(await detail(r));
      const s = (await r.json()) as Settings;
      setSettings(s);
      onChange?.(s);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  }

  const current = settings?.providers.find((p) => p.id === settings.provider);

  return (
    <section className="settings">
      <button
        type="button"
        className="settings__toggle"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        ⚙ Модель: {current ? current.title : "…"}
      </button>
      {open && (
        <div className="paper settings__body" role="radiogroup" aria-label="Модель агента">
          {settings?.providers.map((p) => (
            <label
              key={p.id}
              className={`choice${p.available ? "" : " choice--off"}${
                p.id === settings.provider ? " choice--on" : ""
              }`}
            >
              <input
                type="radio"
                name="provider"
                value={p.id}
                checked={p.id === settings.provider}
                disabled={!p.available || saving}
                onChange={() => void choose(p.id)}
              />
              <span className="choice__text">
                <b>{p.title}</b> <span className="choice__model">{p.model}</span>
                <span className="choice__note">{p.available ? p.note : `недоступна: ${p.reason}`}</span>
              </span>
            </label>
          ))}
          {!settings && !error && <p className="hint">Узнаю, какие модели есть…</p>}
          {error && <p className="job__error">{error}</p>}
          <p className="hint">
            Выбор сохраняется на сервере. Локальная модель при первом вопросе грузится десятки секунд.
          </p>
        </div>
      )}
    </section>
  );
}
