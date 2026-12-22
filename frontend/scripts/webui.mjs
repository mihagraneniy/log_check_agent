// Копирует статическую сборку (out/) в ../webui — её отдаёт FastAPI — и пишет хеш исходников.
// CI сверяет хеш: если фронт поменяли, а webui не пересобрали, проверка упадёт.
import { cpSync, rmSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { sourceHash } from "./source-hash.mjs";

const target = new URL("../../webui/", import.meta.url);
rmSync(target, { recursive: true, force: true });
cpSync(new URL("../out/", import.meta.url), target, { recursive: true });
writeFileSync(new URL(".source-hash", target), sourceHash() + "\n");
console.log("webui обновлён:", fileURLToPath(target));
