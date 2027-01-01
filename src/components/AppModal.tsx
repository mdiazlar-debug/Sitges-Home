import { useRef, useState } from "react";
import {
  ChevronDown,
  Clapperboard,
  Gamepad2,
  Globe,
  ImagePlus,
  Music,
  PlayCircle,
  RotateCcw,
  Terminal,
  Tv,
  Upload,
  X,
} from "lucide-react";
import { ToggleSwitch } from "./ToggleSwitch";
import { api } from "../services/api";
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

const ICON_COMPONENTS: Record<string, typeof Tv> = {
  clapperboard: Clapperboard,
  "play-circle": PlayCircle,
  tv: Tv,
  music: Music,
  globe: Globe,
  "gamepad-2": Gamepad2,
  terminal: Terminal,
};

const ACCENT_OPTIONS = ["#0EA5E9", "#10B981", "#8B5CF6", "#F59E0B", "#EC4899", "#EF4444"];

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
  const [customIcon, setCustomIcon] = useState<string | null>(initial?.custom_icon ?? null);
  const [iconBusy, setIconBusy] = useState(false);
  const [iconFeedback, setIconFeedback] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [accent, setAccent] = useState(initial?.accent ?? "#0EA5E9");
  const [aliases, setAliases] = useState<string[]>(initial?.aliases ?? []);
  const [aliasDraft, setAliasDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const PreviewIcon = ICON_COMPONENTS[icon] || Tv;

  const handleFetchFavicon = async () => {
    const cleanUrl = target.trim();
    if (!cleanUrl) {
      setIconFeedback("Primero ingresá la URL del sitio.");
      return;
    }
    setIconBusy(true);
    setIconFeedback(null);
    try {
      const res = await api.fetchAppIcon(cleanUrl);
      setCustomIcon(res.filename);
      setIconFeedback("Ícono descargado del sitio.");
    } catch (err) {
      setIconFeedback(err instanceof Error ? err.message : "No se pudo traer el ícono.");
    } finally {
      setIconBusy(false);
    }
  };

  const handleUploadFile = async (file: File | null) => {
    if (!file) return;
    setIconBusy(true);
    setIconFeedback(null);
    try {
      const res = await api.uploadAppIcon(file);
      setCustomIcon(res.filename);
      setIconFeedback("Imagen personalizada guardada.");
    } catch (err) {
      setIconFeedback(err instanceof Error ? err.message : "No se pudo subir la imagen.");
    } finally {
      setIconBusy(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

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
        custom_icon: customIcon,
        accent,
        aliases,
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

          {/* Vista previa + Favicon / Imagen personalizada */}
          <div className="rounded-xl border border-border bg-canvas/60 p-3.5">
            <div className="flex flex-wrap items-center gap-3.5">
              <div
                className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-white/10"
                style={{
                  backgroundColor: `${accent || "#0EA5E9"}22`,
                  color: accent || "#0EA5E9",
                }}
              >
                {customIcon ? (
                  <img
                    src={api.getAppIconUrl(customIcon)}
                    alt={name || "Vista previa"}
                    className="h-8 w-8 object-contain"
                    onError={() => setCustomIcon(null)}
                  />
                ) : (
                  <PreviewIcon className="h-6 w-6" />
                )}
              </div>

              <div className="flex flex-1 flex-wrap items-center gap-2">
                {mode !== "exec" && (
                  <button
                    type="button"
                    disabled={iconBusy || !target.trim()}
                    onClick={handleFetchFavicon}
                    className="flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs font-medium text-accent transition hover:border-accent disabled:opacity-45"
                  >
                    <ImagePlus className="h-3.5 w-3.5" />
                    <span>{iconBusy ? "Cargando..." : "Traer ícono del sitio"}</span>
                  </button>
                )}

                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".png,.jpg,.jpeg,.webp,.ico,image/png,image/jpeg,image/webp,image/x-icon"
                  className="hidden"
                  onChange={(e) => handleUploadFile(e.target.files?.[0] ?? null)}
                />
                <button
                  type="button"
                  disabled={iconBusy}
                  onClick={() => fileInputRef.current?.click()}
                  className="flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs font-medium text-text-secondary transition hover:border-accent hover:text-text-primary disabled:opacity-45"
                >
                  <Upload className="h-3.5 w-3.5" />
                  <span>Subir imagen propia</span>
                </button>

                {customIcon && (
                  <button
                    type="button"
                    onClick={() => {
                      setCustomIcon(null);
                      setIconFeedback("Usando ícono clásico.");
                    }}
                    className="flex items-center gap-1 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-muted hover:text-text-primary"
                  >
                    <RotateCcw className="h-3 w-3" />
                    <span>Usar ícono clásico</span>
                  </button>
                )}
              </div>
            </div>
            {iconFeedback && (
              <p className="mt-2 text-[11px] text-text-muted">{iconFeedback}</p>
            )}
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-text-secondary">
              Alias de voz (opcional, para mejorar reconocimiento)
            </label>
            <div className="flex flex-wrap items-center gap-1.5 rounded-xl border border-border bg-canvas/70 p-2.5">
              {aliases.map((al) => (
                <span
                  key={al}
                  className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-2 py-0.5 text-xs text-text-primary"
                >
                  {al}
                  <button
                    type="button"
                    onClick={() => setAliases((prev) => prev.filter((x) => x !== al))}
                    className="text-text-muted hover:text-rose-400"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
              <input
                type="text"
                value={aliasDraft}
                onChange={(e) => setAliasDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && aliasDraft.trim()) {
                    e.preventDefault();
                    const v = aliasDraft.trim().toLowerCase();
                    if (!aliases.includes(v)) setAliases((prev) => [...prev, v]);
                    setAliasDraft("");
                  }
                }}
                placeholder='Ej. "vid box" + Enter'
                className="min-w-[140px] flex-1 bg-transparent px-1.5 py-0.5 text-xs text-text-primary outline-none"
              />
            </div>
          </div>

          {mode === "app" && (
            <div
              onClick={() => setFullscreen((prev) => !prev)}
              className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-4 py-3"
            >
              <span className="text-sm text-text-secondary">Iniciar en pantalla completa</span>
              <ToggleSwitch
                checked={fullscreen}
                onChange={setFullscreen}
                size="sm"
                ariaLabel="Iniciar en pantalla completa"
              />
            </div>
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
