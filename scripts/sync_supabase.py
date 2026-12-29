#!/usr/bin/env python3
"""Upsert the classified catalog into Supabase over the REST API.

Uses only the Python standard library. Requires SUPABASE_URL and
SUPABASE_SERVICE_ROLE_KEY. `--seed-from-catalog` loads public/data/catalog.json
plus any local transcript JSON files. Incremental upserts keep AI enrichment
and transcript flags that already exist in Supabase when the local catalog
row is not enriched.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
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

from enrichment import load_transcript  # noqa: E402

CATALOG_PATH = ROOT / "public" / "data" / "catalog.json"
TRANSCRIPT_DIRS = (
    ROOT / "data" / "transcripts",
    ROOT / "public" / "data" / "transcripts",
)
DEFAULT_BATCH = 150
DEFAULT_PAGE_SIZE = 1000
EXISTING_VIDEO_SELECT = ",".join(
    (
        "id",
        "ai_enriched",
        "has_transcript",
        "summary",
        "subtopics",
        "scripture_refs",
        "key_takeaways",
        "topics",
        "topic_labels",
        "primary_topic",
        "format",
        "format_label",
        "tags",
        "transcript_language",
        "transcript_auto_generated",
    )
)
AI_PRESERVE_FIELDS = (
    "summary",
    "subtopics",
    "scripture_refs",
    "key_takeaways",
    "ai_enriched",
    "topics",
    "topic_labels",
    "primary_topic",
    "format",
    "format_label",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def supabase_config() -> dict[str, str]:
    url = (os.getenv("SUPABASE_URL") or os.getenv("VITE_SUPABASE_URL") or "").strip().rstrip("/")
    key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    return {"url": url, "key": key}


def supabase_configured() -> bool:
    cfg = supabase_config()
    return bool(cfg["url"] and cfg["key"])


def as_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    return []


def as_text_list(value: Any) -> list[str]:
    return [str(item) for item in as_list(value) if item is not None and str(item).strip()]


def build_format_rows(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for index, item in enumerate(catalog.get("formats") or []):
        if not item.get("id"):
            continue
        rows.append(
            {
                "id": item["id"],
                "label": item.get("label") or item["id"],
                "blurb": item.get("blurb") or "",
                "sort_order": index,
            }
        )
    return rows


def build_topic_rows(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for index, item in enumerate(catalog.get("topics") or []):
        if not item.get("id"):
            continue
        rows.append(
            {
                "id": item["id"],
                "label": item.get("label") or item["id"],
                "blurb": item.get("blurb") or "",
                "sort_order": index,
            }
        )
    return rows


def build_series_rows(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for item in catalog.get("series") or []:
        if not item.get("id"):
            continue
        rows.append(
            {
                "id": item["id"],
                "title": item.get("title") or item["id"],
                "format": item.get("format"),
                "topics": as_text_list(item.get("topics")),
                "cover": item.get("cover"),
                "episode_count": int(item.get("episodeCount") or len(as_list(item.get("videoIds")))),
                "video_ids": as_text_list(item.get("videoIds")),
            }
        )
    return rows


def build_video_row(video: dict[str, Any]) -> dict[str, Any] | None:
    video_id = video.get("id")
    title = video.get("title")
    if not video_id or not title:
        return None
    published = video.get("publishedAt")
    if isinstance(published, str) and len(published) >= 10:
        published = published[:10]
    else:
        published = None
    return {
        "id": video_id,
        "title": title,
        "duration": video.get("duration"),
        "duration_bucket": video.get("durationBucket") or "medios",
        "view_count": video.get("viewCount"),
        "published_at": published,
        "thumbnail": video.get("thumbnail") or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
        "url": video.get("url") or f"https://www.youtube.com/watch?v={video_id}",
        "embed_url": video.get("embedUrl") or f"https://www.youtube.com/embed/{video_id}",
        "format": video.get("format") or "charlas",
        "format_label": video.get("formatLabel") or video.get("format") or "Charlas y Conferencias",
        "topics": as_text_list(video.get("topics")),
        "topic_labels": as_text_list(video.get("topicLabels")),
        "primary_topic": video.get("primaryTopic"),
        "tags": as_text_list(video.get("tags")),
        "series_id": video.get("seriesId"),
        "series_title": video.get("seriesTitle"),
        "episode": video.get("episode"),
        "episode_total": video.get("episodeTotal"),
        "is_short": bool(video.get("isShort")),
        "sources": as_text_list(video.get("sources")),
        "channel_order": video.get("channelOrder"),
        "summary": video.get("summary"),
        "subtopics": as_text_list(video.get("subtopics")),
        "scripture_refs": as_text_list(video.get("scriptureRefs")),
        "key_takeaways": as_text_list(video.get("keyTakeaways")),
        "ai_enriched": bool(video.get("aiEnriched")),
        "has_transcript": bool(video.get("hasTranscript")),
        "transcript_language": video.get("transcriptLanguage"),
        "transcript_auto_generated": video.get("transcriptAutoGenerated"),
    }


def rebuild_video_tags(row: dict[str, Any]) -> list[str]:
    labels: list[str] = []
    if row.get("format_label"):
        labels.append(str(row["format_label"]))
    labels.extend(as_text_list(row.get("topic_labels")))
    if row.get("series_title"):
        labels.append(str(row["series_title"]))
    labels.extend(as_text_list(row.get("subtopics")))
    labels.extend(as_text_list(row.get("scripture_refs")))
    return sorted({label for label in labels if label})


def preserve_remote_enrichment(
    incoming: dict[str, Any],
    existing: dict[str, Any] | None,
) -> dict[str, Any]:
    """Keep remote AI/transcript state when the local catalog row is not enriched.

    Weekly GitHub Actions checkouts start from public/data/catalog.json, which
    does not store prior AI fichas. A naive upsert would therefore write
    ai_enriched=false and empty summaries over videos that previous runs
    already classified in Supabase.
    """
    row = dict(incoming)
    if not existing:
        return row

    preserved_ai = bool(existing.get("ai_enriched")) and not bool(incoming.get("ai_enriched"))
    if preserved_ai:
        for field in AI_PRESERVE_FIELDS:
            if field not in existing:
                continue
            value = existing[field]
            if field in {"subtopics", "scripture_refs", "key_takeaways", "topics", "topic_labels"}:
                row[field] = as_text_list(value)
            else:
                row[field] = value
        row["ai_enriched"] = True
        row["tags"] = rebuild_video_tags(row)

    if bool(existing.get("has_transcript")) and not bool(incoming.get("has_transcript")):
        row["has_transcript"] = True
        if existing.get("transcript_language") is not None:
            row["transcript_language"] = existing.get("transcript_language")
        if existing.get("transcript_auto_generated") is not None:
            row["transcript_auto_generated"] = existing.get("transcript_auto_generated")
    return row


def merge_video_rows_with_remote(
    incoming_rows: list[dict[str, Any]],
    existing_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    return [preserve_remote_enrichment(row, existing_by_id.get(row["id"])) for row in incoming_rows]


def build_video_rows(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for video in catalog.get("videos") or []:
        row = build_video_row(video)
        if not row:
            continue
        payload = find_transcript_payload(row["id"])
        if payload:
            row["has_transcript"] = True
            row["transcript_language"] = payload.get("language") or row.get("transcript_language") or "es"
            row["transcript_auto_generated"] = bool(payload.get("isAutoGenerated"))
        rows.append(row)
    return rows


def find_transcript_payload(video_id: str) -> dict[str, Any] | None:
    for directory in TRANSCRIPT_DIRS:
        payload = load_transcript(video_id, directory)
        if payload:
            return payload
    return None


def build_transcript_row(video_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    segments = payload.get("segments")
    if not isinstance(segments, list) or not segments:
        return None
    return {
        "video_id": video_id,
        "language": payload.get("language") or "es",
        "is_auto_generated": bool(payload.get("isAutoGenerated")),
        "fetched_at": payload.get("fetchedAt"),
        "segments": segments,
        "full_text": payload.get("fullText") or "",
        "updated_at": utc_now(),
    }


def build_transcript_rows(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for video in catalog.get("videos") or []:
        video_id = video.get("id")
        if not video_id:
            continue
        payload = find_transcript_payload(video_id)
        if not payload:
            continue
        row = build_transcript_row(video_id, payload)
        if row:
            rows.append(row)
    return rows


def build_catalog_meta(catalog: dict[str, Any]) -> dict[str, Any]:
    stats = catalog.get("stats") or {}
    return {
        "id": 1,
        "generated_at": catalog.get("generatedAt") or utc_now(),
        "channel": catalog.get("channel")
        or {
            "id": "UC8BDeEogqEhK29bVPQeWzKA",
            "handle": "@fraynelson",
            "title": "fraynelson",
            "url": "https://www.youtube.com/@fraynelson",
        },
        "channel_videos_approx": int(stats.get("channelVideosApprox") or 18500),
    }


def chunked(rows: list[dict[str, Any]], size: int) -> Iterable[list[dict[str, Any]]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


def supabase_request(
    method: str,
    path: str,
    *,
    payload: Any = None,
    prefer: str | None = None,
) -> Any:
    cfg = supabase_config()
    if not cfg["url"] or not cfg["key"]:
        raise RuntimeError("Faltan SUPABASE_URL y SUPABASE_SERVICE_ROLE_KEY")
    url = f"{cfg['url']}/rest/v1/{path.lstrip('/')}"
    headers = {
        "apikey": cfg["key"],
        "Authorization": f"Bearer {cfg['key']}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            body = response.read().decode("utf-8")
            return json.loads(body) if body else None
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Supabase HTTP {exc.code} en {path}: {detail[:500]}") from exc


def upsert_rows(table: str, rows: list[dict[str, Any]], *, conflict: str, batch_size: int) -> int:
    if not rows:
        return 0
    written = 0
    for batch in chunked(rows, batch_size):
        supabase_request(
            "POST",
            f"{table}?on_conflict={urllib.parse.quote(conflict)}",
            payload=batch,
            prefer="resolution=merge-duplicates,return=minimal",
        )
        written += len(batch)
        print(f"  {table}: {written}/{len(rows)}")
    return written


def fetch_paginated_rows(path: str, *, page_size: int = DEFAULT_PAGE_SIZE) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    offset = 0
    size = max(1, page_size)
    separator = "&" if "?" in path else "?"
    while True:
        page_path = f"{path}{separator}limit={size}&offset={offset}"
        payload = supabase_request("GET", page_path)
        if payload is None:
            batch: list[Any] = []
        elif isinstance(payload, list):
            batch = payload
        else:
            raise RuntimeError(f"Supabase devolvió un payload inesperado en {path}")
        rows.extend(item for item in batch if isinstance(item, dict))
        if len(batch) < size:
            break
        offset += size
    return rows


def fetch_existing_video_state(*, page_size: int = DEFAULT_PAGE_SIZE) -> dict[str, dict[str, Any]]:
    path = f"videos?select={urllib.parse.quote(EXISTING_VIDEO_SELECT, safe=',')}&order=id.asc"
    existing: dict[str, dict[str, Any]] = {}
    for row in fetch_paginated_rows(path, page_size=page_size):
        video_id = row.get("id")
        if video_id:
            existing[str(video_id)] = row
    return existing


def fetch_video_ids_where(column: str, *, page_size: int = DEFAULT_PAGE_SIZE) -> set[str]:
    if column not in {"ai_enriched", "has_transcript"}:
        raise ValueError(f"Columna no soportada: {column}")
    if not supabase_configured():
        return set()
    path = f"videos?select=id&{column}=eq.true&order=id.asc"
    return {str(row["id"]) for row in fetch_paginated_rows(path, page_size=page_size) if row.get("id")}


def fetch_remote_ai_enriched_state() -> dict[str, bool]:
    """Return {video_id: has_transcript} for rows already marked ai_enriched.

    classify_llm.py uses has_transcript to keep title-only enrichments eligible
    for an upgrade once a real transcript is available.
    """
    if not supabase_configured():
        return {}
    try:
        path = "videos?select=id,has_transcript&ai_enriched=eq.true&order=id.asc"
        state: dict[str, bool] = {}
        for row in fetch_paginated_rows(path):
            video_id = row.get("id")
            if video_id:
                state[str(video_id)] = bool(row.get("has_transcript"))
        return state
    except Exception as exc:  # noqa: BLE001
        print(f"No se pudieron leer videos ya enriquecidos en Supabase: {exc}")
        return {}


def fetch_remote_ai_enriched_ids() -> set[str]:
    try:
        return fetch_video_ids_where("ai_enriched")
    except Exception as exc:  # noqa: BLE001
        print(f"No se pudieron leer videos ya enriquecidos en Supabase: {exc}")
        return set()


def fetch_remote_transcript_ids() -> set[str]:
    try:
        return fetch_video_ids_where("has_transcript")
    except Exception as exc:  # noqa: BLE001
        print(f"No se pudieron leer transcripciones ya guardadas en Supabase: {exc}")
        return set()


def sync_catalog(catalog: dict[str, Any], *, batch_size: int = DEFAULT_BATCH, skip_transcripts: bool = False) -> dict[str, int]:
    formats = build_format_rows(catalog)
    topics = build_topic_rows(catalog)
    series = build_series_rows(catalog)
    videos = build_video_rows(catalog)
    transcripts = [] if skip_transcripts else build_transcript_rows(catalog)

    incoming_by_id = {row["id"]: row for row in videos}
    existing = fetch_existing_video_state()
    videos = merge_video_rows_with_remote(videos, existing)
    preserved_ai = sum(
        1
        for video_id, remote in existing.items()
        if video_id in incoming_by_id
        and remote.get("ai_enriched")
        and not incoming_by_id[video_id].get("ai_enriched")
    )
    preserved_transcripts = sum(
        1
        for video_id, remote in existing.items()
        if video_id in incoming_by_id
        and remote.get("has_transcript")
        and not incoming_by_id[video_id].get("has_transcript")
    )

    # Videos reference series; insert series first, then attach series_id.
    print(f"Sincronizando {len(videos)} videos hacia Supabase…")
    if existing:
        print(
            f"  Conservando fichas remotas: {preserved_ai} con IA, "
            f"{preserved_transcripts} con transcripción."
        )
    upsert_rows("formats", formats, conflict="id", batch_size=batch_size)
    upsert_rows("topics", topics, conflict="id", batch_size=batch_size)
    upsert_rows("series", series, conflict="id", batch_size=batch_size)
    upsert_rows("videos", videos, conflict="id", batch_size=batch_size)
    if transcripts:
        upsert_rows("video_transcripts", transcripts, conflict="video_id", batch_size=min(batch_size, 40))
    upsert_rows("catalog_meta", [build_catalog_meta(catalog)], conflict="id", batch_size=1)
    return {
        "formats": len(formats),
        "topics": len(topics),
        "series": len(series),
        "videos": len(videos),
        "transcripts": len(transcripts),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Sincroniza el catálogo clasificado con Supabase")
    parser.add_argument("--catalog", type=Path, default=CATALOG_PATH)
    parser.add_argument("--seed-from-catalog", action="store_true", help="Carga catalog.json y transcripciones locales")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH)
    parser.add_argument("--skip-transcripts", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="Construye payloads sin llamar a Supabase")
    args = parser.parse_args()

    if not args.catalog.is_file():
        print(f"No existe {args.catalog}")
        return 1

    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    preview = {
        "formats": len(build_format_rows(catalog)),
        "topics": len(build_topic_rows(catalog)),
        "series": len(build_series_rows(catalog)),
        "videos": len(build_video_rows(catalog)),
        "transcripts": 0 if args.skip_transcripts else len(build_transcript_rows(catalog)),
        "seedFromCatalog": bool(args.seed_from_catalog),
    }
    print(json.dumps(preview, ensure_ascii=False, indent=2))

    if args.dry_run:
        print("Dry-run: no se llamó a Supabase.")
        return 0

    if not supabase_configured():
        print("SUPABASE_URL o SUPABASE_SERVICE_ROLE_KEY no están definidas.")
        print("Se omite la sincronización. El catálogo estático public/data/catalog.json sigue siendo válido.")
        return 0

    try:
        result = sync_catalog(catalog, batch_size=max(1, args.batch_size), skip_transcripts=args.skip_transcripts)
    except Exception as exc:  # noqa: BLE001
        print(f"Falló la sincronización con Supabase: {exc}")
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Sincronización completada.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
