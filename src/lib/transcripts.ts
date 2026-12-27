import type { TranscriptFile } from "../types";

const cache = new Map<string, TranscriptFile | null>();

export async function loadTranscript(videoId: string): Promise<TranscriptFile | null> {
  if (cache.has(videoId)) return cache.get(videoId) ?? null;
  try {
    const response = await fetch(`/data/transcripts/${videoId}.json`);
    if (!response.ok) {
      cache.set(videoId, null);
      return null;
    }
    const payload = (await response.json()) as TranscriptFile;
    if (!payload?.segments?.length) {
      cache.set(videoId, null);
      return null;
    }
    cache.set(videoId, payload);
    return payload;
  } catch {
    cache.set(videoId, null);
    return null;
  }
}

export function formatTimestamp(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}
