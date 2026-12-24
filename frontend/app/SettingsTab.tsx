"use client";

import { useEffect, useState } from "react";
import ClassifierPanel from "./ClassifierPanel";
import type { ProviderId, Settings } from "./types";

async function detail(r: Response): Promise<string> {
  try {
    const body = (await r.json()) as { detail?: string };
    return body.detail ?? `код ${r.status}`;
  } catch {
    return `код ${r.status}`;
  }
}

// Вкладка «Настройки»: какой моделью агент отвечает на вопросы и пишет описания ошибок
export default function SettingsTab({
  onChange,
  serious,
  onSerious,
  onBusy,
}: {
  onChange?: (s: Settings) => void;
  serious: boolean;
  onSerious: (v: boolean) => void;
  onBusy?: (busy: boolean) => void;
}) {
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

  return (
    <>
    <section className="paper settings">
      <h2>Подача</h2>
      <label className={`choice${serious ? " choice--on" : ""}`}>
        <input type="checkbox" checked={serious} onChange={(e) => onSerious(e.target.checked)} />
        <span className="choice__text">
          <b>Серьёзный режим</b>
          <span className="choice__note">
            Без шуток: обычные названия (raw, stg, «Догрузить», «Спросить») и без галочки про ст. 51.
            Цифры и доклады те же. Выбор хранится в этом браузере.
          </span>
        </span>
      </label>
    </section>
    <section className="paper settings">
      <h2>Модель</h2>
      <p className="hint">Ей агент отвечает на вопросы и пишет описания категорий ошибок.</p>
        <div className="settings__body" role="radiogroup" aria-label="Модель агента">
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
    </section>
    <ClassifierPanel onBusy={onBusy} />
    </>
  );
}
