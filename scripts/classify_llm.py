#!/usr/bin/env python3
"""Provider-agnostic LLM batch classifier for the Fray Nelson catalog.

Talks to any OpenAI-compatible Chat Completions API using:
  LLM_API_KEY, LLM_BASE_URL, LLM_MODEL

Works with OpenAI, xAI/Grok, Gemini's OpenAI-compatible endpoint, OpenRouter,
and local Ollama (http://localhost:11434/v1) without code changes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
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


def call_llm(messages: list[dict[str, str]], *, timeout: int = 90) -> str:
    cfg = llm_config()
    if not cfg["api_key"]:
        raise RuntimeError("Falta LLM_API_KEY (o un endpoint local de Ollama).")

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
        detail = exc.read().decode("utf-8", errors="replace")
        # Some local servers reject response_format; retry once without it.
        if exc.code in {400, 422} and "response_format" in detail:
            body.pop("response_format", None)
            retry = urllib.request.Request(
                chat_completions_url(cfg["base_url"]),
                data=json.dumps(body).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(retry, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        else:
            raise RuntimeError(f"HTTP {exc.code}: {detail[:400]}") from exc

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


def classify_video(video: dict[str, Any], *, retries: int = 4) -> dict[str, Any]:
    excerpt = transcript_excerpt(video["id"])
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_user_prompt(video, excerpt)},
    ]
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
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
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            sleep_for = min(20.0, 1.6 ** attempt)
            time.sleep(sleep_for)
    raise RuntimeError(f"{video['id']}: {last_error}")


def cache_path(video_id: str) -> Path:
    return LLM_CACHE_DIR / f"{video_id}.json"


def write_cache(payload: dict[str, Any]) -> None:
    LLM_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path(payload["videoId"]).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def select_videos(
    catalog: dict[str, Any],
    *,
    ids: list[str] | None,
    limit: int | None,
    force: bool,
    skip_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    videos = list(catalog.get("videos") or [])
    if ids:
        wanted = set(ids)
        videos = [video for video in videos if video.get("id") in wanted]
    if not force:
        videos = [video for video in videos if load_llm_cache(video["id"]) is None]
        remote_done = skip_ids or set()
        if remote_done:
            videos = [video for video in videos if video.get("id") not in remote_done]
    # Prefer videos that already have transcripts, then long-form talks.
    videos.sort(
        key=lambda video: (
            1 if load_transcript(video["id"]) else 0,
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


def classify_batch(
    videos: list[dict[str, Any]],
    *,
    concurrency: int = 3,
    force: bool = False,
) -> dict[str, Any]:
    pending = videos if force else [video for video in videos if load_llm_cache(video["id"]) is None]
    results = {"classified": 0, "skipped": len(videos) - len(pending), "failed": 0, "errors": []}
    if not pending:
        return results

    workers = max(1, concurrency)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(classify_video, video): video for video in pending}
        for future in as_completed(futures):
            video = futures[future]
            try:
                payload = future.result()
            except Exception as exc:  # noqa: BLE001
                results["failed"] += 1
                results["errors"].append({"id": video["id"], "error": str(exc)[:300]})
                print(f"  fallo {video['id']}: {exc}")
                continue
            write_cache(payload)
            results["classified"] += 1
            print(f"  cache {video['id']} · {payload['summary'][:90]}")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Clasifica el catálogo con un LLM compatible con OpenAI")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--dry-run", action="store_true", help="Estima tokens y costo sin llamar al modelo")
    parser.add_argument("--force", action="store_true", help="Reclasifica aunque exista cache")
    parser.add_argument("--ids", type=str, default=None)
    parser.add_argument("--rebuild-catalog", action="store_true", help="Reescribe public/data/catalog.json al terminar")
    args = parser.parse_args()

    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    skip_ids: set[str] = set()
    if not args.force:
        from sync_supabase import fetch_remote_ai_enriched_ids

        skip_ids = fetch_remote_ai_enriched_ids()
        if skip_ids:
            print(f"Se omiten {len(skip_ids)} videos ya enriquecidos en Supabase.")
    selected = select_videos(
        catalog,
        ids=parse_ids(args.ids),
        limit=args.limit,
        force=args.force,
        skip_ids=skip_ids,
    )
    cfg = llm_config()
    print(f"Proveedor: {cfg['base_url']} · modelo: {cfg['model']} · pendientes: {len(selected)}")

    if args.dry_run:
        print(json.dumps(dry_run_report(selected, cfg["model"]), ensure_ascii=False, indent=2))
        return 0

    if not llm_configured():
        print("No hay LLM_API_KEY ni endpoint local. No se clasificó nada; classify.py seguirá en modo determinista.")
        return 0

    results = classify_batch(selected, concurrency=args.concurrency, force=args.force)
    print(json.dumps({k: v for k, v in results.items() if k != "errors"}, ensure_ascii=False, indent=2))
    if results["errors"]:
        print(json.dumps(results["errors"][:12], ensure_ascii=False, indent=2))

    if args.rebuild_catalog:
        from enrichment import enrich_catalog

        enriched = enrich_catalog(catalog)
        CATALOG_PATH.write_text(json.dumps(enriched, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Catálogo actualizado: {enriched['stats']}")
    return 0 if results["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
