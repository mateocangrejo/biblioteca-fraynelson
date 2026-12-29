from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from classify_llm import (  # noqa: E402
    FatalLLMError,
    LLMHttpError,
    QuotaExhausted,
    RequestPacer,
    backoff_seconds,
    classify_batch,
    classify_exit_code,
    classify_video,
    default_request_delay,
    is_daily_quota_exhausted,
    load_remote_skip_ids,
    main,
    parse_retry_after,
    select_videos,
)

SUCCESS_PAYLOAD = {
    "summary": "Primera frase de prueba. Segunda frase de prueba.",
    "topics": ["biblia"],
    "subtopics": ["Evangelio"],
    "scriptureRefs": ["Mateo 5"],
    "keyTakeaways": ["Escuchar la Palabra.", "Ponerla en práctica."],
}
SUCCESS_JSON = json.dumps(SUCCESS_PAYLOAD)

VIDEO = {
    "id": "vid-1",
    "title": "Exégesis de prueba",
    "formatLabel": "Exégesis Simple",
    "seriesTitle": None,
    "topicLabels": ["Biblia y Exégesis"],
    "duration": 1200,
    "topics": ["biblia"],
    "isShort": False,
}


def test_parse_retry_after_header_and_gemini_body() -> None:
    assert parse_retry_after({"Retry-After": "17"}) == 17.0
    delay = parse_retry_after({}, 'Please retry in 32.5s. {"retryDelay": "21s"}')
    assert delay == 21.0
    assert parse_retry_after({}, "Please retry in 8s") == 8.0


def test_backoff_honors_retry_after_and_caps() -> None:
    assert backoff_seconds(0, retry_after=12) == 12
    assert backoff_seconds(0) == 2
    assert backoff_seconds(3) == 16
    assert backoff_seconds(8) == 60
    assert backoff_seconds(1, retry_after=90) == 60


def test_daily_quota_detection() -> None:
    body = (
        'Quota exceeded for metric: generate_content_free_tier_requests, '
        "quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier"
    )
    assert is_daily_quota_exhausted(429, body) is True
    assert is_daily_quota_exhausted(429, "RPM exceeded", retry_after=15) is False
    assert is_daily_quota_exhausted(429, "slow down", retry_after=180) is True
    assert is_daily_quota_exhausted(503, body) is False


def test_gemini_default_delay() -> None:
    assert default_request_delay("https://generativelanguage.googleapis.com/v1beta/openai") == 12.0
    assert default_request_delay("https://api.openai.com/v1") == 0.0


def test_classify_video_retries_429_then_succeeds(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    calls = {"n": 0}
    sleeps: list[float] = []

    def fake_call(_messages, timeout=90):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 1:
            raise LLMHttpError(429, "RPM exceeded", retry_after=7)
        return SUCCESS_JSON

    monkeypatch.setattr("classify_llm.call_llm", fake_call)
    monkeypatch.setattr("classify_llm.time.sleep", lambda seconds: sleeps.append(seconds))
    monkeypatch.setattr("classify_llm.transcript_excerpt", lambda video_id: "")
    payload = classify_video(VIDEO, retries=3)
    assert payload["videoId"] == "vid-1"
    assert payload["summary"].startswith("Primera frase")
    assert calls["n"] == 2
    assert sleeps == [7]


def test_classify_video_does_not_retry_fatal_401(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    calls = {"n": 0}

    def fake_call(_messages, timeout=90):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        raise LLMHttpError(401, "invalid api key")

    monkeypatch.setattr("classify_llm.call_llm", fake_call)
    monkeypatch.setattr("classify_llm.transcript_excerpt", lambda video_id: "")
    monkeypatch.setattr("classify_llm.time.sleep", lambda seconds: None)
    with pytest.raises(FatalLLMError):
        classify_video(VIDEO, retries=4)
    assert calls["n"] == 1


def test_classify_video_stops_on_daily_quota(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def fake_call(_messages, timeout=90):  # type: ignore[no-untyped-def]
        raise LLMHttpError(
            429,
            "GenerateRequestsPerDayPerProjectPerModel-FreeTier",
            daily_quota=True,
        )

    monkeypatch.setattr("classify_llm.call_llm", fake_call)
    monkeypatch.setattr("classify_llm.transcript_excerpt", lambda video_id: "")
    with pytest.raises(QuotaExhausted):
        classify_video(VIDEO, retries=4)


def test_classify_batch_stops_remaining_after_quota(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    attempted: list[str] = []

    def fake_classify(video, retries=4, pacer=None, stop_event=None):  # type: ignore[no-untyped-def]
        attempted.append(video["id"])
        if video["id"] == "keep":
            return {**SUCCESS_PAYLOAD, "videoId": "keep"}
        raise QuotaExhausted(f"{video['id']}: HTTP 429 daily quota")

    written: list[str] = []
    monkeypatch.setattr("classify_llm.classify_video", fake_classify)
    monkeypatch.setattr("classify_llm.load_llm_cache", lambda video_id: None)
    monkeypatch.setattr("classify_llm.write_cache", lambda payload: written.append(payload["videoId"]))
    videos = [
        {"id": "keep", "duration": 10},
        {"id": "quota", "duration": 9},
        {"id": "later-a", "duration": 8},
        {"id": "later-b", "duration": 7},
    ]
    results = classify_batch(videos, concurrency=1, delay=0)
    assert attempted == ["keep", "quota"]
    assert written == ["keep"]
    assert results["classified"] == 1
    assert results["failed"] == 1
    assert results["deferred"] == 2
    assert results["quotaExhausted"] is True
    assert classify_exit_code(results) == 0


def test_classify_batch_partial_503_still_exit_zero(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def fake_classify(video, retries=4, pacer=None, stop_event=None):  # type: ignore[no-untyped-def]
        if video["id"] == "ok":
            return {**SUCCESS_PAYLOAD, "videoId": "ok"}
        raise RuntimeError(f"{video['id']}: HTTP 503 high demand")

    monkeypatch.setattr("classify_llm.classify_video", fake_classify)
    monkeypatch.setattr("classify_llm.load_llm_cache", lambda video_id: None)
    monkeypatch.setattr("classify_llm.write_cache", lambda payload: None)
    results = classify_batch(
        [{"id": "ok"}, {"id": "busy"}],
        concurrency=1,
        delay=0,
    )
    assert results["classified"] == 1
    assert results["failed"] == 1
    assert results["fatal"] is False
    assert classify_exit_code(results) == 0


def test_classify_batch_fatal_auth_sets_exit_one(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    attempted: list[str] = []

    def fake_classify(video, retries=4, pacer=None, stop_event=None):  # type: ignore[no-untyped-def]
        attempted.append(video["id"])
        raise FatalLLMError(f"{video['id']}: HTTP 401 invalid key")

    monkeypatch.setattr("classify_llm.classify_video", fake_classify)
    monkeypatch.setattr("classify_llm.load_llm_cache", lambda video_id: None)
    results = classify_batch([{"id": "a"}, {"id": "b"}], concurrency=1, delay=0)
    assert attempted == ["a"]
    assert results["fatal"] is True
    assert results["deferred"] == 1
    assert classify_exit_code(results) == 1


def test_load_remote_skip_ids_without_supabase(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("VITE_SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    assert load_remote_skip_ids(enabled=True) == set()
    assert load_remote_skip_ids(enabled=False) == set()


def test_load_remote_skip_ids_reads_supabase(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "service-role")
    monkeypatch.setattr(
        "sync_supabase.fetch_remote_ai_enriched_state",
        lambda: {"I0-aN7ZB27s": True, "sEFBvSg1Hh8": True, "mUepSYZg1R8": False},
    )
    monkeypatch.setattr("classify_llm.has_usable_transcript", lambda video_id: video_id == "mUepSYZg1R8")
    assert load_remote_skip_ids(enabled=True) == {"I0-aN7ZB27s", "sEFBvSg1Hh8"}


def test_select_videos_prefers_newly_published(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr("classify_llm.load_llm_cache", lambda video_id: None)
    monkeypatch.setattr("classify_llm.load_transcript", lambda video_id: None)
    catalog = {
        "videos": [
            {"id": "old", "publishedAt": "2024-01-01T00:00:00Z", "duration": 4000, "isShort": False},
            {"id": "new", "publishedAt": "2026-12-28T00:00:00Z", "duration": 100, "isShort": False},
        ]
    }
    selected = select_videos(catalog, ids=None, limit=1, force=False, skip_ids=set())
    assert [video["id"] for video in selected] == ["new"]


def test_main_partial_failure_rebuilds_and_returns_zero(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(
        json.dumps({"stats": {"videos": 1}, "videos": [VIDEO]}),
        encoding="utf-8",
    )
    rebuilt = {"called": False}

    def fake_rebuild(catalog):  # type: ignore[no-untyped-def]
        rebuilt["called"] = True
        return catalog

    monkeypatch.setattr("classify_llm.CATALOG_PATH", catalog_path)
    monkeypatch.setattr("classify_llm.llm_configured", lambda: True)
    monkeypatch.setattr("classify_llm.load_remote_skip_ids", lambda enabled: set())
    monkeypatch.setattr("classify_llm.load_llm_cache", lambda video_id: None)
    monkeypatch.setattr(
        "classify_llm.classify_batch",
        lambda *args, **kwargs: {
            "classified": 1,
            "skipped": 0,
            "failed": 1,
            "deferred": 0,
            "errors": [{"id": "vid-2", "error": "HTTP 429"}],
            "fatal": False,
            "quotaExhausted": True,
        },
    )
    monkeypatch.setattr("classify_llm.rebuild_catalog_from_cache", fake_rebuild)
    monkeypatch.setattr(sys, "argv", ["classify_llm.py", "--limit", "25", "--rebuild-catalog"])
    assert main() == 0
    assert rebuilt["called"] is True


def test_main_fatal_error_returns_one_after_rebuild(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(
        json.dumps({"stats": {"videos": 1}, "videos": [VIDEO]}),
        encoding="utf-8",
    )
    rebuilt = {"called": False}

    def fake_rebuild(catalog):  # type: ignore[no-untyped-def]
        rebuilt["called"] = True
        return catalog

    monkeypatch.setattr("classify_llm.CATALOG_PATH", catalog_path)
    monkeypatch.setattr("classify_llm.llm_configured", lambda: True)
    monkeypatch.setattr("classify_llm.load_remote_skip_ids", lambda enabled: set())
    monkeypatch.setattr("classify_llm.load_llm_cache", lambda video_id: None)
    monkeypatch.setattr(
        "classify_llm.classify_batch",
        lambda *args, **kwargs: {
            "classified": 0,
            "skipped": 0,
            "failed": 1,
            "deferred": 0,
            "errors": [{"id": "vid-1", "error": "HTTP 401"}],
            "fatal": True,
            "quotaExhausted": False,
        },
    )
    monkeypatch.setattr("classify_llm.rebuild_catalog_from_cache", fake_rebuild)
    monkeypatch.setattr(sys, "argv", ["classify_llm.py", "--rebuild-catalog"])
    assert main() == 1
    assert rebuilt["called"] is True


def test_main_without_supabase_still_selects_local_videos(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(
        json.dumps({"stats": {"videos": 1}, "videos": [VIDEO]}),
        encoding="utf-8",
    )
    seen: dict[str, object] = {}

    def fake_batch(videos, **kwargs):  # type: ignore[no-untyped-def]
        seen["ids"] = [video["id"] for video in videos]
        return {
            "classified": 0,
            "skipped": 0,
            "failed": 0,
            "deferred": 0,
            "errors": [],
            "fatal": False,
            "quotaExhausted": False,
        }

    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("VITE_SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.setattr("classify_llm.CATALOG_PATH", catalog_path)
    monkeypatch.setattr("classify_llm.llm_configured", lambda: True)
    monkeypatch.setattr("classify_llm.load_llm_cache", lambda video_id: None)
    monkeypatch.setattr("classify_llm.classify_batch", fake_batch)
    monkeypatch.setattr(sys, "argv", ["classify_llm.py", "--limit", "5"])
    assert main() == 0
    assert seen["ids"] == ["vid-1"]


def test_request_pacer_waits_between_calls(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    sleeps: list[float] = []
    clock = {"now": 100.0}

    monkeypatch.setattr("classify_llm.time.monotonic", lambda: clock["now"])
    monkeypatch.setattr("classify_llm.time.sleep", lambda seconds: sleeps.append(seconds))
    pacer = RequestPacer(12)
    pacer.wait()
    pacer.wait()
    assert sleeps == [12]
