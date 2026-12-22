// Прокси браузер -> FastAPI. Адрес API берётся из env во время работы,
// поэтому один и тот же образ работает и локально, и в compose.
// Тело передаётся сырыми байтами: файлы в cp1251 и multipart не должны перекодироваться.
export const dynamic = "force-dynamic";

type Ctx = { params: Promise<{ path: string[] }> };

async function proxy(req: Request, ctx: Ctx): Promise<Response> {
  const apiUrl = process.env.API_URL ?? "http://localhost:8000";
  const { path } = await ctx.params;
  const search = new URL(req.url).search;

  const headers: Record<string, string> = {};
  const contentType = req.headers.get("content-type");
  if (contentType) headers["content-type"] = contentType; // для multipart тут же boundary

  const init: RequestInit = { method: req.method, headers };
  if (req.method !== "GET" && req.method !== "HEAD") init.body = await req.arrayBuffer();

  try {
    const r = await fetch(`${apiUrl}/${path.join("/")}${search}`, init);
    return new Response(r.body, {
      status: r.status,
      headers: { "content-type": r.headers.get("content-type") ?? "application/json" },
    });
  } catch {
    return Response.json({ detail: `API недоступен: ${apiUrl}` }, { status: 502 });
  }
}

export { proxy as DELETE, proxy as GET, proxy as POST, proxy as PUT };
