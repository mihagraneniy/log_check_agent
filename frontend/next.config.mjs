import { PHASE_DEVELOPMENT_SERVER } from "next/constants.js";

// Сборка (npm run webui) — статический экспорт: его отдаёт сам FastAPI вместе с /api,
// Node на целевой машине не нужен. В разработке (npm run dev) /api/* уходит на API_URL.
export default function config(phase) {
  if (phase === PHASE_DEVELOPMENT_SERVER) {
    const api = process.env.API_URL ?? "http://localhost:8000";
    return {
      async rewrites() {
        return [{ source: "/api/:path*", destination: `${api}/api/:path*` }];
      },
    };
  }
  return { output: "export" };
}
