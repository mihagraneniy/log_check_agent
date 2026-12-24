// Общие помощники вкладок: запросы к API, числа, даты, сроки
import type { CategoryStat } from "./types";

export const OBJECT_TYPES = [
  { value: "", label: "все типы" },
  { value: "Сделк", label: "сделки" },
  { value: "Контрагент", label: "контрагенты" },
  { value: "Физическ", label: "физлица" },
  { value: "Юридическ", label: "юрлица" },
];

export const SOURCE: Record<CategoryStat["source"], string> = {
  rules: "правила",
  label: "разметка",
  cluster: "паттерн",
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

export const n = (x: number | null | undefined) => (x === null || x === undefined ? "—" : x.toLocaleString("ru-RU"));
export const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));
export const pct = (part: number, whole: number) => (whole ? Math.round((part / whole) * 100) : 0);

// Местная дата, не UTC: после полуночи по Москве «сегодня» должно быть сегодня
export const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
export const ru = (s: string) => s.split("-").reverse().join(".");

export function presets() {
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

// 5.2 -> «5,2 ч», 0.3 -> «18 мин», 50 -> «2,1 сут»
export function dur(h: number | null | undefined) {
  if (h === null || h === undefined) return "—";
  if (h < 1) return `${Math.max(Math.round(h * 60), 1)} мин`;
  if (h < 48) return `${h >= 10 ? Math.round(h) : h.toFixed(1).replace(".", ",")} ч`;
  return `${(h / 24).toFixed(1).replace(".", ",")} сут`;
}
