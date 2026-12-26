import type { ThemeId } from "../lib/theme";
import { IconMoon, IconSun } from "./Icons";

export function ThemeToggle({
  theme,
  onToggle,
  compact = false,
}: {
  theme: ThemeId;
  onToggle: () => void;
  compact?: boolean;
}) {
  const nextLabel = theme === "dark" ? "Modo claro" : "Modo oscuro";
  return (
    <button
      type="button"
      className={compact ? "theme-toggle compact" : "theme-toggle"}
      onClick={onToggle}
      aria-pressed={theme === "light"}
      aria-label={`Cambiar a ${nextLabel.toLowerCase()}`}
      title={nextLabel}
    >
      {theme === "dark" ? <IconSun /> : <IconMoon />}
      <span>{theme === "dark" ? "Modo oscuro" : "Modo claro"}</span>
    </button>
  );
}
