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
  lost_rows?: number; // строк CSV, которые не удалось разобрать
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

// ——— классификатор ошибок ———
export type ClassifierMeta = {
  trained_at: string;
  samples: number;
  manual_labels: number;
  templates: number;
  unlabeled_templates: number;
  classes: Record<string, number>;
  metrics: { accuracy: number; f1_macro: number; test_size: number } | null;
  threshold: number;
  clusters?: number; // выработано паттернов (автокатегорий)
  clustered_templates?: number;
  unknown_samples?: number;
};

export type ClusterInfo = {
  category: string; // текущее имя (с учётом переименования)
  auto_name: string;
  templates: number;
  messages: number;
  sample: string;
};

export type ClassifierStatus = {
  trained: boolean;
  meta: ClassifierMeta | null;
  labels: number;
  threshold: number;
  clusters?: ClusterInfo[];
};

export type CategoryStat = {
  category: string;
  source: "rules" | "label" | "cluster" | "model" | "none";
  messages: number;
  share_messages: number; // % от всех сообщений типа
  objects: number;
  share_objects: number; // % от уникальных объектов типа
};

export type TypeStat = {
  object_type: string;
  records: number; // все события типа за период
  unique_objects: number;
  total_messages: number; // события с текстом
  unique_messages: number; // разных шаблонов сообщений
  errors: number; // события severity=error
  unique_errors: number; // разных шаблонов ошибок
  msg_repeat_avg: number; // одно сообщение приходит в среднем N раз
  msg_repeat_max: number;
  err_repeat_avg: number; // одна ошибка у одного объекта — в среднем N раз
  err_repeat_max: number;
  error_messages: number;
  error_objects: number;
  share_error_messages: number;
  share_error_objects: number;
  categories: CategoryStat[];
};

export type ErrorStats = {
  filters: { date_from: string | null; date_to: string | null; object_type: string | null };
  errors_only: boolean;
  truncated: boolean;
  by_type: TypeStat[];
  overall: TypeStat;
  samples: Record<string, string[]>;
  unknown_templates: { template: string; messages: number; objects: number }[];
  classifier: ClassifierStatus;
  descriptions: Record<string, { text: string; model: string; generated_at: string }>;
};

export type FlowRow = {
  object_type: string;
  objects: number;
  events: number;
  errors: number;
  error_objects: number; // уникальных объектов с ошибкой
  ok: number; // ошибок не было (с первой попытки)
  fixed: number; // ошибки были, последняя попытка прошла
  failed: number; // последняя попытка — ошибка
  request_events: number;
  requests: number; // уникальных объектов с заявкой НСИ
  max_attempts: number; // сколько раз отправляли один объект — максимум
  avg_attempts: number;
  first_try_pct: number;
  failed_before_fix: number | null; // срывов до успеха у исправленных
  fix_avg_h: number | null; // время исправления, часы
  fix_median_h: number | null;
  fix_max_h: number | null;
};

export type FlowStats = {
  filters: { date_from: string | null; date_to: string | null; object_type: string | null };
  by: "total" | "day";
  by_type: FlowRow[];
  total: FlowRow;
  days: { day: string; types: FlowRow[]; total: FlowRow }[];
  truncated_days: boolean;
};
