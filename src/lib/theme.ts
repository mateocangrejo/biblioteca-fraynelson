export type ThemeId = "dark" | "light";

export const THEME_STORAGE_KEY = "biblioteca-fraynelson-theme";

export function loadTheme(): ThemeId {
  try {
    const stored = localStorage.getItem(THEME_STORAGE_KEY);
    if (stored === "light" || stored === "dark") return stored;
  } catch {
    // Private mode can block storage; default to the cinematic dark theme.
  }
  return "dark";
}

export function applyTheme(theme: ThemeId): void {
  document.documentElement.dataset.theme = theme;
  document.documentElement.style.colorScheme = theme;
}

export function saveTheme(theme: ThemeId): void {
  try {
    localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // Ignore quota or private-mode failures; the session still switches in memory.
  }
}
