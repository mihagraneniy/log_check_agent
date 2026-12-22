// Зеркало pydantic-схем из log_check_agent/api.py
export type AskResponse = {
  question: string;
  answer: string;
  tools: string[]; // какие инструменты отработали
  grounded: boolean; // ответ собран из данных хранилища без ошибок
  notice: string | null; // предупреждение об актуальности данных
  load_started: boolean; // по вопросу запущена догрузка
  provider: "litellm" | "local";
  model: string; // какой моделью отвечали
};

// GET /freshness — крайние даты загрузки (ingest_date) в локальном DWH
export type LayerFreshness = {
  exists: boolean;
  min_date: string | null; // ГГГГ-ММ-ДД
  max_date: string | null;
  rows_last_day: number;
};

export type Freshness = {
  today: string;
  raw: LayerFreshness;
  stg: LayerFreshness;
  job: LoadJob | null;
};

// GET/POST /load — фоновая догрузка
export type StageStatus = "pending" | "running" | "done" | "error";

export type LoadStage = {
  key: "discover" | "read" | "raw" | "stg";
  title: string;
  done: number;
  total: number;
  status: StageStatus;
};

export type LoadDay = {
  day: string;
  files: number | null;
  rows: number | null;
  status: "pending" | "queued" | "no_files" | "reading" | "loading" | "loaded";
};

export type LoadJob = {
  status: "running" | "done" | "error";
  reason?: string;
  started_at: string;
  finished_at?: string | null;
  date_from?: string;
  date_to?: string;
  stg_from?: string;
  message?: string;
  error?: string | null;
  stages: LoadStage[];
  days: LoadDay[];
};

// GET/PUT /settings — выбор модели
export type ProviderId = "litellm" | "local";

export type ProviderInfo = {
  id: ProviderId;
  title: string;
  model: string;
  available: boolean;
  reason: string | null; // почему недоступна
  note: string;
};

export type Settings = {
  provider: ProviderId;
  providers: ProviderInfo[];
};
