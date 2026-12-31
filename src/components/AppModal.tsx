import { useState } from "react";
import { ChevronDown, X } from "lucide-react";
import type { AppLaunchMode, LauncherApp, LauncherAppPayload, TargetDisplay } from "../types/api";

interface AppModalProps {
  initial?: LauncherApp | null;
  onClose: () => void;
  onSave: (payload: LauncherAppPayload) => Promise<void>;
}

const ICON_OPTIONS = [
  { value: "clapperboard", label: "Cine / Series" },
  { value: "play-circle", label: "Video / Streaming" },
  { value: "tv", label: "Televisión" },
  { value: "music", label: "Música" },
  { value: "globe", label: "Web" },
  { value: "gamepad-2", label: "Juegos" },
  { value: "terminal", label: "Programa local" },
];

const ACCENT_OPTIONS = ["#0EA5E9", "#10B981", "#8B5CF6", "#F59E0B", "#EC4899", "#38BDF8"];

const SELECT_CLASS =
  "w-full appearance-none rounded-xl border border-border bg-canvas py-2.5 pl-3.5 pr-10 text-sm text-text-primary outline-none transition hover:border-slate-600 focus:border-accent disabled:opacity-50";

const OPTION_CLASS = "bg-[#0F172A] text-slate-100 py-2";

export function AppModal({ initial, onClose, onSave }: AppModalProps) {
  const [name, setName] = useState(initial?.name ?? "");
  const [subtitle, setSubtitle] = useState(initial?.subtitle ?? "");
  const [mode, setMode] = useState<AppLaunchMode>(initial?.mode ?? "app");
  const [target, setTarget] = useState(initial?.target ?? "");
  const [fullscreen, setFullscreen] = useState(initial?.fullscreen ?? true);
  const [targetDisplay, setTargetDisplay] = useState<TargetDisplay>(
    initial?.target_display ?? "tv"
  );
  const [icon, setIcon] = useState(initial?.icon ?? "tv");
  const [accent, setAccent] = useState(initial?.accent ?? "#0EA5E9");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !target.trim()) {
      setError("Completá el nombre y la URL o ruta del ejecutable.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onSave({
        name: name.trim(),
        subtitle: subtitle.trim(),
        mode,
        target: target.trim(),
        args: [],
        fullscreen,
        target_display: targetDisplay,
        icon,
        accent,
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo guardar la app.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
      <div className="w-full max-w-xl rounded-2xl border border-border bg-surface p-6 shadow-2xl">
        <div className="flex items-center justify-between border-b border-border pb-4">
          <h2 className="text-lg font-semibold text-text-primary">
            {initial ? "Editar aplicación" : "Nueva aplicación o acceso web"}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-text-muted hover:bg-canvas hover:text-text-primary"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-5 space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-text-secondary">Nombre</label>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Ej. Vidbox"
                className="w-full rounded-xl border border-border bg-canvas px-3.5 py-2.5 text-sm text-text-primary outline-none focus:border-accent"
              />
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-medium text-text-secondary">
                Subtítulo (opcional)
              </label>
              <input
                type="text"
                value={subtitle}
                onChange={(e) => setSubtitle(e.target.value)}
                placeholder="Ej. Películas y series"
                className="w-full rounded-xl border border-border bg-canvas px-3.5 py-2.5 text-sm text-text-primary outline-none focus:border-accent"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-text-secondary">
                Modo de apertura
              </label>
              <div className="relative">
                <select
                  value={mode}
                  onChange={(e) => setMode(e.target.value as AppLaunchMode)}
                  className={SELECT_CLASS}
                >
                  <option value="app" className={OPTION_CLASS}>
                    Ventana tipo app
                  </option>
                  <option value="default" className={OPTION_CLASS}>
                    Navegador predeterminado
                  </option>
                  <option value="exec" className={OPTION_CLASS}>
                    Ejecutable o script local
                  </option>
                </select>
                <ChevronDown className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-text-muted" />
              </div>
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-medium text-text-secondary">
                Pantalla destino
              </label>
              <div className="relative">
                <select
                  value={targetDisplay}
                  onChange={(e) => setTargetDisplay(e.target.value as TargetDisplay)}
                  disabled={mode !== "app"}
                  className={SELECT_CLASS}
                >
                  <option value="tv" className={OPTION_CLASS}>
                    Monitor TV / Reproducción
                  </option>
                  <option value="control" className={OPTION_CLASS}>
                    Monitor de Control
                  </option>
                  <option value="current" className={OPTION_CLASS}>
                    Pantalla actual
                  </option>
                </select>
                <ChevronDown className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-text-muted" />
              </div>
            </div>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-text-secondary">
              {mode === "exec" ? "Ruta del ejecutable" : "URL de destino"}
            </label>
            <input
              type="text"
              value={target}
              onChange={(e) => setTarget(e.target.value)}
              placeholder={mode === "exec" ? "C:\\Program Files\\..." : "https://..."}
              className="w-full rounded-xl border border-border bg-canvas px-3.5 py-2.5 text-sm text-text-primary outline-none focus:border-accent"
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-text-secondary">Icono</label>
              <div className="relative">
                <select
                  value={icon}
                  onChange={(e) => setIcon(e.target.value)}
                  className={SELECT_CLASS}
                >
                  {ICON_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value} className={OPTION_CLASS}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <ChevronDown className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-text-muted" />
              </div>
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-medium text-text-secondary">
                Color de acento
              </label>
              <div className="flex items-center gap-2.5 pt-2">
                {ACCENT_OPTIONS.map((hex) => (
                  <button
                    key={hex}
                    type="button"
                    onClick={() => setAccent(hex)}
                    style={{ backgroundColor: hex }}
                    className={`h-7 w-7 rounded-full transition ${
                      accent === hex ? "ring-2 ring-white ring-offset-2 ring-offset-surface" : ""
                    }`}
                  />
                ))}
              </div>
            </div>
          </div>

          {mode === "app" && (
            <label className="flex cursor-pointer items-center gap-3 rounded-xl border border-border bg-canvas/70 px-4 py-3">
              <input
                type="checkbox"
                checked={fullscreen}
                onChange={(e) => setFullscreen(e.target.checked)}
                className="h-4 w-4 accent-[#0EA5E9]"
              />
              <span className="text-sm text-text-secondary">Iniciar en pantalla completa</span>
            </label>
          )}

          {error && (
            <p className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3.5 py-2 text-xs text-rose-300">
              {error}
            </p>
          )}

          <div className="flex justify-end gap-3 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-border px-4 py-2.5 text-sm font-medium text-text-secondary hover:bg-canvas"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-xl bg-accent px-5 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-accent-hover disabled:opacity-50"
            >
              {saving ? "Guardando..." : "Guardar"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
