/**
 * Query-time hybrid search for Vercel.
 * Embeds the Spanish query with Gemini (server-side) and calls
 * public.hybrid_search_videos. API keys never leave the function.
 */

const EMBEDDING_MODEL = (readEnv("EMBEDDING_MODEL") || "gemini-embedding-2").trim();
const EMBEDDING_DIMENSIONS = 768;
const GEMINI_API_ROOT = "https://generativelanguage.googleapis.com/v1beta";
const MAX_QUERY_CHARS = 400;

type SearchBody = {
  query?: unknown;
  topic?: unknown;
  format?: unknown;
  series?: unknown;
  duration?: unknown;
  enriched?: unknown;
  sort?: unknown;
  limit?: unknown;
  offset?: unknown;
};

function json(status: number, payload: unknown): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
    },
  });
}

function readEnv(name: string): string {
  const runtime = globalThis as typeof globalThis & {
    process?: { env?: Record<string, string | undefined> };
  };
  return (runtime.process?.env?.[name] || "").trim();
}

function env(name: string, fallback = ""): string {
  return readEnv(name) || fallback;
}

function geminiKey(): string {
  return env("GEMINI_API_KEY") || env("LLM_API_KEY");
}

function supabaseUrl(): string {
  return (env("SUPABASE_URL") || env("VITE_SUPABASE_URL")).replace(/\/$/, "");
}

function supabaseAnonKey(): string {
  return env("SUPABASE_ANON_KEY") || env("VITE_SUPABASE_ANON_KEY");
}

function asText(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

function asInt(value: unknown, fallback: number): number {
  const parsed = typeof value === "number" ? value : Number.parseInt(String(value ?? ""), 10);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function formatQuery(query: string): string {
  return `task: search result | query: ${query}`;
}

function parseEmbedding(payload: unknown): number[] {
  if (!payload || typeof payload !== "object") {
    throw new Error("Gemini no devolvió un embedding");
  }
  const embedding = (payload as { embedding?: { values?: unknown } }).embedding;
  const values = embedding && typeof embedding === "object" ? embedding.values : null;
  if (!Array.isArray(values) || values.length !== EMBEDDING_DIMENSIONS) {
    throw new Error("El embedding de Gemini no tiene 768 dimensiones");
  }
  return values.map((item) => Number(item));
}

async function embedQuery(query: string): Promise<number[]> {
  const key = geminiKey();
  if (!key) {
    throw new Error("missing_gemini_key");
  }
  const url = `${GEMINI_API_ROOT}/models/${encodeURIComponent(EMBEDDING_MODEL)}:embedContent`;
  const response = await fetch(url, {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "x-goog-api-key": key,
    },
    body: JSON.stringify({
      content: { parts: [{ text: formatQuery(query) }] },
      outputDimensionality: EMBEDDING_DIMENSIONS,
    }),
  });
  if (!response.ok) {
    const detail = await response.text();
    const error = new Error(`gemini_${response.status}:${detail.slice(0, 240)}`);
    (error as Error & { status?: number }).status = response.status;
    throw error;
  }
  return parseEmbedding(await response.json());
}

async function hybridSearch(body: SearchBody, embedding: number[]): Promise<unknown> {
  const url = supabaseUrl();
  const key = supabaseAnonKey();
  if (!url || !key) {
    throw new Error("missing_supabase");
  }
  const response = await fetch(`${url}/rest/v1/rpc/hybrid_search_videos`, {
    method: "POST",
    headers: {
      apikey: key,
      authorization: `Bearer ${key}`,
      "content-type": "application/json",
      accept: "application/json",
    },
    body: JSON.stringify({
      p_query: asText(body.query),
      p_embedding: `[${embedding.join(",")}]`,
      p_topic: asText(body.topic) || null,
      p_format: asText(body.format) || null,
      p_series: asText(body.series) || null,
      p_duration: asText(body.duration) || null,
      p_enriched: asText(body.enriched) || null,
      p_sort: asText(body.sort) || "newest",
      p_limit: Math.max(1, Math.min(asInt(body.limit, 48), 100)),
      p_offset: Math.max(0, asInt(body.offset, 0)),
    }),
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`supabase_${response.status}:${detail.slice(0, 240)}`);
  }
  return response.json();
}

async function readBody(request: Request): Promise<SearchBody> {
  if (request.method === "GET") {
    const url = new URL(request.url);
    const params: SearchBody = {};
    url.searchParams.forEach((value, key) => {
      (params as Record<string, string>)[key] = value;
    });
    return params;
  }
  const payload = (await request.json().catch(() => ({}))) as SearchBody;
  return payload && typeof payload === "object" ? payload : {};
}

export async function GET(request: Request): Promise<Response> {
  return POST(request);
}

export async function POST(request: Request): Promise<Response> {
  try {
    const body = await readBody(request);
    const query = asText(body.query).slice(0, MAX_QUERY_CHARS);
    if (!query) {
      return json(400, { error: "missing_query" });
    }
    if (!geminiKey() || !supabaseUrl() || !supabaseAnonKey()) {
      return json(503, { error: "semantic_search_unconfigured" });
    }
    const embedding = await embedQuery(query);
    const payload = await hybridSearch(body, embedding);
    if (!payload || typeof payload !== "object") {
      return json(502, { error: "invalid_hybrid_payload" });
    }
    return json(200, { ...(payload as Record<string, unknown>), semantic: true });
  } catch (error) {
    const status = typeof error === "object" && error && "status" in error ? Number((error as { status?: number }).status) : 0;
    if (status === 429 || status === 503) {
      return json(503, { error: "semantic_search_unavailable" });
    }
    return json(502, { error: "semantic_search_failed" });
  }
}
