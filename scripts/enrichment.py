#!/usr/bin/env python3
"""Load cached transcripts and LLM labels, then merge them into the catalog."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TRANSCRIPTS_DIR = ROOT / "data" / "transcripts"
LLM_CACHE_DIR = ROOT / "data" / "llm_cache"
PUBLIC_TRANSCRIPTS_DIR = ROOT / "public" / "data" / "transcripts"
CATALOG_PATH = ROOT / "public" / "data" / "catalog.json"

TOPIC_LABELS = {
    "oracion": "Oración y Espiritualidad",
    "sanacion": "Sanación Interior y Liberación",
    "biblia": "Biblia y Exégesis",
    "teologia": "Teología y Doctrina",
    "iglesia": "Iglesia e Historia",
    "filosofia": "Filosofía y Cultura",
    "familia": "Vida Cristiana y Familia",
    "santos": "Santos y Liturgia",
    "vocacion": "Vocación y Sacerdocio",
}
VALID_TOPICS = set(TOPIC_LABELS)


def transcript_path(video_id: str, directory: Path | None = None) -> Path:
    return (directory or TRANSCRIPTS_DIR) / f"{video_id}.json"


def llm_cache_path(video_id: str, directory: Path | None = None) -> Path:
    return (directory or LLM_CACHE_DIR) / f"{video_id}.json"


def load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def load_transcript(video_id: str, directory: Path | None = None) -> dict[str, Any] | None:
    payload = load_json(transcript_path(video_id, directory))
    if not payload:
        return None
    segments = payload.get("segments")
    if not isinstance(segments, list) or not segments:
        return None
    return payload


def load_llm_cache(video_id: str, directory: Path | None = None) -> dict[str, Any] | None:
    payload = load_json(llm_cache_path(video_id, directory))
    if not payload:
        return None
    if not payload.get("summary") and not payload.get("topics"):
        return None
    return payload


def clean_str_list(values: Any, *, limit: int, max_len: int = 80) -> list[str]:
    if not isinstance(values, list):
        return []
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in values:
        if not isinstance(item, str):
            continue
        text = " ".join(item.split()).strip()
        if not text or len(text) > max_len:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
        if len(cleaned) >= limit:
            break
    return cleaned


def normalize_llm_payload(raw: dict[str, Any], fallback_topics: list[str]) -> dict[str, Any]:
    raw_topics = raw.get("topics") if isinstance(raw.get("topics"), list) else []
    topics = [topic for topic in clean_str_list(raw_topics, limit=12, max_len=32) if topic in VALID_TOPICS][:3]
    if not topics:
        topics = [topic for topic in fallback_topics if topic in VALID_TOPICS][:3] or ["teologia"]

    summary = raw.get("summary")
    summary_text = " ".join(summary.split()).strip() if isinstance(summary, str) else ""

    return {
        "summary": summary_text,
        "topics": topics,
        "subtopics": clean_str_list(raw.get("subtopics"), limit=5, max_len=48),
        "scriptureRefs": clean_str_list(raw.get("scriptureRefs"), limit=12, max_len=40),
        "keyTakeaways": clean_str_list(raw.get("keyTakeaways"), limit=3, max_len=180),
    }


def apply_enrichment(
    video: dict[str, Any],
    *,
    transcript: dict[str, Any] | None = None,
    llm: dict[str, Any] | None = None,
    format_label: str | None = None,
    series_title: str | None = None,
) -> dict[str, Any]:
    """Attach optional AI/transcript fields. Missing cache keeps deterministic labels."""
    fallback_topics = list(video.get("topics") or [])
    if llm:
        normalized = normalize_llm_payload(llm, fallback_topics)
        video["topics"] = normalized["topics"]
        video["topicLabels"] = [TOPIC_LABELS[topic] for topic in normalized["topics"]]
        video["primaryTopic"] = normalized["topics"][0]
        if normalized["summary"]:
            video["summary"] = normalized["summary"]
        if normalized["subtopics"]:
            video["subtopics"] = normalized["subtopics"]
        if normalized["scriptureRefs"]:
            video["scriptureRefs"] = normalized["scriptureRefs"]
        if normalized["keyTakeaways"]:
            video["keyTakeaways"] = normalized["keyTakeaways"]
        video["aiEnriched"] = True
    else:
        video.pop("summary", None)
        video.pop("subtopics", None)
        video.pop("scriptureRefs", None)
        video.pop("keyTakeaways", None)
        video.pop("aiEnriched", None)

    if transcript:
        video["hasTranscript"] = True
        video["transcriptLanguage"] = transcript.get("language") or "es"
        video["transcriptAutoGenerated"] = bool(transcript.get("isAutoGenerated"))
    else:
        video.pop("hasTranscript", None)
        video.pop("transcriptLanguage", None)
        video.pop("transcriptAutoGenerated", None)

    labels = []
    if format_label:
        labels.append(format_label)
    labels.extend(video.get("topicLabels") or [])
    if series_title:
        labels.append(series_title)
    labels.extend(video.get("subtopics") or [])
    labels.extend(video.get("scriptureRefs") or [])
    video["tags"] = sorted({label for label in labels if label})
    return video


def export_public_transcripts(
    video_ids: list[str],
    *,
    source_dir: Path | None = None,
    dest_dir: Path | None = None,
) -> int:
    source = source_dir or TRANSCRIPTS_DIR
    dest = dest_dir or PUBLIC_TRANSCRIPTS_DIR
    exported = 0
    keep = set()
    pending: list[tuple[str, dict[str, Any]]] = []
    for video_id in video_ids:
        payload = load_transcript(video_id, source)
        if not payload:
            continue
        pending.append((video_id, payload))

    if not pending and not dest.exists():
        return 0

    dest.mkdir(parents=True, exist_ok=True)
    for video_id, payload in pending:
        public_payload = {
            "videoId": payload.get("videoId") or video_id,
            "language": payload.get("language") or "es",
            "isAutoGenerated": bool(payload.get("isAutoGenerated")),
            "fetchedAt": payload.get("fetchedAt"),
            "segments": payload.get("segments") or [],
            "fullText": payload.get("fullText") or "",
        }
        (dest / f"{video_id}.json").write_text(
            json.dumps(public_payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        keep.add(f"{video_id}.json")
        exported += 1

    for leftover in dest.glob("*.json"):
        if leftover.name not in keep:
            leftover.unlink()
    return exported


def enrich_catalog(
    catalog: dict[str, Any],
    *,
    transcripts_dir: Path | None = None,
    llm_dir: Path | None = None,
    export_transcripts: bool = True,
) -> dict[str, Any]:
    videos = catalog.get("videos") or []
    ai_count = 0
    transcript_count = 0
    for video in videos:
        video_id = video["id"]
        transcript = load_transcript(video_id, transcripts_dir)
        llm = load_llm_cache(video_id, llm_dir)
        apply_enrichment(
            video,
            transcript=transcript,
            llm=llm,
            format_label=video.get("formatLabel"),
            series_title=video.get("seriesTitle"),
        )
        if video.get("aiEnriched"):
            ai_count += 1
        if video.get("hasTranscript"):
            transcript_count += 1

    if export_transcripts:
        export_public_transcripts([video["id"] for video in videos], source_dir=transcripts_dir)

    stats = catalog.setdefault("stats", {})
    stats["aiEnriched"] = ai_count
    stats["withTranscript"] = transcript_count
    classification = catalog.setdefault("classification", {})
    classification["mode"] = "hybrid" if ai_count else "deterministic"
    classification["aiReady"] = True
    classification["aiEnriched"] = ai_count
    classification["withTranscript"] = transcript_count
    classification["hooks"] = ["LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "transcripts"]
    if ai_count or transcript_count:
        catalog["generatedAt"] = datetime.now(timezone.utc).isoformat()
    return catalog


def copy_tree_if_needed(source: Path, dest: Path) -> None:
    if source.resolve() == dest.resolve():
        return
    dest.mkdir(parents=True, exist_ok=True)
    for path in source.glob("*.json"):
        shutil.copy2(path, dest / path.name)
