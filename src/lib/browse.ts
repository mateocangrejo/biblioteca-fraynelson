import type { Catalog, SeriesInfo, Video } from "../types";
import { seriesEpisodes } from "./search";

export const FEATURED_SERIES_ID = "eclesiologia-2026-ii";

export const HOME_FORMAT_RAILS = [
  { format: "la-gracia", title: "La Gracia — Reflexiones diarias" },
  { format: "te-responde", title: "Fray Nelson te responde" },
  { format: "exegesis-simple", title: "Exégesis Simple" },
] as const;

export const HOME_TOPIC_RAILS = [
  { topic: "sanacion", title: "Sanación Interior" },
  { topic: "biblia", title: "Biblia y Exégesis" },
  { topic: "filosofia", title: "Filosofía y Cultura" },
  { topic: "teologia", title: "Teología y Doctrina" },
] as const;

export const TOPIC_TILE_COLORS: Record<string, string> = {
  oracion: "#8a5a22",
  sanacion: "#1f6b52",
  biblia: "#2a4d8f",
  teologia: "#7a2f4a",
  iglesia: "#4a3d78",
  filosofia: "#1f5d6b",
  familia: "#8a4330",
  santos: "#6d5a1f",
  vocacion: "#2f4a62",
};

export function videosById(catalog: Catalog): Map<string, Video> {
  return new Map(catalog.videos.map((video) => [video.id, video]));
}

export function resolveVideos(catalog: Catalog, ids: string[]): Video[] {
  const byId = videosById(catalog);
  return ids.map((id) => byId.get(id)).filter((video): video is Video => Boolean(video));
}

export function videosForFormat(catalog: Catalog, format: string, limit = 18): Video[] {
  return catalog.videos.filter((video) => video.format === format).slice(0, limit);
}

export function videosForTopic(catalog: Catalog, topic: string, limit = 18): Video[] {
  return catalog.videos.filter((video) => video.topics.includes(topic)).slice(0, limit);
}

export function featuredSeries(catalog: Catalog, limit = 16): SeriesInfo[] {
  return [...catalog.series].sort((a, b) => b.episodeCount - a.episodeCount).slice(0, limit);
}

export function pickHero(catalog: Catalog): { series: SeriesInfo | null; video: Video | null } {
  const series =
    catalog.series.find((item) => item.id === FEATURED_SERIES_ID) ??
    [...catalog.series].sort((a, b) => b.episodeCount - a.episodeCount)[0] ??
    null;
  if (series) {
    const episodes = seriesEpisodes(catalog, series.id);
    return { series, video: episodes[0] ?? null };
  }
  const fallback =
    [...catalog.videos]
      .filter((video) => (video.duration ?? 0) >= 1800)
      .sort((a, b) => (b.viewCount ?? 0) - (a.viewCount ?? 0))[0] ?? catalog.videos[0] ?? null;
  return { series: null, video: fallback };
}

export function seriesRuntimeSeconds(episodes: Video[]): number {
  return episodes.reduce((sum, video) => sum + (video.duration ?? 0), 0);
}
