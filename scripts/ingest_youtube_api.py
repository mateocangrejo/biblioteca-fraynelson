#!/usr/bin/env python3
"""Incremental YouTube Data API v3 ingest for @fraynelson.

Uses YOUTUBE_API_KEY to read the channel uploads playlist
(UU8BDeEogqEhK29bVPQeWzKA) and videos.list batches. When the key is missing,
the script exits cleanly so local yt-dlp ingest and the static catalog keep working.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from classify import (  # noqa: E402
    FORMAT_BY_ID,
    FORMATS,
    TOPIC_BY_ID,
    TOPICS,
    detect_format,
    duration_bucket,
    extract_series,
    parse_title_date,
    score_topics,
    slugify,
)
from enrichment import enrich_catalog  # noqa: E402

CATALOG_PATH = ROOT / "public" / "data" / "catalog.json"
CHANNEL_ID = "UC8BDeEogqEhK29bVPQeWzKA"
UPLOADS_PLAYLIST_ID = "UU8BDeEogqEhK29bVPQeWzKA"
API_ROOT = "https://www.googleapis.com/youtube/v3"
ISO_DURATION = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?$"
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def api_key() -> str:
    return (os.getenv("YOUTUBE_API_KEY") or "").strip()


def parse_iso8601_duration(value: str | None) -> int | None:
    if not value:
        return None
    match = ISO_DURATION.fullmatch(value.strip())
    if not match:
        return None
    days = int(match.group("days") or 0)
    hours = int(match.group("hours") or 0)
    minutes = int(match.group("minutes") or 0)
    seconds = int(match.group("seconds") or 0)
    total = days * 86400 + hours * 3600 + minutes * 60 + seconds
    return total if total > 0 else 0


def best_thumbnail(snippet: dict[str, Any], video_id: str) -> str:
    thumbs = snippet.get("thumbnails") or {}
    for key in ("maxres", "standard", "high", "medium", "default"):
        item = thumbs.get(key) or {}
        url = item.get("url")
        if url:
            return str(url).split("?")[0]
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def parse_playlist_item(item: dict[str, Any]) -> dict[str, Any] | None:
    snippet = item.get("snippet") or {}
    content = item.get("contentDetails") or {}
    video_id = content.get("videoId") or (snippet.get("resourceId") or {}).get("videoId")
    title = (snippet.get("title") or "").strip()
    if not video_id or not title or title in {"Deleted video", "Private video"}:
        return None
    published = (content.get("videoPublishedAt") or snippet.get("publishedAt") or "")[:10] or None
    return {
        "id": video_id,
        "title": title,
        "publishedAt": published,
        "thumbnail": best_thumbnail(snippet, video_id),
        "playlistPublishedAt": snippet.get("publishedAt"),
    }


def parse_video_resource(item: dict[str, Any]) -> dict[str, Any] | None:
    video_id = item.get("id")
    snippet = item.get("snippet") or {}
    details = item.get("contentDetails") or {}
    stats = item.get("statistics") or {}
    title = (snippet.get("title") or "").strip()
    if not video_id or not title or title in {"Deleted video", "Private video"}:
        return None
    duration = parse_iso8601_duration(details.get("duration"))
    views_raw = stats.get("viewCount")
    try:
        views = int(views_raw) if views_raw is not None else None
    except (TypeError, ValueError):
        views = None
    published = (snippet.get("publishedAt") or "")[:10] or None
    live = (snippet.get("liveBroadcastContent") or "none") != "none"
    sources = ["videos"]
    if duration is not None and duration <= 60:
        sources = ["shorts"]
    elif live or details.get("duration") == "P0D":
        sources = ["streams"]
    return {
        "id": video_id,
        "title": title,
        "duration": duration,
        "viewCount": views,
        "publishedAt": published,
        "thumbnail": best_thumbnail(snippet, video_id),
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "description": snippet.get("description") or "",
        "tags": list(snippet.get("tags") or []),
        "sources": sources,
        "channelOrder": None,
    }


def youtube_get(path: str, params: dict[str, Any], *, key: str) -> dict[str, Any]:
    query = urllib.parse.urlencode({**params, "key": key})
    request = urllib.request.Request(
        f"{API_ROOT}/{path}?{query}",
        headers={"Accept": "application/json", "User-Agent": "BibliotecaFraynelson/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"YouTube API HTTP {exc.code}: {detail[:400]}") from exc


def fetch_upload_ids(
    *,
    key: str,
    known_ids: set[str],
    max_results: int | None,
    incremental: bool,
) -> list[str]:
    ids: list[str] = []
    page_token = ""
    pages = 0
    while True:
        params: dict[str, Any] = {
            "part": "snippet,contentDetails",
            "playlistId": UPLOADS_PLAYLIST_ID,
            "maxResults": 50,
        }
        if page_token:
            params["pageToken"] = page_token
        payload = youtube_get("playlistItems", params, key=key)
        pages += 1
        stop = False
        for raw in payload.get("items") or []:
            parsed = parse_playlist_item(raw)
            if not parsed:
                continue
            video_id = parsed["id"]
            if incremental and video_id in known_ids:
                stop = True
                break
            if video_id not in ids:
                ids.append(video_id)
            if max_results is not None and len(ids) >= max_results:
                stop = True
                break
        if stop:
            break
        page_token = payload.get("nextPageToken") or ""
        if not page_token:
            break
        if pages > 500:
            break
    return ids


def fetch_video_details(video_ids: list[str], *, key: str) -> list[dict[str, Any]]:
    parsed: list[dict[str, Any]] = []
    for start in range(0, len(video_ids), 50):
        batch = video_ids[start : start + 50]
        payload = youtube_get(
            "videos",
            {"part": "snippet,contentDetails,statistics", "id": ",".join(batch), "maxResults": 50},
            key=key,
        )
        by_id = {item.get("id"): item for item in payload.get("items") or []}
        for video_id in batch:
            raw = by_id.get(video_id)
            if not raw:
                continue
            item = parse_video_resource(raw)
            if item:
                parsed.append(item)
    return parsed


def classify_api_video(item: dict[str, Any], *, channel_order: int | None = None) -> dict[str, Any]:
    title = item["title"]
    duration = item.get("duration")
    sources = list(item.get("sources") or ["videos"])
    is_short = "shorts" in sources or (duration is not None and duration <= 60)
    series_info = extract_series(title)
    series_name = series_info["name"] if series_info else None
    format_id = detect_format(title, sources, duration, series_name)
    topics = score_topics(title, format_id, series_name)
    published = item.get("publishedAt") or parse_title_date(title)
    series_id = slugify(series_name) if series_name else None
    tags = sorted(
        {
            FORMAT_BY_ID[format_id]["label"],
            *[TOPIC_BY_ID[topic]["label"] for topic in topics],
            *([series_name] if series_name else []),
        }
    )
    return {
        "id": item["id"],
        "title": title,
        "duration": duration,
        "durationBucket": duration_bucket(duration, is_short),
        "viewCount": item.get("viewCount"),
        "publishedAt": published,
        "thumbnail": item.get("thumbnail") or f"https://i.ytimg.com/vi/{item['id']}/hqdefault.jpg",
        "url": item.get("url") or f"https://www.youtube.com/watch?v={item['id']}",
        "embedUrl": f"https://www.youtube.com/embed/{item['id']}",
        "format": format_id,
        "formatLabel": FORMAT_BY_ID[format_id]["label"],
        "topics": topics,
        "topicLabels": [TOPIC_BY_ID[topic]["label"] for topic in topics],
        "primaryTopic": topics[0],
        "tags": tags,
        "seriesId": series_id,
        "seriesTitle": series_name,
        "episode": series_info.get("episode") if series_info else None,
        "episodeTotal": series_info.get("total") if series_info else None,
        "isShort": is_short,
        "sources": sources,
        "channelOrder": channel_order if channel_order is not None else item.get("channelOrder"),
    }


def rebuild_series_and_stats(catalog: dict[str, Any]) -> dict[str, Any]:
    videos = list(catalog.get("videos") or [])
    existing_series = {item["id"]: item for item in catalog.get("series") or []}
    buckets: dict[str, dict[str, Any]] = {}

    for series in existing_series.values():
        buckets[series["id"]] = {
            "id": series["id"],
            "title": series["title"],
            "videoIds": [],
            "topics": set(series.get("topics") or []),
            "format": series.get("format") or "cursos-y-series",
        }

    for video in videos:
        series_id = video.get("seriesId")
        series_title = video.get("seriesTitle")
        if not series_id or not series_title:
            continue
        bucket = buckets.setdefault(
            series_id,
            {
                "id": series_id,
                "title": series_title,
                "videoIds": [],
                "topics": set(),
                "format": video.get("format") or "cursos-y-series",
            },
        )
        if video["id"] not in bucket["videoIds"]:
            bucket["videoIds"].append(video["id"])
        bucket["topics"].update(video.get("topics") or [])

    # Preserve playlist episode order when the previous catalog already had it.
    video_by_id = {video["id"]: video for video in videos}
    series_out: list[dict[str, Any]] = []
    for bucket in buckets.values():
        previous_ids = list((existing_series.get(bucket["id"]) or {}).get("videoIds") or [])
        ordered = [video_id for video_id in previous_ids if video_id in video_by_id]
        for video_id in bucket["videoIds"]:
            if video_id not in ordered:
                ordered.append(video_id)
        if any(video_by_id[vid].get("episode") is not None for vid in ordered):
            ordered.sort(
                key=lambda vid: (
                    video_by_id[vid].get("episode") is None,
                    video_by_id[vid].get("episode") or 10**6,
                    previous_ids.index(vid) if vid in previous_ids else 10**6,
                    video_by_id[vid].get("title") or "",
                )
            )
        if len(ordered) < 2:
            only = video_by_id.get(ordered[0]) if ordered else None
            if only and not only.get("episodeTotal") and bucket["id"] not in existing_series:
                only["seriesId"] = None
                only["seriesTitle"] = None
                continue
            if not ordered:
                continue
        series_out.append(
            {
                "id": bucket["id"],
                "title": bucket["title"],
                "videoIds": ordered,
                "episodeCount": len(ordered),
                "topics": sorted(bucket["topics"]),
                "format": bucket["format"],
                "cover": video_by_id[ordered[0]]["thumbnail"] if ordered else "",
            }
        )

    series_out.sort(key=lambda item: (-item["episodeCount"], item["title"].lower()))
    topic_counts = {topic["id"]: 0 for topic in TOPICS}
    format_counts = {fmt["id"]: 0 for fmt in FORMATS}
    for video in videos:
        format_counts[video["format"]] = format_counts.get(video["format"], 0) + 1
        for topic_id in video.get("topics") or []:
            topic_counts[topic_id] = topic_counts.get(topic_id, 0) + 1

    catalog["generatedAt"] = utc_now()
    catalog["videos"] = videos
    catalog["series"] = series_out
    catalog["formats"] = [{**fmt, "count": format_counts.get(fmt["id"], 0)} for fmt in FORMATS]
    catalog["topics"] = [{**topic, "count": topic_counts.get(topic["id"], 0)} for topic in TOPICS]
    stats = catalog.setdefault("stats", {})
    stats["videos"] = len(videos)
    stats["topics"] = len([topic for topic in TOPICS if topic_counts.get(topic["id"])])
    stats["formats"] = len([fmt for fmt in FORMATS if format_counts.get(fmt["id"])])
    stats["series"] = len(series_out)
    stats["channelVideosApprox"] = stats.get("channelVideosApprox") or 18500
    catalog.setdefault(
        "channel",
        {
            "id": CHANNEL_ID,
            "handle": "@fraynelson",
            "title": "fraynelson",
            "url": "https://www.youtube.com/@fraynelson",
        },
    )
    return catalog


def merge_videos(catalog: dict[str, Any], incoming: list[dict[str, Any]]) -> tuple[dict[str, Any], int, int]:
    videos = list(catalog.get("videos") or [])
    by_id = {video["id"]: video for video in videos}
    added = 0
    updated = 0
    for index, item in enumerate(incoming):
        classified = classify_api_video(item, channel_order=index)
        current = by_id.get(classified["id"])
        if current is None:
            videos.insert(0, classified)
            by_id[classified["id"]] = classified
            added += 1
            continue
        changed = False
        for field in ("title", "duration", "viewCount", "publishedAt", "thumbnail", "durationBucket", "isShort"):
            if classified.get(field) is not None and current.get(field) != classified.get(field):
                current[field] = classified[field]
                changed = True
        if classified.get("duration") is not None:
            current["durationBucket"] = duration_bucket(classified.get("duration"), bool(current.get("isShort")))
        if changed:
            updated += 1
    catalog["videos"] = videos
    return catalog, added, updated


def load_catalog(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {
            "generatedAt": utc_now(),
            "channel": {
                "id": CHANNEL_ID,
                "handle": "@fraynelson",
                "title": "fraynelson",
                "url": "https://www.youtube.com/@fraynelson",
            },
            "stats": {"videos": 0, "topics": 0, "formats": 0, "series": 0, "channelVideosApprox": 18500},
            "formats": [{**fmt, "count": 0} for fmt in FORMATS],
            "topics": [{**topic, "count": 0} for topic in TOPICS],
            "series": [],
            "videos": [],
        }
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingesta incremental con YouTube Data API v3")
    parser.add_argument("--max-results", type=int, default=50, help="Tope de videos nuevos o de backfill")
    parser.add_argument("--incremental", action="store_true", help="Detenerse al encontrar un ID ya conocido")
    parser.add_argument("--backfill", action="store_true", help="Seguir paginando aunque el ID ya exista")
    parser.add_argument("--catalog", type=Path, default=CATALOG_PATH)
    parser.add_argument("--dry-run", action="store_true", help="No escribe el catálogo")
    args = parser.parse_args()

    key = api_key()
    if not key:
        print("YOUTUBE_API_KEY no está definida. Se omite la ingesta por API y se conserva el catálogo actual.")
        print("En local puedes seguir usando: python3 scripts/ingest.py")
        return 0

    catalog = load_catalog(args.catalog)
    known_ids = {video["id"] for video in catalog.get("videos") or [] if video.get("id")}
    incremental = args.incremental or not args.backfill
    max_results = None if args.max_results <= 0 else args.max_results
    print(
        f"YouTube API · canal {CHANNEL_ID} · conocidos {len(known_ids)} · "
        f"{'incremental' if incremental else 'backfill'} · max {max_results or 'sin tope'}"
    )

    try:
        upload_ids = fetch_upload_ids(
            key=key,
            known_ids=known_ids,
            max_results=max_results,
            incremental=incremental,
        )
        details = fetch_video_details(upload_ids, key=key) if upload_ids else []
    except Exception as exc:  # noqa: BLE001
        print(f"No se pudo consultar YouTube Data API: {exc}")
        return 1

    catalog, added, updated = merge_videos(catalog, details)
    catalog = rebuild_series_and_stats(catalog)
    catalog = enrich_catalog(catalog)
    print(json.dumps({"fetched": len(details), "added": added, "updated": updated, "videos": catalog["stats"]["videos"]}, indent=2))

    if args.dry_run:
        print("Dry-run: no se escribió el catálogo.")
        return 0

    args.catalog.parent.mkdir(parents=True, exist_ok=True)
    args.catalog.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Catálogo actualizado: {args.catalog}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
