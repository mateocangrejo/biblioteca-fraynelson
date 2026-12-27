from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from ingest_youtube_api import (  # noqa: E402
    classify_api_video,
    merge_videos,
    parse_iso8601_duration,
    parse_playlist_item,
    parse_video_resource,
    rebuild_series_and_stats,
)


def test_parse_iso8601_duration() -> None:
    assert parse_iso8601_duration("PT1H2M3S") == 3723
    assert parse_iso8601_duration("PT45S") == 45
    assert parse_iso8601_duration("PT15M") == 900
    assert parse_iso8601_duration("P1DT2H") == 93600
    assert parse_iso8601_duration("not-a-duration") is None
    assert parse_iso8601_duration(None) is None


def test_parse_playlist_item_skips_deleted() -> None:
    parsed = parse_playlist_item(
        {
            "snippet": {
                "title": "La Gracia de Dios · 2026/12/26",
                "publishedAt": "2026-12-26T11:00:00Z",
                "resourceId": {"videoId": "abc123xyz01"},
                "thumbnails": {"high": {"url": "https://i.ytimg.com/vi/abc123xyz01/hqdefault.jpg"}},
            },
            "contentDetails": {"videoId": "abc123xyz01", "videoPublishedAt": "2026-12-26T11:00:00Z"},
        }
    )
    assert parsed is not None
    assert parsed["id"] == "abc123xyz01"
    assert parsed["publishedAt"] == "2026-12-26"
    assert parse_playlist_item({"snippet": {"title": "Private video"}, "contentDetails": {"videoId": "zzz"}}) is None


def test_parse_video_resource_maps_stats_and_duration() -> None:
    parsed = parse_video_resource(
        {
            "id": "kOSs6hjH-4g",
            "snippet": {
                "title": "Homilía en la Fiesta de San Esteban",
                "publishedAt": "2026-12-26T15:00:00Z",
                "thumbnails": {"high": {"url": "https://i.ytimg.com/vi/kOSs6hjH-4g/hqdefault.jpg"}},
                "liveBroadcastContent": "none",
            },
            "contentDetails": {"duration": "PT32M10S"},
            "statistics": {"viewCount": "1520"},
        }
    )
    assert parsed is not None
    assert parsed["duration"] == 1930
    assert parsed["viewCount"] == 1520
    assert parsed["publishedAt"] == "2026-12-26"
    classified = classify_api_video(parsed, channel_order=0)
    assert classified["format"] == "homilias"
    assert classified["embedUrl"].endswith("kOSs6hjH-4g")
    assert "santos" in classified["topics"]


def test_merge_videos_adds_new_and_updates_views() -> None:
    catalog = {
        "videos": [
            {
                "id": "oldvideo001",
                "title": "Video previo",
                "duration": 100,
                "durationBucket": "cortos",
                "viewCount": 10,
                "publishedAt": "2026-01-01",
                "thumbnail": "https://i.ytimg.com/vi/oldvideo001/hqdefault.jpg",
                "format": "charlas",
                "formatLabel": "Charlas y Conferencias",
                "topics": ["teologia"],
                "topicLabels": ["Teología y Doctrina"],
                "primaryTopic": "teologia",
                "tags": [],
                "seriesId": None,
                "seriesTitle": None,
                "episode": None,
                "episodeTotal": None,
                "isShort": False,
                "sources": ["videos"],
                "channelOrder": 4,
            }
        ],
        "series": [],
        "stats": {},
    }
    incoming = [
        {
            "id": "oldvideo001",
            "title": "Video previo",
            "duration": 100,
            "viewCount": 99,
            "publishedAt": "2026-01-01",
            "thumbnail": "https://i.ytimg.com/vi/oldvideo001/hqdefault.jpg",
            "url": "https://www.youtube.com/watch?v=oldvideo001",
            "sources": ["videos"],
        },
        {
            "id": "newvideo002",
            "title": "[Eclesiología 1 de 12] La Iglesia",
            "duration": 2400,
            "viewCount": 50,
            "publishedAt": "2026-12-20",
            "thumbnail": "https://i.ytimg.com/vi/newvideo002/hqdefault.jpg",
            "url": "https://www.youtube.com/watch?v=newvideo002",
            "sources": ["videos"],
        },
    ]
    merged, added, updated = merge_videos(catalog, incoming)
    assert added == 1
    assert updated == 1
    ids = [video["id"] for video in merged["videos"]]
    assert "newvideo002" in ids
    previous = next(video for video in merged["videos"] if video["id"] == "oldvideo001")
    assert previous["viewCount"] == 99
    rebuilt = rebuild_series_and_stats(merged)
    assert rebuilt["stats"]["videos"] == 2
