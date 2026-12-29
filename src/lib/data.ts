import type { Catalog, Filters, SeriesInfo, TranscriptFile, Video } from "../types";
import {
  featuredSeries,
  HOME_FORMAT_RAILS,
  HOME_TOPIC_RAILS,
  pickHero,
  resolveVideos,
  videosForFormat,
  videosForTopic,
} from "./browse";
import { filterVideos, relatedVideos } from "./search";
import { getSupabaseClient, isSupabaseConfigured } from "./supabaseClient";

export const EXPLORE_PAGE_SIZE = 48;

export type DataMode = "static" | "supabase";

export interface SearchPage {
  videos: Video[];
  total: number;
  paginated: boolean;
  semantic?: boolean;
}

export interface HomeSnapshot {
  heroSeries: SeriesInfo | null;
  heroVideo: Video | null;
  featuredSeries: SeriesInfo[];
  formatRails: Record<string, Video[]>;
  topicRails: Record<string, Video[]>;
}

let staticCatalog: Catalog | null = null;
let overviewCatalog: Catalog | null = null;
const videoCache = new Map<string, Video>();

function asVideos(value: unknown): Video[] {
  return Array.isArray(value) ? (value as Video[]) : [];
}

function remember(videos: Video[]): Video[] {
  for (const video of videos) videoCache.set(video.id, video);
  return videos;
}

function catalogFromOverview(payload: Catalog): Catalog {
  return {
    generatedAt: payload.generatedAt,
    channel: payload.channel,
    stats: payload.stats,
    formats: payload.formats ?? [],
    topics: payload.topics ?? [],
    series: payload.series ?? [],
    videos: payload.videos ?? [],
  };
}

export function dataMode(): DataMode {
  return isSupabaseConfigured() ? "supabase" : "static";
}

export async function loadStaticCatalog(): Promise<Catalog> {
  if (staticCatalog) return staticCatalog;
  const response = await fetch("/data/catalog.json");
  if (!response.ok) throw new Error("No se pudo cargar el catálogo.");
  const payload = (await response.json()) as Catalog;
  staticCatalog = payload;
  remember(payload.videos);
  return payload;
}

export async function loadCatalog(): Promise<Catalog> {
  if (!isSupabaseConfigured()) {
    overviewCatalog = await loadStaticCatalog();
    return overviewCatalog;
  }
  const supabase = getSupabaseClient();
  const { data, error } = await supabase.rpc("catalog_overview");
  if (error) throw new Error(error.message || "No se pudo leer el catálogo en Supabase.");
  const catalog = catalogFromOverview(data as Catalog);
  catalog.videos = [];
  overviewCatalog = catalog;
  return catalog;
}

export function currentCatalog(): Catalog | null {
  return overviewCatalog ?? staticCatalog;
}

async function searchVideosLexical(
  filters: Filters,
  page: number,
  pageSize: number,
): Promise<SearchPage> {
  const supabase = getSupabaseClient();
  const { data, error } = await supabase.rpc("search_videos", {
    p_query: filters.query.trim(),
    p_topic: filters.topic || null,
    p_format: filters.format || null,
    p_series: filters.series || null,
    p_duration: filters.duration || null,
    p_enriched: filters.enriched || null,
    p_sort: filters.sort,
    p_limit: pageSize,
    p_offset: page * pageSize,
  });
  if (error) throw new Error(error.message || "No se pudo buscar en el catálogo.");
  const payload = (data ?? {}) as { videos?: Video[]; total?: number };
  const videos = remember(asVideos(payload.videos));
  return { videos, total: payload.total ?? videos.length, paginated: true, semantic: false };
}

async function searchVideosSemantic(
  filters: Filters,
  page: number,
  pageSize: number,
): Promise<SearchPage | null> {
  const query = filters.query.trim();
  if (!query) return null;
  try {
    const response = await fetch("/api/semantic-search", {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json" },
      body: JSON.stringify({
        query,
        topic: filters.topic || null,
        format: filters.format || null,
        series: filters.series || null,
        duration: filters.duration || null,
        enriched: filters.enriched || null,
        sort: filters.sort,
        limit: pageSize,
        offset: page * pageSize,
      }),
    });
    const contentType = response.headers.get("content-type") || "";
    if (!response.ok || !contentType.includes("application/json")) return null;
    const payload = (await response.json()) as { videos?: Video[]; total?: number; semantic?: boolean };
    if (!Array.isArray(payload.videos)) return null;
    const videos = remember(asVideos(payload.videos));
    return {
      videos,
      total: payload.total ?? videos.length,
      paginated: true,
      semantic: payload.semantic !== false,
    };
  } catch {
    return null;
  }
}

export async function searchVideos(
  catalog: Catalog,
  filters: Filters,
  page = 0,
  pageSize = EXPLORE_PAGE_SIZE,
): Promise<SearchPage> {
  if (!isSupabaseConfigured()) {
    const videos = filterVideos(catalog.videos, filters);
    return { videos, total: videos.length, paginated: false, semantic: false };
  }
  if (filters.query.trim()) {
    const semantic = await searchVideosSemantic(filters, page, pageSize);
    if (semantic) return semantic;
  }
  return searchVideosLexical(filters, page, pageSize);
}

export async function loadVideo(videoId: string, catalog?: Catalog | null): Promise<Video | null> {
  const cached = videoCache.get(videoId);
  if (cached) return cached;
  if (!isSupabaseConfigured()) {
    const source = catalog ?? staticCatalog;
    return source?.videos.find((video) => video.id === videoId) ?? null;
  }
  const supabase = getSupabaseClient();
  const { data, error } = await supabase.rpc("get_video", { p_id: videoId });
  if (error) throw new Error(error.message || "No se pudo abrir el video.");
  if (!data) return null;
  const video = data as Video;
  videoCache.set(video.id, video);
  return video;
}

export async function loadVideosByIds(ids: string[], catalog?: Catalog | null): Promise<Video[]> {
  const unique = [...new Set(ids.filter(Boolean))];
  if (!unique.length) return [];
  if (!isSupabaseConfigured()) {
    const source = catalog ?? staticCatalog;
    if (!source) return [];
    return resolveVideos(source, unique);
  }
  const missing = unique.filter((id) => !videoCache.has(id));
  if (missing.length) {
    const supabase = getSupabaseClient();
    const { data, error } = await supabase.rpc("videos_by_ids", { p_ids: missing });
    if (error) throw new Error(error.message || "No se pudieron cargar videos guardados.");
    remember(asVideos(data));
  }
  return unique.map((id) => videoCache.get(id)).filter((video): video is Video => Boolean(video));
}

export async function loadSeriesEpisodes(seriesId: string, catalog: Catalog): Promise<Video[]> {
  if (!isSupabaseConfigured()) {
    const series = catalog.series.find((item) => item.id === seriesId);
    if (!series) return [];
    return resolveVideos(catalog, series.videoIds);
  }
  const supabase = getSupabaseClient();
  const { data, error } = await supabase.rpc("series_episodes", { p_series_id: seriesId });
  if (error) throw new Error(error.message || "No se pudieron cargar los episodios.");
  return remember(asVideos(data));
}

export async function loadRelatedVideos(video: Video, catalog: Catalog, limit = 10): Promise<Video[]> {
  if (!isSupabaseConfigured()) {
    return relatedVideos(catalog, video, limit);
  }
  const supabase = getSupabaseClient();
  const { data, error } = await supabase.rpc("related_videos", { p_video_id: video.id, p_limit: limit });
  if (error) throw new Error(error.message || "No se pudieron cargar videos relacionados.");
  return remember(asVideos(data));
}

export async function loadHomeSnapshot(catalog: Catalog, historyIds: string[], savedIds: string[]): Promise<{
  home: HomeSnapshot;
  continueWatching: Video[];
  saved: Video[];
}> {
  if (!isSupabaseConfigured()) {
    const hero = pickHero(catalog);
    const formatRails: Record<string, Video[]> = {};
    const topicRails: Record<string, Video[]> = {};
    for (const rail of HOME_FORMAT_RAILS) formatRails[rail.format] = videosForFormat(catalog, rail.format);
    for (const rail of HOME_TOPIC_RAILS) topicRails[rail.topic] = videosForTopic(catalog, rail.topic);
    return {
      home: {
        heroSeries: hero.series,
        heroVideo: hero.video,
        featuredSeries: featuredSeries(catalog),
        formatRails,
        topicRails,
      },
      continueWatching: resolveVideos(catalog, historyIds),
      saved: resolveVideos(catalog, savedIds),
    };
  }

  const supabase = getSupabaseClient();
  const { data, error } = await supabase.rpc("home_snapshot");
  if (error) throw new Error(error.message || "No se pudo cargar el inicio.");
  const payload = (data ?? {}) as {
    heroSeries?: SeriesInfo | null;
    heroVideo?: Video | null;
    featuredSeries?: SeriesInfo[];
    formatRails?: Record<string, Video[]>;
    topicRails?: Record<string, Video[]>;
  };
  if (payload.heroVideo) remember([payload.heroVideo]);
  for (const videos of Object.values(payload.formatRails ?? {})) remember(asVideos(videos));
  for (const videos of Object.values(payload.topicRails ?? {})) remember(asVideos(videos));
  const [continueWatching, saved] = await Promise.all([
    loadVideosByIds(historyIds, catalog),
    loadVideosByIds(savedIds, catalog),
  ]);
  return {
    home: {
      heroSeries: payload.heroSeries ?? null,
      heroVideo: payload.heroVideo ?? null,
      featuredSeries: payload.featuredSeries ?? featuredSeries(catalog),
      formatRails: payload.formatRails ?? {},
      topicRails: payload.topicRails ?? {},
    },
    continueWatching,
    saved,
  };
}

export async function loadTranscript(videoId: string): Promise<TranscriptFile | null> {
  if (!isSupabaseConfigured()) {
    try {
      const response = await fetch(`/data/transcripts/${videoId}.json`);
      if (!response.ok) return null;
      const payload = (await response.json()) as TranscriptFile;
      return payload?.segments?.length ? payload : null;
    } catch {
      return null;
    }
  }
  const supabase = getSupabaseClient();
  const { data, error } = await supabase.rpc("get_transcript", { p_video_id: videoId });
  if (error || !data) return null;
  const payload = data as TranscriptFile;
  return payload?.segments?.length ? payload : null;
}
