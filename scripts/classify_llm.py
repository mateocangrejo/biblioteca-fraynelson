#!/usr/bin/env python3
"""Provider-agnostic LLM batch classifier for the Fray Nelson catalog.

Talks to any OpenAI-compatible Chat Completions API using:
  LLM_API_KEY, LLM_BASE_URL, LLM_MODEL

Works with OpenAI, xAI/Grok, Gemini's OpenAI-compatible endpoint, OpenRouter,
and local Ollama (http://localhost:11434/v1) without code changes.

Cloud runs against Gemini's free tier should use --concurrency 1 and a
positive --delay so requests stay under RPM limits. HTTP 429/503 responses
are retried with exponential backoff and Retry-After. Sustained daily quota
exhaustion stops the remaining batch instead of spending more requests.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from enrichment import (  # noqa: E402
    LLM_CACHE_DIR,
    load_llm_cache,
    load_transcript,
    normalize_llm_payload,
)

CATALOG_PATH = ROOT / "public" / "data" / "catalog.json"
DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"
TRANSCRIPT_EXCERPT_CHARS = 7000
GEMINI_FREE_TIER_DELAY = 12.0
DEFAULT_RETRIES = 4
RETRYABLE_HTTP = {408, 429, 500, 502, 503, 504}
FATAL_HTTP = {401, 403, 404}
BACKOFF_CAP_SECONDS = 60.0
DAILY_QUOTA_RETRY_AFTER = 120.0

TOPIC_GUIDE = """
oracion = Oración y Espiritualidad
sanacion = Sanación Interior y Liberación
biblia = Biblia y Exégesis
teologia = Teología y Doctrina
iglesia = Iglesia e Historia
filosofia = Filosofía y Cultura
familia = Vida Cristiana y Familia
santos = Santos y Liturgia
vocacion = Vocación y Sacerdocio
""".strip()

SYSTEM_PROMPT = f"""Eres un catalogador de la biblioteca pública de Fray Nelson Medina, OP.
Devuelve SOLO un objeto JSON válido, sin markdown, con estas claves:
- summary: string. Exactamente 2 frases en español sobre lo que el video enseña, según el título, la serie y el extracto. No inventes datos que no estén en el material.
- topics: array de 1 a 3 IDs de esta taxonomía:
{TOPIC_GUIDE}
- subtopics: array de 2 a 5 etiquetas temáticas concretas en español.
- scriptureRefs: array de citas bíblicas mencionadas, con el formato "Juan 3, 16", "Romanos 8, 28" o "Mateo 5". Usa [] si no hay citas claras.
- keyTakeaways: array de 2 o 3 ideas clave concisas en español.
Si el extracto es pobre, apóyate en el título y la serie, y sé prudente.
"""

# USD per 1 million tokens. Estimates only; --dry-run never spends money.
PRICE_TABLE = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "grok-2": (2.00, 10.00),
    "grok-3": (3.00, 15.00),
    "grok-4": (3.00, 15.00),
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-1.5-flash": (0.075, 0.30),
}


class LLMHttpError(RuntimeError):
    """HTTP failure from the chat-completions endpoint."""

    def __init__(
        self,
        status: int,
        detail: str,
        *,
        retry_after: float | None = None,
        daily_quota: bool = False,
    ) -> None:
        super().__init__(f"HTTP {status}: {detail[:400]}")
        self.status = status
        self.detail = detail
        self.retry_after = retry_after
        self.daily_quota = daily_quota


class FatalLLMError(RuntimeError):
    """Configuration or auth error that will not succeed on retry."""


class QuotaExhausted(RuntimeError):
    """Sustained 429 / daily free-tier quota; remaining videos should stop."""


class RequestPacer:
    """Serialize outbound LLM calls with a minimum gap between starts."""

    def __init__(self, delay: float) -> None:
        self.delay = max(0.0, float(delay))
        self._lock = threading.Lock()
        self._next_at = 0.0

    def wait(self) -> None:
        if self.delay <= 0:
            return
        with self._lock:
            now = time.monotonic()
            sleep_for = self._next_at - now
            start_at = now if sleep_for <= 0 else self._next_at
            self._next_at = start_at + self.delay
        if sleep_for > 0:
            time.sleep(sleep_for)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def llm_config() -> dict[str, str]:
    base = (
        os.getenv("LLM_BASE_URL")
        or os.getenv("BIBLIOTECA_LLM_URL")
        or DEFAULT_BASE_URL
    ).rstrip("/")
    model = os.getenv("LLM_MODEL") or os.getenv("BIBLIOTECA_LLM_MODEL") or DEFAULT_MODEL
    key = os.getenv("LLM_API_KEY") or os.getenv("BIBLIOTECA_LLM_KEY") or os.getenv("OPENAI_API_KEY") or ""
    if not key and ("localhost" in base or "127.0.0.1" in base):
        key = "ollama"
    return {"base_url": base, "model": model, "api_key": key}


def llm_configured() -> bool:
    cfg = llm_config()
    return bool(cfg["api_key"] or "localhost" in cfg["base_url"] or "127.0.0.1" in cfg["base_url"])


def default_request_delay(base_url: str | None = None) -> float:
    url = (base_url or llm_config()["base_url"]).lower()
    if "generativelanguage.googleapis.com" in url:
        return GEMINI_FREE_TIER_DELAY
    return 0.0


def estimate_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4)


def price_for(model: str) -> tuple[float, float]:
    lowered = model.lower()
    for name, price in PRICE_TABLE.items():
        if name in lowered:
            return price
    return (0.50, 1.50)


def transcript_excerpt(video_id: str, limit: int = TRANSCRIPT_EXCERPT_CHARS) -> str:
    payload = load_transcript(video_id)
    if not payload:
        return ""
    text = payload.get("fullText") or ""
    if len(text) <= limit:
        return text
    head = text[: int(limit * 0.7)]
    tail = text[-int(limit * 0.3) :]
    return f"{head}\n[…]\n{tail}"


def has_usable_transcript(video_id: str) -> bool:
    return bool(transcript_excerpt(video_id).strip())


def cache_needs_classification(video_id: str) -> bool:
    """True when there is no cache, or a title-only cache can be upgraded."""
    cached = load_llm_cache(video_id)
    if cached is None:
        return True
    if cached.get("usedTranscript"):
        return False
    return has_usable_transcript(video_id)


def remote_skip_ids(remote_state: dict[str, bool]) -> set[str]:
    """Skip remote AI rows that already used a transcript, or still lack one.

    Title-only enrichments (`ai_enriched=true`, `has_transcript=false`) stay
    eligible when a local transcript is now available.
    """
    skip: set[str] = set()
    for video_id, remote_has_transcript in remote_state.items():
        if remote_has_transcript or not has_usable_transcript(video_id):
            skip.add(video_id)
    return skip


def build_user_prompt(video: dict[str, Any], excerpt: str) -> str:
    parts = [
        f"ID: {video.get('id')}",
        f"Título: {video.get('title')}",
        f"Formato actual: {video.get('formatLabel') or video.get('format')}",
        f"Serie: {video.get('seriesTitle') or '—'}",
        f"Temas deterministas: {', '.join(video.get('topicLabels') or video.get('topics') or [])}",
        f"Duración (s): {video.get('duration')}",
    ]
    if excerpt:
        parts.append("Extracto de transcripción en español:")
        parts.append(excerpt)
    else:
        parts.append("No hay transcripción disponible. Clasifica solo con título, formato y serie.")
    return "\n".join(parts)


def extract_json_object(text: str) -> dict[str, Any]:
    raw = text.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?", "", raw).strip()
        raw = re.sub(r"```$", "", raw).strip()
    try:
        payload = json.loads(raw)
        if isinstance(payload, dict):
            return payload
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", raw, re.S)
    if not match:
        raise ValueError("La respuesta del modelo no contiene JSON")
    payload = json.loads(match.group(0))
    if not isinstance(payload, dict):
        raise ValueError("El JSON del modelo no es un objeto")
    return payload


def chat_completions_url(base_url: str) -> str:
    if base_url.endswith("/chat/completions"):
        return base_url
    return f"{base_url}/chat/completions"


def parse_retry_after(headers: Any, detail: str = "") -> float | None:
    raw = None
    if headers is not None:
        getter = getattr(headers, "get", None)
        if callable(getter):
            raw = getter("Retry-After") or getter("retry-after")
        elif isinstance(headers, dict):
            raw = headers.get("Retry-After") or headers.get("retry-after")
    if raw:
        text = str(raw).strip()
        try:
            return max(0.0, float(text))
        except ValueError:
            try:
                when = parsedate_to_datetime(text)
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
                delta = (when - datetime.now(timezone.utc)).total_seconds()
                return max(0.0, delta)
            except (TypeError, ValueError, OverflowError):
                pass
    patterns = (
        r"retryDelay[\"']?\s*[:=]\s*[\"']?(\d+(?:\.\d+)?)\s*s",
        r"please retry in\s+(\d+(?:\.\d+)?)\s*s",
        r"retry after\s+(\d+(?:\.\d+)?)\s*s",
    )
    for pattern in patterns:
        match = re.search(pattern, detail or "", re.I)
        if match:
            return max(0.0, float(match.group(1)))
    return None


def is_daily_quota_exhausted(status: int, detail: str, retry_after: float | None = None) -> bool:
    if status != 429:
        return False
    lowered = (detail or "").lower()
    compact = re.sub(r"[^a-z0-9]+", "", lowered)
    if "perday" in compact or "requestsperday" in compact:
        return True
    if "rpd" in compact and "quota" in lowered:
        return True
    if retry_after is not None and retry_after >= DAILY_QUOTA_RETRY_AFTER:
        return True
    # Gemini free-tier 429s often name generate_content_free_tier_requests.
    # Treat an explicit daily reset hint as sustained exhaustion.
    if "free_tier" in lowered and ("per day" in lowered or "daily" in lowered):
        return True
    return False


def backoff_seconds(attempt: int, retry_after: float | None = None, *, cap: float = BACKOFF_CAP_SECONDS) -> float:
    if retry_after is not None:
        return min(cap, max(0.0, retry_after))
    return min(cap, (2 ** max(0, attempt)) * 2.0)


def github_actions_notice(kind: str, message: str) -> None:
    if os.getenv("GITHUB_ACTIONS") == "true":
        print(f"::{kind}::{message}")


def _read_http_error(exc: urllib.error.HTTPError) -> tuple[str, float | None, bool]:
    detail = exc.read().decode("utf-8", errors="replace")
    retry_after = parse_retry_after(exc.headers, detail)
    daily = is_daily_quota_exhausted(exc.code, detail, retry_after)
    return detail, retry_after, daily


def call_llm(messages: list[dict[str, str]], *, timeout: int = 90) -> str:
    cfg = llm_config()
    if not cfg["api_key"]:
        raise FatalLLMError("Falta LLM_API_KEY (o un endpoint local de Ollama).")

    body = {
        "model": cfg["model"],
        "temperature": 0.2,
        "messages": messages,
        "response_format": {"type": "json_object"},
    }
    data = json.dumps(body).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {cfg['api_key']}",
    }
    request = urllib.request.Request(chat_completions_url(cfg["base_url"]), data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail, retry_after, daily = _read_http_error(exc)
        # Some local servers reject response_format; retry once without it.
        if exc.code in {400, 422} and "response_format" in detail:
            body.pop("response_format", None)
            retry = urllib.request.Request(
                chat_completions_url(cfg["base_url"]),
                data=json.dumps(body).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            try:
                with urllib.request.urlopen(retry, timeout=timeout) as response:
                    payload = json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as retry_exc:
                retry_detail, retry_after_value, retry_daily = _read_http_error(retry_exc)
                raise LLMHttpError(
                    retry_exc.code,
                    retry_detail,
                    retry_after=retry_after_value,
                    daily_quota=retry_daily,
                ) from retry_exc
        else:
            raise LLMHttpError(exc.code, detail, retry_after=retry_after, daily_quota=daily) from exc

    choices = payload.get("choices") or []
    if not choices:
        raise RuntimeError("El proveedor no devolvió choices")
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, list):
        content = "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("El proveedor devolvió una respuesta vacía")
    return content


def classify_video(
    video: dict[str, Any],
    *,
    retries: int = DEFAULT_RETRIES,
    pacer: RequestPacer | None = None,
    stop_event: threading.Event | None = None,
) -> dict[str, Any]:
    if stop_event is not None and stop_event.is_set():
        raise QuotaExhausted(f"{video['id']}: se detuvo el lote por cuota LLM agotada")
    excerpt = transcript_excerpt(video["id"])
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_user_prompt(video, excerpt)},
    ]
    last_error: Exception | None = None
    attempts = max(1, retries)
    for attempt in range(attempts):
        if stop_event is not None and stop_event.is_set():
            raise QuotaExhausted(f"{video['id']}: se detuvo el lote por cuota LLM agotada")
        try:
            if pacer is not None:
                pacer.wait()
            content = call_llm(messages)
            parsed = extract_json_object(content)
            normalized = normalize_llm_payload(parsed, list(video.get("topics") or []))
            if not normalized["summary"]:
                raise ValueError("El modelo no devolvió summary")
            cfg = llm_config()
            return {
                "videoId": video["id"],
                "classifiedAt": utc_now(),
                "model": cfg["model"],
                "baseUrl": cfg["base_url"],
                "usedTranscript": bool(excerpt),
                **normalized,
            }
        except FatalLLMError:
            raise
        except LLMHttpError as exc:
            last_error = exc
            if exc.status in FATAL_HTTP:
                raise FatalLLMError(f"{video['id']}: {exc}") from exc
            if exc.daily_quota:
                if stop_event is not None:
                    stop_event.set()
                raise QuotaExhausted(f"{video['id']}: {exc}") from exc
            retryable = exc.status in RETRYABLE_HTTP
            if not retryable or attempt + 1 >= attempts:
                if exc.status == 429:
                    if stop_event is not None:
                        stop_event.set()
                    raise QuotaExhausted(f"{video['id']}: {exc}") from exc
                break
            sleep_for = backoff_seconds(attempt, exc.retry_after)
            print(f"  reintento {video['id']} HTTP {exc.status} en {sleep_for:.1f}s")
            time.sleep(sleep_for)
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt + 1 >= attempts:
                break
            sleep_for = backoff_seconds(attempt)
            time.sleep(sleep_for)
    raise RuntimeError(f"{video['id']}: {last_error}")


def cache_path(video_id: str) -> Path:
    return LLM_CACHE_DIR / f"{video_id}.json"


def write_cache(payload: dict[str, Any]) -> None:
    LLM_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path(payload["videoId"]).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _published_sort_key(video: dict[str, Any]) -> str:
    published = video.get("publishedAt") or ""
    return published if isinstance(published, str) else ""


def select_videos(
    catalog: dict[str, Any],
    *,
    ids: list[str] | None,
    limit: int | None,
    force: bool,
    skip_ids: set[str] | None = None,
    require_transcript: bool = False,
) -> list[dict[str, Any]]:
    videos = list(catalog.get("videos") or [])
    if ids:
        wanted = set(ids)
        videos = [video for video in videos if video.get("id") in wanted]
    if not force:
        videos = [video for video in videos if cache_needs_classification(video["id"])]
        remote_done = skip_ids or set()
        if remote_done:
            videos = [video for video in videos if video.get("id") not in remote_done]
    if require_transcript:
        videos = [video for video in videos if has_usable_transcript(video["id"])]
    # Prefer newly published unenriched videos, then transcripts, then long-form talks.
    videos.sort(
        key=lambda video: (
            _published_sort_key(video),
            1 if has_usable_transcript(video["id"]) else 0,
            0 if video.get("isShort") else 1,
            int(video.get("duration") or 0),
        ),
        reverse=True,
    )
    if limit is not None:
        videos = videos[: max(0, limit)]
    return videos


def dry_run_report(videos: list[dict[str, Any]], model: str) -> dict[str, Any]:
    prompt_tokens = 0
    completion_tokens = 0
    with_transcript = 0
    for video in videos:
        excerpt = transcript_excerpt(video["id"])
        if excerpt:
            with_transcript += 1
        user = build_user_prompt(video, excerpt)
        prompt_tokens += estimate_tokens(SYSTEM_PROMPT) + estimate_tokens(user)
        completion_tokens += 280
    in_price, out_price = price_for(model)
    cost = (prompt_tokens / 1_000_000) * in_price + (completion_tokens / 1_000_000) * out_price
    return {
        "videos": len(videos),
        "withTranscript": with_transcript,
        "model": model,
        "estimatedPromptTokens": prompt_tokens,
        "estimatedCompletionTokens": completion_tokens,
        "estimatedUsd": round(cost, 4),
        "note": "Estimación aproximada. No se llamó a ningún proveedor.",
    }


def parse_ids(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    return [item.strip() for item in raw.split(",") if item.strip()]


def _empty_results(videos: list[dict[str, Any]], pending: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "classified": 0,
        "skipped": len(videos) - len(pending),
        "failed": 0,
        "deferred": 0,
        "errors": [],
        "fatal": False,
        "quotaExhausted": False,
    }


def _record_success(results: dict[str, Any], payload: dict[str, Any]) -> None:
    write_cache(payload)
    results["classified"] += 1
    print(f"  cache {payload['videoId']} · {payload['summary'][:90]}")


def _record_failure(results: dict[str, Any], video: dict[str, Any], exc: Exception) -> None:
    results["failed"] += 1
    results["errors"].append({"id": video["id"], "error": str(exc)[:300]})
    print(f"  fallo {video['id']}: {exc}")


def classify_batch(
    videos: list[dict[str, Any]],
    *,
    concurrency: int = 3,
    force: bool = False,
    delay: float = 0.0,
    retries: int = DEFAULT_RETRIES,
    require_transcript: bool = False,
) -> dict[str, Any]:
    pending = videos if force else [video for video in videos if cache_needs_classification(video["id"])]
    if require_transcript:
        pending = [video for video in pending if has_usable_transcript(video["id"])]
    results = _empty_results(videos, pending)
    if not pending:
        return results

    pacer = RequestPacer(delay)
    stop_event = threading.Event()
    workers = max(1, concurrency)

    def run_one(video: dict[str, Any]) -> dict[str, Any]:
        return classify_video(video, retries=retries, pacer=pacer, stop_event=stop_event)

    if workers == 1:
        for index, video in enumerate(pending):
            if stop_event.is_set():
                remaining = pending[index:]
                results["deferred"] += len(remaining)
                results["quotaExhausted"] = True
                print(f"  se omiten {len(remaining)} videos restantes por cuota LLM agotada")
                break
            try:
                payload = run_one(video)
            except FatalLLMError as exc:
                results["fatal"] = True
                _record_failure(results, video, exc)
                remaining = pending[index + 1 :]
                results["deferred"] += len(remaining)
                print(f"  error fatal de configuración LLM; se detiene el lote ({len(remaining)} pendientes)")
                break
            except QuotaExhausted as exc:
                results["quotaExhausted"] = True
                stop_event.set()
                _record_failure(results, video, exc)
                remaining = pending[index + 1 :]
                results["deferred"] += len(remaining)
                if remaining:
                    print(f"  se omiten {len(remaining)} videos restantes por cuota LLM agotada")
                break
            except Exception as exc:  # noqa: BLE001
                _record_failure(results, video, exc)
                continue
            _record_success(results, payload)
        return results

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(run_one, video): video for video in pending}
        for future in as_completed(futures):
            video = futures[future]
            try:
                payload = future.result()
            except FatalLLMError as exc:
                results["fatal"] = True
                stop_event.set()
                _record_failure(results, video, exc)
                continue
            except QuotaExhausted as exc:
                results["quotaExhausted"] = True
                stop_event.set()
                if "se detuvo el lote" in str(exc):
                    results["deferred"] += 1
                    print(f"  diferido {video['id']}: cuota LLM agotada")
                else:
                    _record_failure(results, video, exc)
                continue
            except Exception as exc:  # noqa: BLE001
                _record_failure(results, video, exc)
                continue
            _record_success(results, payload)
    return results


def load_remote_skip_ids(*, enabled: bool) -> set[str]:
    if not enabled:
        return set()
    from sync_supabase import fetch_remote_ai_enriched_state, supabase_configured

    if not supabase_configured():
        return set()
    remote_state = fetch_remote_ai_enriched_state()
    skip_ids = remote_skip_ids(remote_state)
    upgrade_ids = {
        video_id
        for video_id, has_transcript in remote_state.items()
        if not has_transcript and has_usable_transcript(video_id)
    }
    if skip_ids:
        print(f"Se omiten {len(skip_ids)} videos ya enriquecidos en Supabase.")
    if upgrade_ids:
        print(
            f"Se reclasificarán {len(upgrade_ids)} videos enriquecidos solo con título/descripción "
            "porque ya hay transcripción local."
        )
    return skip_ids


def classify_exit_code(results: dict[str, Any]) -> int:
    """Partial LLM failures must not fail the weekly ingest job.

    Fatal auth/model errors still return 1 so they stay visible. Rate limits,
    503s, and mixed batches return 0 after logging warnings.
    """
    if results.get("fatal"):
        return 1
    return 0


def rebuild_catalog_from_cache(catalog: dict[str, Any]) -> dict[str, Any]:
    from enrichment import enrich_catalog

    enriched = enrich_catalog(catalog)
    CATALOG_PATH.write_text(json.dumps(enriched, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Catálogo actualizado: {enriched['stats']}")
    return enriched


def main() -> int:
    parser = argparse.ArgumentParser(description="Clasifica el catálogo con un LLM compatible con OpenAI")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument(
        "--delay",
        type=float,
        default=None,
        help="Pausa mínima entre peticiones, en segundos. En Gemini el valor por defecto es 12.",
    )
    parser.add_argument("--retries", type=int, default=DEFAULT_RETRIES)
    parser.add_argument("--dry-run", action="store_true", help="Estima tokens y costo sin llamar al modelo")
    parser.add_argument("--force", action="store_true", help="Reclasifica aunque exista cache")
    parser.add_argument("--ids", type=str, default=None)
    parser.add_argument("--rebuild-catalog", action="store_true", help="Reescribe public/data/catalog.json al terminar")
    parser.add_argument(
        "--skip-remote-enriched",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Omite videos con ai_enriched=true en Supabase cuando hay credenciales, salvo fichas sin transcripción que ya tengan una local",
    )
    parser.add_argument(
        "--require-transcript",
        action="store_true",
        help="Clasifica solo videos con transcripción local; omite el respaldo por título y descripción",
    )
    args = parser.parse_args()

    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    skip_ids: set[str] = set()
    if not args.force:
        skip_ids = load_remote_skip_ids(enabled=bool(args.skip_remote_enriched))
    selected = select_videos(
        catalog,
        ids=parse_ids(args.ids),
        limit=args.limit,
        force=args.force,
        skip_ids=skip_ids,
        require_transcript=args.require_transcript,
    )
    cfg = llm_config()
    delay = default_request_delay(cfg["base_url"]) if args.delay is None else max(0.0, args.delay)
    print(
        f"Proveedor: {cfg['base_url']} · modelo: {cfg['model']} · pendientes: {len(selected)}"
        f" · concurrencia: {max(1, args.concurrency)} · delay: {delay:g}s"
    )

    if args.require_transcript and not selected:
        print(
            "No hay videos con transcripción local pendientes de clasificación. "
            "Se omite el LLM y la corrida puede continuar."
        )
        if args.rebuild_catalog:
            rebuild_catalog_from_cache(catalog)
        return 0

    if args.dry_run:
        print(json.dumps(dry_run_report(selected, cfg["model"]), ensure_ascii=False, indent=2))
        return 0

    if not llm_configured():
        print("No hay LLM_API_KEY ni endpoint local. No se clasificó nada; classify.py seguirá en modo determinista.")
        return 0

    results = classify_batch(
        selected,
        concurrency=args.concurrency,
        force=args.force,
        delay=delay,
        retries=max(1, args.retries),
        require_transcript=args.require_transcript,
    )
    summary = {k: v for k, v in results.items() if k != "errors"}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if results["errors"]:
        print(json.dumps(results["errors"][:12], ensure_ascii=False, indent=2))

    if results.get("fatal"):
        message = "Clasificación LLM abortada por error de configuración (clave o modelo inválido)."
        print(message)
        github_actions_notice("error", message)
    elif results["failed"] or results.get("quotaExhausted"):
        message = (
            f"Clasificación LLM parcial: {results['classified']} ok, "
            f"{results['failed']} fallos, {results.get('deferred', 0)} diferidos."
        )
        print(message)
        github_actions_notice("warning", message)

    if args.rebuild_catalog:
        rebuild_catalog_from_cache(catalog)
    return classify_exit_code(results)


if __name__ == "__main__":
    raise SystemExit(main())
