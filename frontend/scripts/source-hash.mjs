// Хеш исходников фронта: всё, от чего зависит сборка webui.
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const INPUTS = ["app", "package-lock.json", "next.config.mjs", "tsconfig.json"];

function files(p) {
  return statSync(p).isDirectory()
    ? readdirSync(p).sort().flatMap((n) => files(join(p, n)))
    : [p];
}

export function sourceHash() {
  const h = createHash("sha256");
  for (const f of INPUTS.flatMap((i) => files(join(root, i)))) {
    h.update(relative(root, f).replaceAll("\\", "/") + "\0");
    h.update(readFileSync(f, "utf8").replaceAll("\r\n", "\n") + "\0");
  }
  return h.digest("hex");
}

// node scripts/source-hash.mjs --check — сверить с ../webui/.source-hash
if (process.argv[2] === "--check") {
  const saved = readFileSync(join(root, "..", "webui", ".source-hash"), "utf8").trim();
  if (saved !== sourceHash()) {
    console.error("webui устарел: выполните в frontend `npm run webui` и закоммитьте папку webui");
    process.exit(1);
  }
  console.log("webui соответствует исходникам");
}
