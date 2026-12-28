#!/usr/bin/env python3
"""Upsert the classified catalog into Supabase over the REST API.

Uses only the Python standard library. Requires SUPABASE_URL and
SUPABASE_SERVICE_ROLE_KEY. `--seed-from-catalog` loads public/data/catalog.json
plus any local transcript JSON files into a fresh project.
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


def sync_catalog(catalog: dict[str, Any], *, batch_size: int = DEFAULT_BATCH, skip_transcripts: bool = False) -> dict[str, int]:
    formats = build_format_rows(catalog)
    topics = build_topic_rows(catalog)
    series = build_series_rows(catalog)
    videos = build_video_rows(catalog)
    transcripts = [] if skip_transcripts else build_transcript_rows(catalog)

    # Videos reference series; insert series first, then attach series_id.
    print(f"Sincronizando {len(videos)} videos hacia Supabase…")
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
