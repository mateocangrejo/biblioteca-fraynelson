import type { Catalog, Filters, Video } from "../types";
import { fold } from "./format";

export const EMPTY_FILTERS: Filters = {
  query: "",
  topic: "",
  format: "",
  series: "",
  duration: "",
  enriched: "",
  sort: "newest",
};

export function videoHaystack(video: Video): string {
  return fold(
    [
      video.title,
      video.formatLabel,
      video.seriesTitle ?? "",
      video.topicLabels.join(" "),
      video.tags.join(" "),
      video.summary ?? "",
      (video.subtopics ?? []).join(" "),
      (video.scriptureRefs ?? []).join(" "),
      (video.keyTakeaways ?? []).join(" "),
    ].join(" "),
  );
}

export function filterVideos(videos: Video[], filters: Filters): Video[] {
  const query = fold(filters.query.trim());
  const tokens = query.split(/\s+/).filter(Boolean);
  const phraseHit = Boolean(query.includes(" ") && videos.some((video) => videoHaystack(video).includes(query)));

  const filtered = videos.filter((video) => {
    if (filters.topic && !video.topics.includes(filters.topic)) return false;
    if (filters.format && video.format !== filters.format) return false;
    if (filters.series && video.seriesId !== filters.series) return false;
    if (filters.duration && video.durationBucket !== filters.duration) return false;
    if (filters.enriched === "ai" && !video.aiEnriched) return false;
    if (filters.enriched === "transcript" && !video.hasTranscript) return false;
    if (tokens.length) {
      const haystack = videoHaystack(video);
      if (phraseHit) {
        if (!haystack.includes(query)) return false;
      } else if (!tokens.every((token) => haystack.includes(token))) {
        return false;
      }
    }
    return true;
  });

  return sortVideos(filtered, filters.sort);
}

export function sortVideos(videos: Video[], sort: Filters["sort"]): Video[] {
  const copy = [...videos];
  if (sort === "longest") {
    copy.sort((a, b) => (b.duration ?? -1) - (a.duration ?? -1));
  } else if (sort === "views") {
    copy.sort((a, b) => (b.viewCount ?? -1) - (a.viewCount ?? -1));
  } else {
    copy.sort((a, b) => {
      const dateCmp = (b.publishedAt ?? "").localeCompare(a.publishedAt ?? "");
      if (dateCmp !== 0) return dateCmp;
      return (a.channelOrder ?? 9999) - (b.channelOrder ?? 9999);
    });
  }
  return copy;
}

export function relatedVideos(catalog: Catalog, video: Video, limit = 8): Video[] {
  const scored = catalog.videos
    .filter((item) => item.id !== video.id)
    .map((item) => {
      let score = 0;
      if (video.seriesId && item.seriesId === video.seriesId) score += 8;
      if (item.format === video.format) score += 3;
      score += item.topics.filter((topic) => video.topics.includes(topic)).length * 2;
      const refs = video.scriptureRefs ?? [];
      if (refs.length) {
        score += (item.scriptureRefs ?? []).filter((ref) => refs.includes(ref)).length * 3;
      }
      return { item, score };
    })
    .filter((row) => row.score > 0)
    .sort((a, b) => b.score - a.score || (b.item.viewCount ?? 0) - (a.item.viewCount ?? 0));
  return scored.slice(0, limit).map((row) => row.item);
}

export function seriesEpisodes(catalog: Catalog, seriesId: string): Video[] {
  const series = catalog.series.find((item) => item.id === seriesId);
  if (!series) return [];
  const byId = new Map(catalog.videos.map((video) => [video.id, video]));
  return series.videoIds.map((id) => byId.get(id)).filter((video): video is Video => Boolean(video));
}
