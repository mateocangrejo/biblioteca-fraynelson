#!/usr/bin/env python3
"""Fetch a real public slice of @fraynelson and write a classified catalog.

Uses yt-dlp --flat-playlist (no YouTube Data API key) plus the public RSS feed
for recent publish dates. Optional hooks for API v3, LLM classification, and
transcripts are documented in README.md and stubbed in classify.py.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
CATALOG_PATH = ROOT / "public" / "data" / "catalog.json"
CHANNEL_URL = "https://www.youtube.com/@fraynelson"
CHANNEL_ID = "UC8BDeEogqEhK29bVPQeWzKA"
RSS_URL = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"

# Playlists that help the prototype cover formats, courses, and long-form talks.
PRIORITY_PLAYLIST_HINTS = [
    "exégesis simple",
    "fray nelson te responde",
    "vamos a orar",
    "dkmino",
    "eclesiología",
    "antropología",
    "mariología",
    "carta a los romanos",
    "sanación",
    "cristología",
    "escatología",
    "teología del cuerpo",
    "misterio de dios",
    "razón y fe",
    "al tablero",
    "honestamente",
    "retiro",
    "congreso",
    "curso",
    "mini-curso",
    "miniserie",
    "virtudes",
    "familias",
]

SKIP_PLAYLIST_HINTS = [
    "favoritos",
    "solo audio",
    "música",
    "musica",
    "flauta",
    "cantos",
    "entretenimiento",
    "la gracia del",
    "dkmino - serie completa",
    "digitalgiants",
]

REQUIRED_PLAYLIST_TITLES = [
    "exégesis simple",
    "fray nelson te responde",
    "¡vamos a orar!",
    "vamos a orar",
    "dkmino espiritual",
    "preguntas y respuestas - dkmino",
    "teología básica y catecismo - dkmino",
    "primeros cristianos - dkmino",
    "ciencia y fe - dkmino",
    "historia de la filosofía - dkmino",
    "estudio de la carta a los romanos",
    "eclesiología 2026-ii",
    "mariología básica",
    "antropología filosófica - usta, 2026-i",
]


def run_ytdlp_json(url: str, playlist_end: int | None = None) -> dict[str, Any]:
    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--flat-playlist",
        "--extractor-args",
        "youtube:lang=es",
        "--no-warnings",
        "-J",
    ]
    if playlist_end is not None:
        cmd.extend(["--playlist-end", str(playlist_end)])
    cmd.append(url)
    proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"yt-dlp failed for {url}: {proc.stderr[-800:]}")
    return json.loads(proc.stdout)


def best_thumbnail(entry: dict[str, Any], video_id: str) -> str:
    thumbs = entry.get("thumbnails") or []
    if thumbs:
        ranked = sorted(
            thumbs,
            key=lambda t: (t.get("width") or 0) * (t.get("height") or 0),
            reverse=True,
        )
        url = ranked[0].get("url")
        if url:
            return url.split("?")[0]
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def normalize_entry(entry: dict[str, Any], source: str, order: int | None = None) -> dict[str, Any] | None:
    video_id = entry.get("id")
    title = (entry.get("title") or "").strip()
    if not video_id or not title or title in {"[Deleted video]", "[Private video]"}:
        return None
    duration = entry.get("duration")
    if isinstance(duration, float):
        duration = int(duration)
    views = entry.get("view_count")
    if isinstance(views, float):
        views = int(views)
    return {
        "id": video_id,
        "title": title,
        "duration": duration if isinstance(duration, int) else None,
        "viewCount": views if isinstance(views, int) else None,
        "thumbnail": best_thumbnail(entry, video_id),
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "sources": [source],
        "channelOrder": order,
        "playlistIndex": entry.get("playlist_index") or entry.get("playlist_autonumber"),
    }


def merge_video(catalog: dict[str, dict[str, Any]], item: dict[str, Any]) -> None:
    existing = catalog.get(item["id"])
    if not existing:
        catalog[item["id"]] = item
        return
    for source in item["sources"]:
        if source not in existing["sources"]:
            existing["sources"].append(source)
    if existing.get("duration") is None and item.get("duration") is not None:
        existing["duration"] = item["duration"]
    if existing.get("viewCount") is None and item.get("viewCount") is not None:
        existing["viewCount"] = item["viewCount"]
    if existing.get("channelOrder") is None and item.get("channelOrder") is not None:
        existing["channelOrder"] = item["channelOrder"]
    if item.get("playlistIndex") is not None and existing.get("playlistIndex") is None:
        existing["playlistIndex"] = item["playlistIndex"]
    if (not existing.get("title") or existing["title"].startswith("[")) and item.get("title"):
        existing["title"] = item["title"]


def fetch_rss_dates() -> dict[str, str]:
    req = Request(RSS_URL, headers={"User-Agent": "Mozilla/5.0 BibliotecaFraynelson/1.0"})
    with urlopen(req, timeout=30) as resp:
        xml = resp.read()
    root = ET.fromstring(xml)
    ns = {"atom": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
    dates: dict[str, str] = {}
    for entry in root.findall("atom:entry", ns):
        vid = entry.findtext("yt:videoId", default="", namespaces=ns)
        published = entry.findtext("atom:published", default="", namespaces=ns)
        if vid and published:
            dates[vid] = published
    return dates


def playlist_is_useful(title: str) -> bool:
    lowered = title.lower()
    if any(hint in lowered for hint in SKIP_PLAYLIST_HINTS):
        return False
    return any(hint in lowered for hint in PRIORITY_PLAYLIST_HINTS)


def fetch_slice(args: argparse.Namespace) -> dict[str, Any]:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    videos: dict[str, dict[str, Any]] = {}
    playlists_meta: list[dict[str, Any]] = []

    print(f"Fetching {args.videos} recent videos…")
    recent = run_ytdlp_json(f"{CHANNEL_URL}/videos", args.videos)
    (RAW_DIR / "videos.json").write_text(json.dumps(recent, ensure_ascii=False), encoding="utf-8")
    for idx, entry in enumerate(recent.get("entries") or []):
        item = normalize_entry(entry, "videos", order=idx)
        if item:
            merge_video(videos, item)

    print(f"Fetching {args.shorts} shorts…")
    shorts = run_ytdlp_json(f"{CHANNEL_URL}/shorts", args.shorts)
    (RAW_DIR / "shorts.json").write_text(json.dumps(shorts, ensure_ascii=False), encoding="utf-8")
    for idx, entry in enumerate(shorts.get("entries") or []):
        item = normalize_entry(entry, "shorts", order=None)
        if item:
            if item["duration"] is None:
                item["duration"] = 45
            merge_video(videos, item)

    print(f"Fetching {args.streams} streams…")
    streams = run_ytdlp_json(f"{CHANNEL_URL}/streams", args.streams)
    (RAW_DIR / "streams.json").write_text(json.dumps(streams, ensure_ascii=False), encoding="utf-8")
    for entry in streams.get("entries") or []:
        item = normalize_entry(entry, "streams")
        if item:
            merge_video(videos, item)

    print("Fetching playlist index…")
    playlists = run_ytdlp_json(f"{CHANNEL_URL}/playlists")
    (RAW_DIR / "playlists.json").write_text(json.dumps(playlists, ensure_ascii=False), encoding="utf-8")

    required = []
    useful = []
    seen_ids: set[str] = set()
    for entry in playlists.get("entries") or []:
        pid = entry.get("id")
        title = (entry.get("title") or "").strip()
        if not pid or not title:
            continue
        playlists_meta.append({"id": pid, "title": title, "url": f"https://www.youtube.com/playlist?list={pid}"})
        lowered = title.lower()
        if any(req == lowered or req in lowered for req in REQUIRED_PLAYLIST_TITLES):
            required.append((pid, title))
            seen_ids.add(pid)
        elif playlist_is_useful(title):
            useful.append((pid, title))

    selected = required + [item for item in useful if item[0] not in seen_ids]
    selected = selected[: max(args.playlists, len(required))]
    print(f"Fetching {len(selected)} thematic playlists…")
    playlist_videos: dict[str, list[dict[str, Any]]] = {}
    for i, (pid, title) in enumerate(selected, start=1):
        if len(videos) >= args.max_videos and i > len(required):
            break
        print(f"  [{i}/{len(selected)}] {title}")
        try:
            payload = run_ytdlp_json(f"https://www.youtube.com/playlist?list={pid}", args.playlist_end)
        except Exception as exc:  # noqa: BLE001
            print(f"    skip ({exc})")
            continue
        members = []
        for entry in payload.get("entries") or []:
            item = normalize_entry(entry, f"playlist:{pid}")
            if not item:
                continue
            item["playlistIndex"] = entry.get("playlist_index") or len(members) + 1
            merge_video(videos, item)
            members.append({"id": item["id"], "index": item["playlistIndex"], "title": item["title"]})
        playlist_videos[pid] = members
        time.sleep(0.15)

    print("Enriching recent publish dates from RSS…")
    try:
        rss_dates = fetch_rss_dates()
    except Exception as exc:  # noqa: BLE001
        print(f"  RSS unavailable: {exc}")
        rss_dates = {}

    fetched_at = datetime.now(timezone.utc).isoformat()
    raw = {
        "fetchedAt": fetched_at,
        "channel": {
            "id": CHANNEL_ID,
            "handle": "@fraynelson",
            "title": recent.get("channel") or "fraynelson",
            "url": CHANNEL_URL,
            "subscriberCount": recent.get("channel_follower_count"),
            "description": recent.get("description"),
        },
        "videos": list(videos.values()),
        "playlists": playlists_meta,
        "playlistVideos": playlist_videos,
        "rssDates": rss_dates,
    }
    (RAW_DIR / "catalog-raw.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    print(f"Fetched {len(videos)} unique videos.")
    return raw


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest public @fraynelson metadata")
    parser.add_argument("--videos", type=int, default=520)
    parser.add_argument("--shorts", type=int, default=70)
    parser.add_argument("--streams", type=int, default=50)
    parser.add_argument("--playlists", type=int, default=42)
    parser.add_argument("--playlist-end", type=int, default=40)
    parser.add_argument("--max-videos", type=int, default=1000)
    parser.add_argument("--from-raw", action="store_true", help="Reuse data/raw/catalog-raw.json")
    args = parser.parse_args()

    if args.from_raw:
        raw = json.loads((RAW_DIR / "catalog-raw.json").read_text(encoding="utf-8"))
    else:
        raw = fetch_slice(args)

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from classify import build_catalog

    catalog = build_catalog(raw)
    CATALOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CATALOG_PATH.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {CATALOG_PATH} ({catalog['stats']['videos']} videos).")


if __name__ == "__main__":
    main()
