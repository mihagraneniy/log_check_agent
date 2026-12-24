// Два голоса интерфейса: шуточный (по умолчанию) и «Серьёзный режим» из настроек.
// Цифры и смысл одинаковые — меняются только слова.
import { useCallback, useEffect, useState } from "react";
import type { LoadJob, LoadStage } from "./types";

export type Voice = {
  dwh: string;
  raw: string;
  stg: string;
  rawTitle: string;
  stgTitle: string;
  load: string;
  loading: string;
  starting: string;
  loadTitle: string;
  checkingDates: string;
  stage: (s: LoadStage) => string;
  jobRunning: string;
  jobDone: (job: LoadJob) => string;
  jobError: (stageTitle: string | null, error: string) => string;
  noFiles: string;
  tabs: [string, string, string, string];
  askLabel: string;
  ask: string;
  asking: string;
  hint: string;
  thinking: string;
  lostConnection: string;
  stampOk: string;
  stampNo: string;
  caseNo: string;
  motto: string;
  footer: string;
  oath: string | null; // галочка, без которой не отправить вопрос
};

const PLAYFUL_STAGES: Record<LoadStage["key"], string> = {
  discover: "Опера прочёсывают шару",
  read: "Изучаем протоколы",
  raw: "Принимаем материалы",
  stg: "Подшиваем в картотеку",
};

function loadedDays(job: LoadJob) {
  return job.days.filter((d) => d.status === "loaded").length;
}

function lostTail(job: LoadJob, playful: boolean) {
  const lost = job.lost_rows ?? 0;
  if (!lost) return "";
  return playful
    ? ` ⚠️ ${lost} строк протоколов не разобрать — в дело не пошли.`
    : ` ⚠️ Не разобрано строк CSV: ${lost} — в отчёты они не попали.`;
}

export const PLAYFUL: Voice = {
  dwh: "Сводка по делам:",
  raw: "материалы у оперов",
  stg: "картотека",
  rawTitle: "raw — что опера привезли с шары",
  stgTitle: "stg — картотека, по ней майор и отвечает",
  load: "Затребовать материалы",
  loading: "Ждём материалы…",
  starting: "Вызываю оперов…",
  loadTitle: "Опера привезут протоколы с шары с крайней даты по сегодня, а мы подошьём их в картотеку",
  checkingDates: "сверяю картотеку…",
  stage: (s) => PLAYFUL_STAGES[s.key] ?? s.title,
  jobRunning: "Ждём материалы",
  jobDone: (job) =>
    `Материалы подшиты в картотеку: дней — ${loadedDays(job)} из ${job.days.length}.` + lostTail(job, true),
  jobError: (st, e) => `Опера не довезли материалы${st ? ` (застряли на этапе «${st}»)` : ""}: ${e}`,
  noFiles: "Опера вернулись ни с чем за",
  tabs: ["Допрос", "Оборот", "Нарушения", "Настройки"],
  askLabel: "Изложите суть вопроса, гражданин:",
  ask: "Доложить",
  asking: "Поднимаю логи…",
  hint: "Ctrl+Enter — доложить без промедления",
  thinking: "Товарищ майор поднимает логи…",
  lostConnection: "Связь со штабом потеряна:",
  stampOk: "Из картотеки",
  stampNo: "В деле не значится",
  caseNo: "Дело №",
  motto: "Чего нет в хранилище — того не было.",
  footer: "Все вопросы фиксируются. Данные — из картотеки локального DWH.",
  oath: "Мне разъяснена ст. 51 Конституции РФ — право не свидетельствовать против себя",
};

export const SERIOUS: Voice = {
  dwh: "DWH:",
  raw: "raw",
  stg: "stg",
  rawTitle: "raw — сырые строки логов с шары",
  stgTitle: "stg — разобранные события, по ним строятся отчёты",
  load: "Догрузить",
  loading: "Догружаю…",
  starting: "Запускаю…",
  loadTitle: "Догрузить с шары с крайней даты по сегодня и пересобрать stg",
  checkingDates: "сверяю даты…",
  stage: (s) => s.title,
  jobRunning: "Догрузка",
  jobDone: (job) => (job.message ?? `Догрузка завершена: дней — ${loadedDays(job)} из ${job.days.length}.`) +
    (job.message ? "" : lostTail(job, false)),
  jobError: (st, e) => `Догрузка прервана${st ? ` на этапе «${st}»` : ""}: ${e}`,
  noFiles: "Нет файлов на шаре за",
  tabs: ["Вопрос", "Поток", "Ошибки", "Настройки"],
  askLabel: "Вопрос:",
  ask: "Спросить",
  asking: "Выполняю…",
  hint: "Ctrl+Enter — отправить",
  thinking: "Выполняю запрос…",
  lostConnection: "Ошибка:",
  stampOk: "Из DWH",
  stampNo: "Нет данных",
  caseNo: "Запрос №",
  motto: "Проверка логов CRM по локальному DWH.",
  footer: "Данные — из локального DWH.",
  oath: null,
};

const KEY = "major.serious";

// Серьёзный режим хранится в браузере: это вопрос подачи, а не данных
export function useSerious(): [boolean, (v: boolean) => void] {
  const [serious, setSerious] = useState(false);
  useEffect(() => {
    setSerious(window.localStorage.getItem(KEY) === "1");
  }, []);
  const set = useCallback((v: boolean) => {
    setSerious(v);
    window.localStorage.setItem(KEY, v ? "1" : "0");
  }, []);
  return [serious, set];
}
