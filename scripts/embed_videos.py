#!/usr/bin/env python3
"""Generate 768-d Gemini embeddings for hybrid semantic search.

Uses the native Gemini embedContent / batchEmbedContents REST API (stdlib only)
so `outputDimensionality: 768` is explicit. gemini-embedding-2 does not accept
taskType; retrieval quality comes from the documented query/document prefixes.

Requires SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY and GEMINI_API_KEY or
LLM_API_KEY. Incremental by default: skips videos whose embedding_source_hash
still matches the current searchable text. Partial quota exhaustion stops the
run cleanly without failing the weekly workflow.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from sync_supabase import (  # noqa: E402
    fetch_paginated_rows,
    supabase_config,
    supabase_configured,
    supabase_request,
)

DEFAULT_MODEL = "gemini-embedding-2"
DEFAULT_DIMENSIONS = 768
DEFAULT_BATCH = 8
DEFAULT_LIMIT = 40
TRANSCRIPT_EXCERPT_CHARS = 4500
MAX_DOCUMENT_CHARS = 18000
GEMINI_API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
VIDEO_SELECT = ",".join(
    (
        "id",
        "title",
        "series_title",
        "format_label",
        "topic_labels",
        "tags",
        "summary",
        "subtopics",
        "scripture_refs",
        "key_takeaways",
        "has_transcript",
        "ai_enriched",
        "embedding_source_hash",
        "embedded_at",
    )
)


class QuotaExhausted(RuntimeError):
    """Gemini free-tier quota or sustained rate limiting."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def embedding_api_key() -> str:
    return (
        os.getenv("GEMINI_API_KEY")
        or os.getenv("LLM_API_KEY")
        or os.getenv("GOOGLE_API_KEY")
        or ""
    ).strip()


def embedding_model() -> str:
    return (os.getenv("EMBEDDING_MODEL") or DEFAULT_MODEL).strip() or DEFAULT_MODEL


def embedding_configured() -> bool:
    return bool(embedding_api_key())


def as_text_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if item is not None and str(item).strip()]


def transcript_excerpt(text: str, limit: int = TRANSCRIPT_EXCERPT_CHARS) -> str:
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    head = cleaned[: int(limit * 0.7)]
    tail = cleaned[-int(limit * 0.3) :]
    return f"{head} […] {tail}"


def build_searchable_text(video: dict[str, Any], transcript_text: str = "") -> str:
    parts = [
        video.get("title") or "",
        video.get("series_title") or "",
        video.get("format_label") or "",
        " ".join(as_text_list(video.get("topic_labels"))),
        " ".join(as_text_list(video.get("subtopics"))),
        video.get("summary") or "",
        " ".join(as_text_list(video.get("key_takeaways"))),
        " ".join(as_text_list(video.get("scripture_refs"))),
        " ".join(as_text_list(video.get("tags"))),
        transcript_excerpt(transcript_text),
    ]
    text = "\n".join(part.strip() for part in parts if part and str(part).strip())
    if len(text) > MAX_DOCUMENT_CHARS:
        return text[:MAX_DOCUMENT_CHARS]
    return text


def format_document(video: dict[str, Any], transcript_text: str = "") -> str:
    title = (video.get("title") or "none").strip() or "none"
    body = build_searchable_text(video, transcript_text)
    return f"title: {title} | text: {body}"


def format_query(query: str) -> str:
    return f"task: search result | query: {query.strip()}"


def source_hash(document: str, *, model: str | None = None) -> str:
    payload = f"{model or embedding_model()}\n{DEFAULT_DIMENSIONS}\n{document}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def needs_embedding(
    video: dict[str, Any],
    document: str,
    *,
    force: bool = False,
    model: str | None = None,
) -> bool:
    if force:
        return True
    current = (video.get("embedding_source_hash") or "").strip()
    if not current or not video.get("embedded_at"):
        return True
    return current != source_hash(document, model=model)


def parse_embedding_values(payload: Any, *, expected: int = DEFAULT_DIMENSIONS) -> list[float]:
    values: Any = None
    if isinstance(payload, dict):
        embedding = payload.get("embedding")
        if isinstance(embedding, dict):
            values = embedding.get("values")
        elif isinstance(embedding, list):
            values = embedding
        elif isinstance(payload.get("values"), list):
            values = payload.get("values")
        elif isinstance(payload.get("data"), list) and payload["data"]:
            first = payload["data"][0]
            if isinstance(first, dict):
                values = first.get("embedding")
    if not isinstance(values, list) or not values:
        raise ValueError("La respuesta de embeddings no contiene values")
    vector = [float(item) for item in values]
    if len(vector) != expected:
        raise ValueError(f"Se esperaban {expected} dimensiones y llegaron {len(vector)}")
    return vector


def parse_batch_embeddings(payload: Any, *, expected_count: int, expected_dims: int = DEFAULT_DIMENSIONS) -> list[list[float]]:
    if not isinstance(payload, dict):
        raise ValueError("La respuesta batch de embeddings no es un objeto")
    rows = payload.get("embeddings")
    if not isinstance(rows, list):
        raise ValueError("La respuesta batch no contiene embeddings")
    if len(rows) != expected_count:
        raise ValueError(f"Se esperaban {expected_count} embeddings y llegaron {len(rows)}")
    return [parse_embedding_values(row if isinstance(row, dict) else {"values": row}, expected=expected_dims) for row in rows]


def gemini_headers(api_key: str) -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }


def embed_content_url(model: str, *, batch: bool = False) -> str:
    method = "batchEmbedContents" if batch else "embedContent"
    return f"{GEMINI_API_ROOT}/models/{urllib.parse.quote(model, safe='')}:{method}"


def _http_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    *,
    timeout: int = 90,
) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")
            parsed = json.loads(body) if body else {}
            if not isinstance(parsed, dict):
                raise RuntimeError("Gemini devolvió un JSON inesperado")
            return parsed
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {detail[:500]}") from exc


def _is_retryable(error: Exception) -> bool:
    text = str(error)
    return any(token in text for token in ("HTTP 429", "HTTP 503", "HTTP 500", "HTTP 502"))


def _is_quota(error: Exception) -> bool:
    text = str(error).lower()
    return "http 429" in text or "resource_exhausted" in text or "quota" in text


def call_with_backoff(
    fn,
    *,
    retries: int = 5,
    sleeper=time.sleep,
) -> Any:
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if not _is_retryable(exc) or attempt == retries - 1:
                if _is_quota(exc):
                    raise QuotaExhausted(str(exc)) from exc
                raise
            sleeper(min(32.0, 1.8 ** attempt))
    raise QuotaExhausted(str(last_error) if last_error else "cuota agotada")


def embed_documents(
    documents: list[str],
    *,
    model: str | None = None,
    api_key: str | None = None,
    http_json=_http_json,
    sleeper=time.sleep,
) -> list[list[float]]:
    if not documents:
        return []
    key = (api_key if api_key is not None else embedding_api_key()).strip()
    if not key:
        raise RuntimeError("Falta GEMINI_API_KEY o LLM_API_KEY")
    chosen = model or embedding_model()
    headers = gemini_headers(key)

    if len(documents) == 1:
        payload = {
            "content": {"parts": [{"text": documents[0]}]},
            "outputDimensionality": DEFAULT_DIMENSIONS,
        }

        def once() -> list[float]:
            return parse_embedding_values(http_json(embed_content_url(chosen), payload, headers))

        return [call_with_backoff(once, sleeper=sleeper)]

    payload = {
        "requests": [
            {
                "model": f"models/{chosen}",
                "content": {"parts": [{"text": document}]},
                "outputDimensionality": DEFAULT_DIMENSIONS,
            }
            for document in documents
        ]
    }

    def once_batch() -> list[list[float]]:
        return parse_batch_embeddings(
            http_json(embed_content_url(chosen, batch=True), payload, headers),
            expected_count=len(documents),
        )

    return call_with_backoff(once_batch, sleeper=sleeper)


def chunked(rows: list[Any], size: int) -> Iterable[list[Any]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


def fetch_videos() -> list[dict[str, Any]]:
    path = f"videos?select={urllib.parse.quote(VIDEO_SELECT, safe=',')}&order=id.asc"
    return fetch_paginated_rows(path)


def fetch_transcripts(video_ids: list[str]) -> dict[str, str]:
    texts: dict[str, str] = {}
    if not video_ids:
        return texts
    for batch in chunked(video_ids, 80):
        joined = ",".join(batch)
        path = (
            "video_transcripts?select=video_id,full_text"
            f"&video_id=in.({urllib.parse.quote(joined, safe=',')})"
        )
        for row in fetch_paginated_rows(path):
            video_id = row.get("video_id")
            if video_id:
                texts[str(video_id)] = str(row.get("full_text") or "")
    return texts


def select_pending(
    videos: list[dict[str, Any]],
    transcripts: dict[str, str],
    *,
    ids: list[str] | None,
    limit: int | None,
    force: bool,
    model: str | None = None,
) -> list[dict[str, Any]]:
    wanted = set(ids) if ids else None
    pending: list[dict[str, Any]] = []
    for video in videos:
        video_id = str(video.get("id") or "")
        if not video_id:
            continue
        if wanted is not None and video_id not in wanted:
            continue
        document = format_document(video, transcripts.get(video_id, ""))
        if needs_embedding(video, document, force=force, model=model):
            pending.append({**video, "_document": document})
    pending.sort(
        key=lambda video: (
            0 if video.get("has_transcript") else 1,
            0 if video.get("ai_enriched") else 1,
            str(video.get("id") or ""),
        )
    )
    if limit is not None and limit > 0:
        pending = pending[:limit]
    return pending


def patch_embedding(video_id: str, vector: list[float], digest: str) -> None:
    supabase_request(
        "PATCH",
        f"videos?id=eq.{urllib.parse.quote(video_id)}",
        payload={
            "embedding": vector,
            "embedding_source_hash": digest,
            "embedded_at": utc_now(),
        },
        prefer="return=minimal",
    )


def embed_pending(
    pending: list[dict[str, Any]],
    *,
    batch_size: int = DEFAULT_BATCH,
    model: str | None = None,
    embed_fn=embed_documents,
    patch_fn=patch_embedding,
) -> dict[str, Any]:
    results = {
        "embedded": 0,
        "failed": 0,
        "quotaStopped": False,
        "errors": [],
    }
    chosen = model or embedding_model()
    for batch in chunked(pending, max(1, batch_size)):
        documents = [str(item["_document"]) for item in batch]
        try:
            vectors = embed_fn(documents, model=chosen)
        except QuotaExhausted as exc:
            results["quotaStopped"] = True
            results["errors"].append({"id": batch[0]["id"], "error": str(exc)[:300]})
            print(f"Cuota o rate limit de Gemini. Se detiene el lote: {exc}")
            break
        except Exception as exc:  # noqa: BLE001
            # Fall back to one-by-one so a single bad row does not drop the batch.
            print(f"  lote falló ({exc}); se reintenta video a video")
            vectors = []
            for item in batch:
                try:
                    single = embed_fn([str(item["_document"])], model=chosen)
                    vectors.append(single[0])
                except QuotaExhausted as quota_exc:
                    results["quotaStopped"] = True
                    results["errors"].append({"id": item["id"], "error": str(quota_exc)[:300]})
                    print(f"Cuota o rate limit de Gemini. Se detiene el lote: {quota_exc}")
                    vectors = []
                    break
                except Exception as item_exc:  # noqa: BLE001
                    results["failed"] += 1
                    results["errors"].append({"id": item["id"], "error": str(item_exc)[:300]})
                    print(f"  fallo {item['id']}: {item_exc}")
                    vectors.append(None)
            if results["quotaStopped"]:
                break
        if results["quotaStopped"]:
            break
        for item, vector in zip(batch, vectors):
            if not vector:
                continue
            try:
                patch_fn(str(item["id"]), vector, source_hash(str(item["_document"]), model=chosen))
            except Exception as exc:  # noqa: BLE001
                results["failed"] += 1
                results["errors"].append({"id": item["id"], "error": str(exc)[:300]})
                print(f"  no se pudo guardar {item['id']}: {exc}")
                continue
            results["embedded"] += 1
            print(f"  embed {item['id']} · {(item.get('title') or '')[:80]}")
    return results


def parse_ids(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    return [item.strip() for item in raw.split(",") if item.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description="Genera embeddings Gemini para búsqueda híbrida")
    parser.add_argument("--limit", type=int, default=None, help="Tope de videos a embeber. 0 = todos los pendientes")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH)
    parser.add_argument("--ids", type=str, default=None)
    parser.add_argument("--force", action="store_true", help="Reembebe aunque el hash no haya cambiado")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not supabase_configured():
        print("SUPABASE_URL o SUPABASE_SERVICE_ROLE_KEY no están definidas. Se omite el embedding.")
        return 0
    if not embedding_configured() and not args.dry_run:
        print("GEMINI_API_KEY / LLM_API_KEY no está configurada. Se omite el embedding.")
        return 0

    try:
        videos = fetch_videos()
        transcript_ids = [str(video["id"]) for video in videos if video.get("id") and video.get("has_transcript")]
        transcripts = fetch_transcripts(transcript_ids)
    except Exception as exc:  # noqa: BLE001
        print(f"No se pudieron leer videos en Supabase (¿migración 003 aplicada?): {exc}")
        return 0

    limit = args.limit
    pending = select_pending(
        videos,
        transcripts,
        ids=parse_ids(args.ids),
        limit=None if limit == 0 else limit,
        force=args.force,
    )
    print(
        json.dumps(
            {
                "videos": len(videos),
                "pending": len(pending),
                "model": embedding_model(),
                "dimensions": DEFAULT_DIMENSIONS,
                "supabase": supabase_config()["url"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if args.dry_run:
        print("Dry-run: no se llamó a Gemini ni se escribió en Supabase.")
        return 0
    if not pending:
        print("No hay videos pendientes de embedding.")
        return 0

    results = embed_pending(pending, batch_size=max(1, args.batch_size))
    print(json.dumps({k: v for k, v in results.items() if k != "errors"}, ensure_ascii=False, indent=2))
    if results["errors"]:
        print(json.dumps(results["errors"][:12], ensure_ascii=False, indent=2))
    if results["quotaStopped"]:
        print("Embedding parcial por cuota. El workflow semanal continúa; reintenta en la próxima corrida.")
        return 0
    return 0 if results["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
