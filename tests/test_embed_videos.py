from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from embed_videos import (  # noqa: E402
    DEFAULT_DIMENSIONS,
    QuotaExhausted,
    build_searchable_text,
    call_with_backoff,
    embed_pending,
    format_document,
    format_query,
    needs_embedding,
    parse_batch_embeddings,
    parse_embedding_values,
    select_pending,
    source_hash,
    transcript_excerpt,
)


SAMPLE_VIDEO = {
    "id": "abc123",
    "title": "Cómo vivir la paz interior",
    "series_title": "Sanación y Liberación",
    "format_label": "Charlas y Conferencias",
    "topic_labels": ["Sanación Interior y Liberación"],
    "tags": ["paz"],
    "summary": "Una charla sobre la confianza en Dios.",
    "subtopics": ["Consuelo"],
    "scripture_refs": ["Juan 14, 27"],
    "key_takeaways": ["La paz es un don."],
    "has_transcript": True,
    "ai_enriched": True,
    "embedding_source_hash": None,
    "embedded_at": None,
}


def test_build_searchable_text_includes_ficha_and_transcript() -> None:
    text = build_searchable_text(SAMPLE_VIDEO, "Hoy hablaremos del miedo y la esperanza.")
    assert "Cómo vivir la paz interior" in text
    assert "Sanación y Liberación" in text
    assert "Juan 14, 27" in text
    assert "La paz es un don." in text
    assert "miedo y la esperanza" in text


def test_document_and_query_use_embedding_2_task_prefixes() -> None:
    document = format_document(SAMPLE_VIDEO, "extracto")
    assert document.startswith("title: Cómo vivir la paz interior | text:")
    assert format_query("¿cómo manejar la ansiedad?") == "task: search result | query: ¿cómo manejar la ansiedad?"


def test_source_hash_changes_when_transcript_arrives() -> None:
    without = format_document({**SAMPLE_VIDEO, "has_transcript": False}, "")
    with_transcript = format_document(SAMPLE_VIDEO, "nuevo extracto de la homilía")
    assert source_hash(without, model="gemini-embedding-2") != source_hash(with_transcript, model="gemini-embedding-2")


def test_needs_embedding_skips_up_to_date_hash() -> None:
    document = format_document(SAMPLE_VIDEO, "extracto")
    digest = source_hash(document, model="gemini-embedding-2")
    current = {**SAMPLE_VIDEO, "embedding_source_hash": digest, "embedded_at": "2026-12-01T00:00:00Z"}
    assert needs_embedding(current, document, model="gemini-embedding-2") is False
    assert needs_embedding(current, document, force=True, model="gemini-embedding-2") is True
    stale = {**current, "embedding_source_hash": "old"}
    assert needs_embedding(stale, document, model="gemini-embedding-2") is True


def test_select_pending_respects_limit_and_ids() -> None:
    videos = [
        {**SAMPLE_VIDEO, "id": "one", "has_transcript": False, "ai_enriched": False},
        {**SAMPLE_VIDEO, "id": "two"},
        {**SAMPLE_VIDEO, "id": "three", "has_transcript": False},
    ]
    pending = select_pending(videos, {"two": "hola"}, ids=None, limit=1, force=False)
    assert [row["id"] for row in pending] == ["two"]
    selected = select_pending(videos, {}, ids=["three"], limit=None, force=False)
    assert [row["id"] for row in selected] == ["three"]


def test_parse_embedding_values_native_and_rejects_wrong_dims() -> None:
    values = [0.1] * DEFAULT_DIMENSIONS
    assert parse_embedding_values({"embedding": {"values": values}}) == values
    with pytest.raises(ValueError):
        parse_embedding_values({"embedding": {"values": [0.1, 0.2]}})


def test_parse_batch_embeddings_keeps_order() -> None:
    first = [0.1] * DEFAULT_DIMENSIONS
    second = [0.2] * DEFAULT_DIMENSIONS
    parsed = parse_batch_embeddings(
        {"embeddings": [{"values": first}, {"values": second}]},
        expected_count=2,
    )
    assert parsed == [first, second]


def test_call_with_backoff_retries_429_then_succeeds() -> None:
    attempts = {"n": 0}

    def flaky() -> str:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise RuntimeError("HTTP 429: rate limit")
        return "ok"

    sleeps: list[float] = []
    assert call_with_backoff(flaky, retries=4, sleeper=sleeps.append) == "ok"
    assert attempts["n"] == 3
    assert sleeps


def test_call_with_backoff_raises_quota_after_retries() -> None:
    def always_limited() -> None:
        raise RuntimeError("HTTP 429: RESOURCE_EXHAUSTED")

    with pytest.raises(QuotaExhausted):
        call_with_backoff(always_limited, retries=2, sleeper=lambda _seconds: None)


def test_embed_pending_stops_cleanly_on_quota() -> None:
    pending = [
        {**SAMPLE_VIDEO, "id": "one", "_document": "title: a | text: a"},
        {**SAMPLE_VIDEO, "id": "two", "_document": "title: b | text: b"},
    ]

    def boom(_documents, model=None):  # noqa: ANN001
        raise QuotaExhausted("HTTP 429")

    saved: list[str] = []
    results = embed_pending(
        pending,
        batch_size=1,
        embed_fn=boom,
        patch_fn=lambda video_id, _vector, _digest: saved.append(video_id),
    )
    assert results["quotaStopped"] is True
    assert results["embedded"] == 0
    assert saved == []


def test_embed_pending_writes_successful_vectors() -> None:
    pending = [{**SAMPLE_VIDEO, "_document": format_document(SAMPLE_VIDEO, "hola")}]
    vector = [0.01] * DEFAULT_DIMENSIONS
    saved: list[tuple[str, str]] = []

    def fake_embed(documents, model=None):  # noqa: ANN001
        assert documents
        return [vector]

    def fake_patch(video_id: str, embedding: list[float], digest: str) -> None:
        assert embedding == vector
        saved.append((video_id, digest))

    results = embed_pending(pending, embed_fn=fake_embed, patch_fn=fake_patch)
    assert results["embedded"] == 1
    assert results["quotaStopped"] is False
    assert saved[0][0] == "abc123"


def test_transcript_excerpt_keeps_head_and_tail() -> None:
    text = ("inicio " * 400) + ("final " * 400)
    excerpt = transcript_excerpt(text, limit=80)
    assert "inicio" in excerpt
    assert "final" in excerpt
    assert "[…]" in excerpt
