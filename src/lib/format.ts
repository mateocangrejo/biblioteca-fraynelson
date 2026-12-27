export function formatDuration(seconds: number | null): string {
  if (seconds == null || Number.isNaN(seconds)) return "—";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function formatRuntime(seconds: number): string {
  if (!seconds) return "Duración no disponible";
  const h = Math.floor(seconds / 3600);
  const m = Math.round((seconds % 3600) / 60);
  if (h > 0) return `${h} h ${m} min`;
  return `${m} min`;
}

export function formatViews(views: number | null): string {
  if (views == null) return "Sin dato de vistas";
  if (views >= 1_000_000) return `${(views / 1_000_000).toFixed(1).replace(".0", "")} M vistas`;
  if (views >= 1_000) return `${(views / 1_000).toFixed(1).replace(".0", "")} mil vistas`;
  return `${views} vistas`;
}

export function formatDate(iso: string | null): string {
  if (!iso) return "Fecha no disponible";
  const date = new Date(`${iso}T12:00:00`);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("es-CO", {
    day: "numeric",
    month: "long",
    year: "numeric",
  }).format(date);
}

export function formatNumber(value: number): string {
  return new Intl.NumberFormat("es-CO").format(value);
}

export function fold(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase();
}
