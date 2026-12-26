import type { HistoryEntry, LibraryState } from "../types";

const STORAGE_KEY = "biblioteca-fraynelson-library";
const HISTORY_LIMIT = 24;

export const EMPTY_LIBRARY: LibraryState = {
  saved: [],
  watched: [],
  history: [],
};

function unique(ids: string[]): string[] {
  return [...new Set(ids.filter(Boolean))];
}

export function loadLibrary(): LibraryState {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return EMPTY_LIBRARY;
    const parsed = JSON.parse(raw) as Partial<LibraryState>;
    const history = Array.isArray(parsed.history)
      ? parsed.history
          .filter((entry): entry is HistoryEntry => Boolean(entry && typeof entry.id === "string"))
          .map((entry) => ({ id: entry.id, at: typeof entry.at === "number" ? entry.at : Date.now() }))
      : [];
    return {
      saved: unique(Array.isArray(parsed.saved) ? parsed.saved : []),
      watched: unique(Array.isArray(parsed.watched) ? parsed.watched : []),
      history,
    };
  } catch {
    return EMPTY_LIBRARY;
  }
}

export function saveLibrary(state: LibraryState): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // Ignore quota or private-mode failures; the session still works in memory.
  }
}

export function toggleSaved(state: LibraryState, videoId: string): LibraryState {
  const saved = state.saved.includes(videoId)
    ? state.saved.filter((id) => id !== videoId)
    : [videoId, ...state.saved];
  return { ...state, saved };
}

export function toggleWatched(state: LibraryState, videoId: string): LibraryState {
  const watched = state.watched.includes(videoId)
    ? state.watched.filter((id) => id !== videoId)
    : [videoId, ...state.watched];
  return { ...state, watched };
}

export function recordWatch(state: LibraryState, videoId: string): LibraryState {
  const history = [{ id: videoId, at: Date.now() }, ...state.history.filter((entry) => entry.id !== videoId)].slice(
    0,
    HISTORY_LIMIT,
  );
  return { ...state, history };
}
