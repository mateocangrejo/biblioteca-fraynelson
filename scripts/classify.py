#!/usr/bin/env python3
"""Deterministic, AI-ready classification for the Fray Nelson video catalog.

The default path uses title patterns, playlist membership, duration, and keyword
scores. Optional hooks can later call YouTube Data API descriptions, transcripts,
or an LLM batch classifier without changing the catalog schema.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from enrichment import enrich_catalog, load_llm_cache, load_transcript  # noqa: E402

RAW_PATH = ROOT / "data" / "raw" / "catalog-raw.json"
CATALOG_PATH = ROOT / "public" / "data" / "catalog.json"

FORMATS = [
    {"id": "la-gracia", "label": "La Gracia", "blurb": "Reflexiones diarias para comenzar el día con la Palabra."},
    {"id": "te-responde", "label": "Fray Nelson te responde", "blurb": "Preguntas y respuestas sobre fe, moral y vida cristiana."},
    {"id": "exegesis-simple", "label": "Exégesis Simple", "blurb": "Lectura orante y explicación del Evangelio dominical."},
    {"id": "evangelio-del-dia", "label": "Evangelio del Día", "blurb": "El Evangelio proclamado en latín, español y griego."},
    {"id": "dkmino", "label": "DKmino", "blurb": "Bocados de conocimiento: filosofía, ciencia, teología e historia."},
    {"id": "vamos-a-orar", "label": "Vamos a Orar", "blurb": "Intenciones y escuela breve de oración."},
    {"id": "honestamente", "label": "Honestamente", "blurb": "Comentario de actualidad desde la fe y la razón."},
    {"id": "cursos-y-series", "label": "Cursos y Series", "blurb": "Retiros, cursos y series de varias entregas."},
    {"id": "homilias", "label": "Homilías y Misas", "blurb": "Predicación litúrgica y celebraciones."},
    {"id": "charlas", "label": "Charlas y Conferencias", "blurb": "Conferencias, congresos y enseñanzas temáticas."},
    {"id": "shorts", "label": "Shorts", "blurb": "Piezas breves para el día a día."},
]

TOPICS = [
    {"id": "oracion", "label": "Oración y Espiritualidad", "blurb": "Oración, contemplación, esperanza y camino interior."},
    {"id": "sanacion", "label": "Sanación Interior y Liberación", "blurb": "Heridas, perdón, sanación y libertad del corazón."},
    {"id": "biblia", "label": "Biblia y Exégesis", "blurb": "Escritura, Evangelios y lectura creyente de la Biblia."},
    {"id": "teologia", "label": "Teología y Doctrina", "blurb": "Dogma, sacramentos, cristología y pensamiento católico."},
    {"id": "iglesia", "label": "Iglesia e Historia", "blurb": "Eclesiología, concilios, papado e historia cristiana."},
    {"id": "filosofia", "label": "Filosofía y Cultura", "blurb": "Razón, cultura, ciencia, sociedad y vida intelectual."},
    {"id": "familia", "label": "Vida Cristiana y Familia", "blurb": "Matrimonio, familia, moral cotidiana y discipulado."},
    {"id": "santos", "label": "Santos y Liturgia", "blurb": "Santos, María, fiestas, Adviento, Cuaresma y liturgia."},
    {"id": "vocacion", "label": "Vocación y Sacerdocio", "blurb": "Sacerdocio, vida consagrada, servicio y llamado."},
]

TOPIC_KEYWORDS: dict[str, list[str]] = {
    "oracion": [
        "oracion", "orar", "vamos a orar", "contempla", "adoracion", "espiritual",
        "esperanza", "gracia", "silencio", "retiro", "alma", "corazon", "maná", "mana",
    ],
    "sanacion": [
        "sanacion", "sanar", "sanado", "liberacion", "herida", "perdon", "perdonar",
        "psicolog", "salud mental", "autosabotaje", "memoria", "interior",
    ],
    "biblia": [
        "evangelio", "exegesis", "biblia", "escritura", "mateo", "marcos", "lucas",
        "juan", "apocalipsis", "romanos", "salmo", "palabra de dios", "exégesis",
    ],
    "teologia": [
        "teologia", "doctrina", "cristolog", "escatolog", "trinidad", "eucarist",
        "sacramento", "catecismo", "misterio de dios", "antropologia teolog",
        "juicio", "pecado", "redencion", "gracia santificante",
    ],
    "iglesia": [
        "iglesia", "eclesiolog", "vaticano", "sinodal", "papa", "concilio",
        "cristiandad", "martir", "primeros cristianos", "historia",
    ],
    "filosofia": [
        "filosof", "cultura", "ciencia", "inteligencia artificial", "modernidad",
        "razon y fe", "la razon", "antropolog", "sociedad", "colombia", "honestamente",
        "embrutec",
    ],
    "familia": [
        "familia", "matrimonio", "pareja", "hijo", "noviazgo", "sexualidad",
        "crianza", "vida cristiana", "discipul", "servidor",
    ],
    "santos": [
        "santo", "santa", "san ", "fiesta", "liturgia", "adviento", "cuaresma",
        "navidad", "pascua", "maria", "virgen", "jose", "guadalupe", "solemnidad",
        "homilia", "misa", "novena",
    ],
    "vocacion": [
        "sacerdote", "sacerdotal", "sacerdocio", "vocacion", "religioso",
        "religiosa", "consagrad", "seminar", "dominic",
    ],
}

FORMAT_BY_ID = {item["id"]: item for item in FORMATS}
TOPIC_BY_ID = {item["id"]: item for item in TOPICS}

MONTHS = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}

SERIES_PATTERNS = [
    re.compile(r"\[(?P<name>[^\[\]]+?),\s*(?P<ep>\d+)\s*de\s*(?P<total>\d+)\]", re.I),
    re.compile(r"\[(?P<name>[^\[\]]+?)\s+(?P<ep>\d+)\s*de\s*(?P<total>\d+)\]", re.I),
    re.compile(r"\[(?P<name>[^\[\]]+?),\s*(?P<ep>\d+)\]", re.I),
    re.compile(r"\((?P<name>DKmino)\s+(?P<ep>\d+)\)", re.I),
    re.compile(r"\[(?P<name>Fray Nelson te responde)\s+(?P<ep>\d+)\]", re.I),
    re.compile(r"(?P<name>VAMOS A ORAR)\s*-\s*(?P<ep>\d+)", re.I),
    re.compile(r"(?P<name>Honestamente)\s+(?P<ep>\d+)", re.I),
    re.compile(r"\b(?P<name>DK\d)-\s*(?P<ep>\d+)", re.I),
    re.compile(r"(?P<name>DKmino Espiritual)\s+(?P<ep>\d+)", re.I),
    re.compile(r"(?P<name>Una Novena de Navidad),\s*D[ií]a\s*(?P<ep>\d+)", re.I),
    re.compile(r"parte\s+(?P<ep>\d+)\s+de\s+(?P<total>\d+)", re.I),
]

SKIP_SERIES_NAMES = {
    "dkmino",
    "la gracia",
    "evangelio del dia",
}

DK_SERIES_TITLES = {
    "dk1": "Historia de la Filosofía - DKmino",
    "dk2": "Ciencia y Fe - DKmino",
    "dk3": "Primeros Cristianos - DKmino",
    "dk4": "Teología básica y Catecismo - DKmino",
    "dk5": "Preguntas y Respuestas - DKmino",
}


def fold(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text or "")
    stripped = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    return stripped.lower()


def slugify(text: str) -> str:
    value = fold(text)
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value or "serie"


def parse_title_date(title: str) -> str | None:
    iso = re.search(r"(20\d{2})/(\d{2})/(\d{2})", title)
    if iso:
        return f"{iso.group(1)}-{iso.group(2)}-{iso.group(3)}"
    spoken = re.search(
        r"(\d{1,2})\s+de\s+([a-záéíóú]+)\s+de\s+(20\d{2})",
        title,
        re.I,
    )
    if spoken:
        month = MONTHS.get(fold(spoken.group(2)))
        if month:
            return f"{spoken.group(3)}-{month:02d}-{int(spoken.group(1)):02d}"
    return None


def duration_bucket(duration: int | None, is_short: bool) -> str:
    if is_short or (duration is not None and duration <= 60):
        return "shorts"
    if duration is None:
        return "medios"
    if duration < 15 * 60:
        return "cortos"
    if duration < 45 * 60:
        return "medios"
    return "largos"


def detect_format(
    title: str,
    sources: list[str],
    duration: int | None,
    series_name: str | None,
    playlist_titles: list[str] | None = None,
) -> str:
    t = fold(title)
    playlists = " ".join(fold(name) for name in (playlist_titles or []))
    is_short_source = "shorts" in sources
    if "evangelio del dia" in t:
        return "evangelio-del-dia"
    if "la gracia" in t:
        return "la-gracia"
    if "exegesis simple" in t or "exégesis simple" in title.lower():
        return "exegesis-simple"
    if "fray nelson te responde" in t or "fray nelson te responde" in playlists:
        return "te-responde"
    if "vamos a orar" in t:
        return "vamos-a-orar"
    if "honestamente" in t:
        return "honestamente"
    if "dkmino" in t or "dkmino" in playlists or re.search(r"\bdk\d-\d+", t):
        return "dkmino"
    if "homilia" in t or "santa misa" in t or t.startswith("misa ") or "misa del" in t or "misa de" in t:
        return "homilias"
    if series_name or re.search(r"\d+\s*de\s*\d+", t) or "retiro" in t or "curso" in t or "miniserie" in t:
        return "cursos-y-series"
    if is_short_source or (duration is not None and duration <= 60):
        return "shorts"
    if any(token in t for token in ["congreso", "conferencia", "charla", "clase", "leccion"]):
        return "charlas"
    return "charlas"


def keyword_hit(blob: str, keyword: str) -> bool:
    needle = fold(keyword).strip()
    if not needle:
        return False
    if " " in needle or len(needle) >= 7:
        return needle in blob
    return re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", blob) is not None


def score_topics(title: str, format_id: str, series_name: str | None) -> list[str]:
    blob = fold(" ".join(part for part in [title, series_name or ""] if part))
    scores: dict[str, int] = defaultdict(int)
    for topic_id, keywords in TOPIC_KEYWORDS.items():
        for keyword in keywords:
            if keyword_hit(blob, keyword):
                scores[topic_id] += 2 if len(fold(keyword)) > 6 else 1

    format_boost = {
        "evangelio-del-dia": "biblia",
        "exegesis-simple": "biblia",
        "la-gracia": "oracion",
        "vamos-a-orar": "oracion",
        "honestamente": "filosofia",
        "homilias": "santos",
        "te-responde": "teologia",
        "dkmino": "filosofia",
    }
    if format_id in format_boost:
        scores[format_boost[format_id]] += 3

    if format_id == "la-gracia":
        scores["oracion"] += 1
    if "maria" in blob or "virgen" in blob or "mariolog" in blob:
        scores["santos"] += 2
        scores["teologia"] += 1

    ranked = [topic for topic, score in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0])) if score > 0]
    if not ranked:
        ranked = ["teologia"]
    # Keep the strongest themes without turning every video into a catch-all.
    selected = ranked[:3]
    if format_id in {"evangelio-del-dia", "exegesis-simple"} and "biblia" not in selected:
        selected = ["biblia", *selected][:3]
    return selected


def extract_series(title: str) -> dict[str, Any] | None:
    for pattern in SERIES_PATTERNS:
        match = pattern.search(title)
        if not match:
            continue
        name = (match.groupdict().get("name") or "").strip(" -,:")
        if not name:
            # "parte N de M" without a bracketed name: use the title stem.
            name = re.sub(r"parte\s+\d+\s+de\s+\d+", "", title, flags=re.I).strip(" -,:")
        name = re.sub(r",?\s*(prog\.?|programa|parte)\s*$", "", name, flags=re.I).strip(" -,")
        name = DK_SERIES_TITLES.get(fold(name), name)
        if fold(name) in SKIP_SERIES_NAMES:
            return None
        episode = int(match.group("ep")) if match.groupdict().get("ep") else None
        total = int(match.group("total")) if match.groupdict().get("total") else None
        return {"name": name, "episode": episode, "total": total, "origin": "title"}
    return None


def playlist_series_ok(title: str) -> bool:
    lowered = fold(title)
    if any(skip in lowered for skip in ["la gracia del", "dkmino - serie completa", "favoritos", "exegesis simple", "vamos a orar"]):
        return False
    return True


def llm_classify_batch(videos: list[dict[str, Any]], *, invoke_missing: bool = False) -> list[dict[str, Any]] | None:
    """Load cached LLM labels and, optionally, classify videos that still lack cache.

    Real inference lives in classify_llm.py and talks to any OpenAI-compatible
    Chat Completions API via LLM_API_KEY, LLM_BASE_URL and LLM_MODEL.
    Videos without cache keep the deterministic labels.
    """
    cached: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    for video in videos:
        payload = load_llm_cache(video["id"])
        if payload:
            cached.append({"id": video["id"], **payload})
        else:
            missing.append(video)

    if invoke_missing and missing:
        from classify_llm import classify_batch, llm_configured

        if llm_configured():
            print(f"Clasificando {len(missing)} videos sin cache LLM…")
            classify_batch(missing, concurrency=int(os.getenv("LLM_CONCURRENCY") or 3))
            for video in missing:
                payload = load_llm_cache(video["id"])
                if payload:
                    cached.append({"id": video["id"], **payload})
        else:
            print("LLM solicitado, pero faltan LLM_API_KEY / LLM_BASE_URL. Se usa el clasificador determinista.")

    return cached or None


def youtube_api_enrich(_video_ids: list[str]) -> dict[str, Any]:
    """Optional YouTube Data API v3 hook. Requires YOUTUBE_API_KEY."""
    if not os.getenv("YOUTUBE_API_KEY"):
        return {}
    print("YOUTUBE_API_KEY found: wire videos.list here to refresh descriptions, tags, and stats.")
    return {}


def transcript_hook(video_id: str) -> str | None:
    """Return cached Spanish transcript text when scripts/transcripts.py has fetched it."""
    payload = load_transcript(video_id)
    if not payload:
        return None
    text = payload.get("fullText")
    return text if isinstance(text, str) and text.strip() else None


def build_catalog(raw: dict[str, Any], *, invoke_llm: bool = False) -> dict[str, Any]:
    rss_dates: dict[str, str] = raw.get("rssDates") or {}
    playlist_titles = {p["id"]: p["title"] for p in raw.get("playlists") or []}
    playlist_videos: dict[str, list[dict[str, Any]]] = raw.get("playlistVideos") or {}

    membership: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for pid, members in playlist_videos.items():
        ptitle = playlist_titles.get(pid, pid)
        if not playlist_series_ok(ptitle):
            continue
        for member in members:
            membership[member["id"]].append(
                {
                    "playlistId": pid,
                    "playlistTitle": ptitle,
                    "index": member.get("index"),
                }
            )

    videos_out: list[dict[str, Any]] = []
    series_buckets: dict[str, dict[str, Any]] = {}

    fetched_at = raw.get("fetchedAt") or datetime.now(timezone.utc).isoformat()
    try:
        fetched_dt = datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
    except ValueError:
        fetched_dt = datetime.now(timezone.utc)

    llm_items = llm_classify_batch(raw.get("videos") or [], invoke_missing=invoke_llm)
    llm_by_id = {item["id"]: item for item in (llm_items or []) if item.get("id")}
    youtube_api_enrich([v["id"] for v in raw.get("videos") or []])

    for item in raw.get("videos") or []:
        title = item["title"]
        sources = item.get("sources") or []
        duration = item.get("duration")
        is_short = "shorts" in sources or (isinstance(duration, int) and duration <= 60)
        title_series = extract_series(title)
        playlist_hit = (membership.get(item["id"]) or [None])[0]
        series_name = None
        episode = None
        episode_total = None
        series_id = None

        if playlist_hit:
            series_name = playlist_hit["playlistTitle"]
            episode = (title_series or {}).get("episode") or playlist_hit.get("index")
            episode_total = (title_series or {}).get("total")
        elif title_series:
            series_name = title_series["name"]
            episode = title_series["episode"]
            episode_total = title_series["total"]

        if series_name:
            series_id = slugify(series_name)

        playlist_titles = [hit["playlistTitle"] for hit in membership.get(item["id"], [])]
        format_id = detect_format(title, sources, duration, series_name, playlist_titles)
        topics = score_topics(title, format_id, series_name)
        override = llm_by_id.get(item["id"])
        if override:
            format_id = override.get("format") or format_id
            topics = override.get("topics") or topics

        published = None
        if item["id"] in rss_dates:
            published = rss_dates[item["id"]][:10]
        else:
            published = parse_title_date(title)
        if not published and isinstance(item.get("channelOrder"), int):
            # Approximate recency from the channel uploads tab when no date is present.
            published = (fetched_dt - timedelta(hours=item["channelOrder"] * 8)).date().isoformat()

        tags = sorted({FORMAT_BY_ID[format_id]["label"], *[TOPIC_BY_ID[t]["label"] for t in topics], *( [series_name] if series_name else [] )})
        video = {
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
            "topicLabels": [TOPIC_BY_ID[t]["label"] for t in topics],
            "primaryTopic": topics[0],
            "tags": tags,
            "seriesId": series_id,
            "seriesTitle": series_name,
            "episode": episode,
            "episodeTotal": episode_total,
            "isShort": is_short,
            "sources": sources,
            "channelOrder": item.get("channelOrder"),
        }
        videos_out.append(video)

        if series_id and series_name:
            bucket = series_buckets.setdefault(
                series_id,
                {
                    "id": series_id,
                    "title": series_name,
                    "videoIds": [],
                    "topics": set(),
                    "format": format_id,
                },
            )
            bucket["videoIds"].append(video["id"])
            bucket["topics"].update(topics)

    # Stable series episode order.
    video_by_id = {v["id"]: v for v in videos_out}
    series_out = []
    for bucket in series_buckets.values():
        ids = list(dict.fromkeys(bucket["videoIds"]))
        ids.sort(
            key=lambda vid: (
                video_by_id[vid]["episode"] is None,
                video_by_id[vid]["episode"] or 10**6,
                video_by_id[vid]["title"],
            )
        )
        if len(ids) < 2:
            # Keep singleton detections off the series shelf unless a title declared a total.
            only = video_by_id[ids[0]]
            if not only.get("episodeTotal"):
                only["seriesId"] = None
                only["seriesTitle"] = None
                continue
        series_out.append(
            {
                "id": bucket["id"],
                "title": bucket["title"],
                "videoIds": ids,
                "episodeCount": len(ids),
                "topics": sorted(bucket["topics"]),
                "format": bucket["format"],
                "cover": video_by_id[ids[0]]["thumbnail"],
            }
        )

    series_out.sort(key=lambda s: (-s["episodeCount"], s["title"].lower()))
    videos_out.sort(
        key=lambda v: (
            v.get("channelOrder") is None,
            v["channelOrder"] if v.get("channelOrder") is not None else 10**6,
            v["title"],
        )
    )

    topic_counts = {topic["id"]: 0 for topic in TOPICS}
    format_counts = {fmt["id"]: 0 for fmt in FORMATS}
    for video in videos_out:
        format_counts[video["format"]] = format_counts.get(video["format"], 0) + 1
        for topic_id in video["topics"]:
            topic_counts[topic_id] = topic_counts.get(topic_id, 0) + 1

    catalog = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "channel": raw.get("channel")
        or {
            "id": "UC8BDeEogqEhK29bVPQeWzKA",
            "handle": "@fraynelson",
            "title": "fraynelson",
            "url": "https://www.youtube.com/@fraynelson",
        },
        "stats": {
            "videos": len(videos_out),
            "topics": len([t for t in TOPICS if topic_counts.get(t["id"])]),
            "formats": len([f for f in FORMATS if format_counts.get(f["id"])]),
            "series": len(series_out),
            "channelVideosApprox": 18500,
        },
        "formats": [{**fmt, "count": format_counts.get(fmt["id"], 0)} for fmt in FORMATS],
        "topics": [{**topic, "count": topic_counts.get(topic["id"], 0)} for topic in TOPICS],
        "series": series_out,
        "videos": videos_out,
        "classification": {
            "mode": "deterministic",
            "aiReady": True,
            "hooks": ["YOUTUBE_API_KEY", "LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "transcripts"],
        },
    }
    return enrich_catalog(catalog)


def rebuild_from_catalog(*, invoke_llm: bool = False) -> dict[str, Any]:
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    if invoke_llm:
        llm_classify_batch(catalog.get("videos") or [], invoke_missing=True)
    return enrich_catalog(catalog)


def main() -> None:
    parser = argparse.ArgumentParser(description="Clasifica el catálogo y fusiona cache LLM/transcripciones")
    parser.add_argument("--from-catalog", action="store_true", help="Reenriquece public/data/catalog.json sin data/raw")
    parser.add_argument("--llm", action="store_true", help="Clasifica con LLM los videos que aún no tienen cache")
    args = parser.parse_args()

    if args.from_catalog or not RAW_PATH.exists():
        if not CATALOG_PATH.exists():
            raise SystemExit("No hay data/raw/catalog-raw.json ni public/data/catalog.json")
        if not RAW_PATH.exists():
            print("No está data/raw/catalog-raw.json; se reenriquece el catálogo publicado.")
        catalog = rebuild_from_catalog(invoke_llm=args.llm)
    else:
        raw = json.loads(RAW_PATH.read_text(encoding="utf-8"))
        catalog = build_catalog(raw, invoke_llm=args.llm)

    CATALOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CATALOG_PATH.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(catalog["stats"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
