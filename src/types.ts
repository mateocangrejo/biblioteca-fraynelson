export type DurationBucket = "shorts" | "cortos" | "medios" | "largos";
export type SortKey = "newest" | "longest" | "views";
export type ViewId = "inicio" | "explorar" | "series" | "temas" | "biblioteca";

export interface ChannelInfo {
  id: string;
  handle: string;
  title: string;
  url: string;
  subscriberCount?: number | null;
  description?: string | null;
}

export interface FormatInfo {
  id: string;
  label: string;
  blurb: string;
  count: number;
}

export interface TopicInfo {
  id: string;
  label: string;
  blurb: string;
  count: number;
}

export interface SeriesInfo {
  id: string;
  title: string;
  videoIds: string[];
  episodeCount: number;
  topics: string[];
  format: string;
  cover: string;
}

export interface Video {
  id: string;
  title: string;
  duration: number | null;
  durationBucket: DurationBucket;
  viewCount: number | null;
  publishedAt: string | null;
  thumbnail: string;
  url: string;
  embedUrl: string;
  format: string;
  formatLabel: string;
  topics: string[];
  topicLabels: string[];
  primaryTopic: string;
  tags: string[];
  seriesId: string | null;
  seriesTitle: string | null;
  episode: number | null;
  episodeTotal: number | null;
  isShort: boolean;
  sources: string[];
  channelOrder: number | null;
}

export interface Catalog {
  generatedAt: string;
  channel: ChannelInfo;
  stats: {
    videos: number;
    topics: number;
    formats: number;
    series: number;
    channelVideosApprox: number;
  };
  formats: FormatInfo[];
  topics: TopicInfo[];
  series: SeriesInfo[];
  videos: Video[];
}

export interface Filters {
  query: string;
  topic: string;
  format: string;
  series: string;
  duration: string;
  sort: SortKey;
}

export interface HistoryEntry {
  id: string;
  at: number;
}

export interface LibraryState {
  saved: string[];
  watched: string[];
  history: HistoryEntry[];
}

export interface RouteState {
  view: ViewId;
  videoId: string | null;
  seriesId: string | null;
  topicId: string | null;
}
