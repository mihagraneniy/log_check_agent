// Зеркало pydantic-схем из log_check_agent/api.py
export type AskResponse = {
  question: string;
  answer: string;
  tools: string[]; // какие инструменты отработали
  grounded: boolean; // ответ собран из данных хранилища без ошибок
};
