import { useEffect, useState } from "react";
import {
  CalendarClock,
  Clapperboard,
  CloudSun,
  Coffee,
  ExternalLink,
  Gamepad2,
  Globe,
  Lightbulb,
  Mic,
  MicOff,
  Monitor,
  Music,
  Pause,
  Play,
  PlayCircle,
  Plus,
  RotateCcw,
  RotateCw,
  Settings2,
  SkipBack,
  SkipForward,
  Sparkles,
  Terminal,
  Tv,
  Volume2,
  VolumeX,
  Wifi,
  WifiOff,
} from "lucide-react";
import type { LauncherApp, SystemOverview } from "../types/api";

interface DashboardPageProps {
  overview: SystemOverview | null;
  apps: LauncherApp[];
  onLaunchApp: (app: LauncherApp) => Promise<void>;
  onOpenAppsEditor: () => void;
  onAddApp: () => void;
  onMediaAction: (
    action: "play_pause" | "next" | "previous" | "seek_backward" | "seek_forward" | "mute"
  ) => Promise<void>;
  onVolumeChange: (level: number) => Promise<void>;
  onToggleMute: () => Promise<void>;
  onToggleKeepAwake: () => Promise<void>;
  onToggleMicMute: () => Promise<void>;
  onGoToSettings: () => void;
  onGoToVoice: () => void;
}

const APP_ICONS: Record<string, typeof Tv> = {
  clapperboard: Clapperboard,
  "play-circle": PlayCircle,
  tv: Tv,
  music: Music,
  globe: Globe,
  "gamepad-2": Gamepad2,
  terminal: Terminal,
};

export function DashboardPage({
  overview,
  apps,
  onLaunchApp,
  onOpenAppsEditor,
  onAddApp,
  onMediaAction,
  onVolumeChange,
  onToggleMute,
  onToggleKeepAwake,
  onToggleMicMute,
  onGoToSettings,
  onGoToVoice,
}: DashboardPageProps) {
  const [now, setNow] = useState(() => new Date());
  const [online, setOnline] = useState(() => navigator.onLine);
  const [launchingId, setLaunchingId] = useState<string | null>(null);
  const [localVolume, setLocalVolume] = useState<number>(overview?.volume.level ?? 50);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 1000);
    const onOnline = () => setOnline(true);
    const onOffline = () => setOnline(false);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, []);

  useEffect(() => {
    if (overview?.volume) {
      setLocalVolume(overview.volume.level);
    }
  }, [overview?.volume.level]);

  const timeString = now.toLocaleTimeString("es-AR", {
    hour: "2-digit",
    minute: "2-digit",
  });
  const rawDate = now.toLocaleDateString("es-AR", {
    weekday: "long",
    day: "numeric",
    month: "long",
  });
  const dateString = rawDate.charAt(0).toUpperCase() + rawDate.slice(1);

  const handleLaunch = async (app: LauncherApp) => {
    setLaunchingId(app.id);
    try {
      await onLaunchApp(app);
    } finally {
      window.setTimeout(() => setLaunchingId(null), 500);
    }
  };

  const tvMonitor = overview?.tv_monitor;
  const keepAwake = overview?.keep_awake;
  const micMuted = overview?.mic_muted ?? false;
  const voiceState = overview?.voice?.state ?? (micMuted ? "muted" : "model_missing");
  const mediaSession = overview?.media_session;
  const canSeek = mediaSession?.active ? mediaSession.capabilities.can_seek : false;

  const voiceBadgeText = (() => {
    if (micMuted || voiceState === "muted") return "Mic silenciado";
    if (voiceState === "model_missing") return "Voz: sin modelo";
    if (voiceState === "listening") return `Escuchando "${overview?.voice?.wake_word || "sitges"}"`;
    if (voiceState === "recording" || voiceState === "wake_detected") return "Escuchando orden...";
    if (voiceState === "transcribing" || voiceState === "thinking") return "Procesando...";
    if (voiceState === "speaking") return "Respondiendo...";
    if (voiceState === "confirm_pending") return "Confirmación pendiente";
    return "Voz en pausa";
  })();

  const displayLabel = (app: LauncherApp) => {
    if (app.mode === "exec") return "Programa local";
    if (app.mode === "default") return "Navegador";
    if (app.target_display === "tv") return "Abre en TV";
    if (app.target_display === "control") return "Pantalla Control";
    return "Pantalla actual";
  };

  return (
    <div className="mx-auto flex h-full max-w-[1440px] flex-col gap-5">
      {/* Franja superior: hora, red, clima placeholder, micrófono y monitor TV */}
      <header className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-border bg-surface px-6 py-4">
        <div className="flex items-baseline gap-4">
          <span className="text-4xl font-bold tracking-tight text-text-primary tabular-nums">
            {timeString}
          </span>
          <span className="text-sm font-medium text-text-secondary">{dateString}</span>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {/* Widget placeholder clima */}
          <div
            title="Widget de clima configurable en fases posteriores"
            className="flex items-center gap-2 rounded-xl border border-border bg-canvas/80 px-3.5 py-2 text-xs text-text-secondary"
          >
            <CloudSun className="h-4 w-4 text-accent" />
            <span>Clima local · --°C</span>
          </div>

          {/* Estado de red */}
          <div className="flex items-center gap-2 rounded-xl border border-border bg-canvas/80 px-3.5 py-2 text-xs">
            {online ? (
              <>
                <Wifi className="h-4 w-4 text-active" />
                <span className="text-text-secondary">En línea</span>
              </>
            ) : (
              <>
                <WifiOff className="h-4 w-4 text-amber-400" />
                <span className="text-amber-300">Sin conexión</span>
              </>
            )}
          </div>

          {/* Badge monitor TV detectado */}
          <button
            type="button"
            onClick={onGoToSettings}
            className="flex items-center gap-2 rounded-xl border border-border bg-canvas/80 px-3.5 py-2 text-xs text-text-secondary transition hover:border-accent/60 hover:text-text-primary"
          >
            <Monitor className="h-4 w-4 text-accent" />
            <span>
              {tvMonitor
                ? `TV: ${tvMonitor.width}×${tvMonitor.height}`
                : "Configurar pantallas"}
            </span>
          </button>

          {/* Estado real del motor de voz (Fase 2) */}
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={onGoToVoice}
              title="Abrir configuración de Voz e IAs"
              className={`flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-medium transition ${
                micMuted || voiceState === "muted"
                  ? "border-rose-500/40 bg-rose-500/10 text-rose-300"
                  : voiceState === "listening" || voiceState === "speaking" || voiceState === "recording"
                    ? "border-active/40 bg-active/10 text-active"
                    : "border-border bg-canvas/80 text-text-secondary hover:border-accent/60 hover:text-text-primary"
              }`}
            >
              {micMuted ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
              <span>{voiceBadgeText}</span>
            </button>
            <button
              type="button"
              onClick={onToggleMicMute}
              title={micMuted ? "Activar micrófono" : "Silenciar micrófono"}
              className="rounded-xl border border-border bg-canvas/80 p-2 text-text-secondary hover:border-accent/60 hover:text-text-primary"
            >
              {micMuted ? <Mic className="h-4 w-4" /> : <MicOff className="h-4 w-4" />}
            </button>
          </div>
        </div>
      </header>

      {/* Sección principal: Lanzador de Apps / Webs */}
      <section className="rounded-2xl border border-border bg-surface p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-text-primary">Apps y Entretenimiento</h2>
            <p className="text-xs text-text-muted">
              Abrí plataformas en modo app limpia directamente en la TV configurada.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onAddApp}
              className="flex items-center gap-2 rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 transition hover:bg-accent-hover"
            >
              <Plus className="h-4 w-4" />
              <span>Agregar app</span>
            </button>
            <button
              type="button"
              onClick={onOpenAppsEditor}
              className="flex items-center gap-2 rounded-xl border border-border bg-canvas/80 px-3.5 py-2 text-xs font-medium text-text-secondary transition hover:border-accent/60 hover:text-text-primary"
            >
              <Settings2 className="h-4 w-4" />
              <span>Gestionar</span>
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {apps.map((app) => {
            const Icon = APP_ICONS[app.icon] || Tv;
            const isLaunching = launchingId === app.id;
            return (
              <button
                key={app.id}
                type="button"
                onClick={() => handleLaunch(app)}
                className="group relative flex flex-col justify-between rounded-2xl border border-border bg-canvas/80 p-5 text-left transition hover:-translate-y-0.5 hover:border-accent/70 hover:bg-surface-elevated focus:outline-none focus:ring-2 focus:ring-accent"
              >
                <div className="flex items-start justify-between gap-3">
                  <div
                    className="flex h-12 w-12 items-center justify-center rounded-xl border border-white/10"
                    style={{
                      backgroundColor: `${app.accent || "#0EA5E9"}22`,
                      color: app.accent || "#0EA5E9",
                    }}
                  >
                    <Icon className="h-6 w-6" />
                  </div>
                  <span className="rounded-lg border border-border bg-surface px-2.5 py-1 text-[11px] font-medium text-text-secondary">
                    {displayLabel(app)}
                  </span>
                </div>

                <div className="mt-5">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="truncate text-lg font-semibold text-text-primary">
                      {app.name}
                    </h3>
                    <ExternalLink className="h-4 w-4 shrink-0 text-text-muted opacity-0 transition group-hover:opacity-100" />
                  </div>
                  <p className="mt-0.5 truncate text-xs text-text-muted">
                    {app.subtitle || app.target}
                  </p>
                </div>

                {isLaunching && (
                  <div className="mt-3 text-xs font-medium text-active">Abriendo...</div>
                )}
              </button>
            );
          })}
        </div>
      </section>

      {/* Acciones rápidas reales de Fase 1: Multimedia + Volumen + Keep-Awake */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        {/* Control Multimedia (Windows SMTC + SendInput fallback) */}
        <div className="rounded-2xl border border-border bg-surface p-5">
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs font-semibold uppercase tracking-wider text-text-muted">
              Control Multimedia
            </p>
            {mediaSession?.active && (
              <span className="max-w-[180px] truncate rounded-md bg-canvas px-2 py-0.5 text-[11px] text-accent">
                {mediaSession.title || mediaSession.app_id || mediaSession.status}
              </span>
            )}
          </div>
          <div className="mt-4 flex items-center justify-between gap-2">
            <button
              type="button"
              onClick={() => onMediaAction("previous")}
              title="Anterior"
              className="flex h-12 flex-1 items-center justify-center rounded-xl border border-border bg-canvas/80 text-text-secondary transition hover:border-accent/60 hover:text-text-primary"
            >
              <SkipBack className="h-5 w-5" />
            </button>
            <button
              type="button"
              onClick={() => onMediaAction("seek_backward")}
              title={
                canSeek
                  ? "Retroceder 10s (Windows SMTC)"
                  : "El reproductor activo no expone salto ±10s vía Windows SMTC"
              }
              className={`flex h-12 flex-1 items-center justify-center rounded-xl border border-border bg-canvas/80 transition ${
                canSeek
                  ? "text-text-secondary hover:border-accent/60 hover:text-text-primary"
                  : "text-text-muted opacity-50 hover:opacity-80"
              }`}
            >
              <RotateCcw className="h-5 w-5" />
            </button>
            <button
              type="button"
              onClick={() => onMediaAction("play_pause")}
              title="Reproducir / Pausar (Windows SMTC + SendInput)"
              className="flex h-12 flex-[1.3] items-center justify-center gap-1 rounded-xl bg-accent text-slate-950 transition hover:bg-accent-hover"
            >
              <Play className="h-4 w-4 fill-current" />
              <Pause className="h-4 w-4 fill-current" />
            </button>
            <button
              type="button"
              onClick={() => onMediaAction("seek_forward")}
              title={
                canSeek
                  ? "Adelantar 10s (Windows SMTC)"
                  : "El reproductor activo no expone salto ±10s vía Windows SMTC"
              }
              className={`flex h-12 flex-1 items-center justify-center rounded-xl border border-border bg-canvas/80 transition ${
                canSeek
                  ? "text-text-secondary hover:border-accent/60 hover:text-text-primary"
                  : "text-text-muted opacity-50 hover:opacity-80"
              }`}
            >
              <RotateCw className="h-5 w-5" />
            </button>
            <button
              type="button"
              onClick={() => onMediaAction("next")}
              title="Siguiente"
              className="flex h-12 flex-1 items-center justify-center rounded-xl border border-border bg-canvas/80 text-text-secondary transition hover:border-accent/60 hover:text-text-primary"
            >
              <SkipForward className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* Volumen del sistema */}
        <div className="rounded-2xl border border-border bg-surface p-5">
          <div className="flex items-center justify-between">
            <p className="text-xs font-semibold uppercase tracking-wider text-text-muted">
              Volumen PC
            </p>
            <span className="text-sm font-semibold tabular-nums text-text-primary">
              {overview?.volume.muted ? "Silenciado" : `${localVolume}%`}
            </span>
          </div>
          <div className="mt-4 flex items-center gap-3">
            <button
              type="button"
              onClick={onToggleMute}
              className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl border transition ${
                overview?.volume.muted
                  ? "border-rose-500/40 bg-rose-500/15 text-rose-300"
                  : "border-border bg-canvas/80 text-text-secondary hover:border-accent/60 hover:text-text-primary"
              }`}
              title="Silenciar / Activar sonido"
            >
              {overview?.volume.muted ? (
                <VolumeX className="h-5 w-5" />
              ) : (
                <Volume2 className="h-5 w-5" />
              )}
            </button>
            <input
              type="range"
              min={0}
              max={100}
              value={localVolume}
              onChange={(e) => {
                const next = Number(e.target.value);
                setLocalVolume(next);
              }}
              onPointerUp={(e) => onVolumeChange(Number((e.target as HTMLInputElement).value))}
              onKeyUp={(e) => onVolumeChange(Number((e.target as HTMLInputElement).value))}
              className="h-2.5 w-full cursor-pointer appearance-none rounded-full bg-canvas accent-[#0EA5E9]"
            />
          </div>
        </div>

        {/* Keep-Awake */}
        <div className="rounded-2xl border border-border bg-surface p-5">
          <div className="flex items-center justify-between">
            <p className="text-xs font-semibold uppercase tracking-wider text-text-muted">
              Mantener PC despierta
            </p>
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                keepAwake?.effective
                  ? "bg-active/15 text-active"
                  : "bg-canvas text-text-muted"
              }`}
            >
              {keepAwake?.effective ? "Activo" : "Inactivo"}
            </span>
          </div>
          <div className="mt-4 flex items-center justify-between gap-3">
            <div className="text-xs text-text-secondary">
              {keepAwake?.enabled
                ? keepAwake.effective
                  ? "Evitando suspensión del sistema."
                  : "En pausa (requiere cargador conectado)."
                : "La PC seguirá el plan de energía normal."}
            </div>
            <button
              type="button"
              onClick={onToggleKeepAwake}
              className={`flex h-11 shrink-0 items-center gap-2 rounded-xl px-4 text-xs font-semibold transition ${
                keepAwake?.enabled
                  ? "bg-active text-slate-950 hover:bg-emerald-400"
                  : "border border-border bg-canvas text-text-primary hover:border-accent/60"
              }`}
            >
              <Coffee className="h-4 w-4" />
              <span>{keepAwake?.enabled ? "Desactivar" : "Activar"}</span>
            </button>
          </div>
        </div>
      </section>

      {/* Bloques compactos preparados para Fases 2–3 */}
      <section className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="rounded-2xl border border-border/80 bg-surface/70 p-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-text-primary">
              <Lightbulb className="h-4 w-4 text-accent" />
              <span>Domótica rápida</span>
            </div>
            <span className="rounded-md bg-canvas px-2 py-0.5 text-[10px] text-text-muted">
              Fase 3
            </span>
          </div>
          <p className="mt-2 text-xs text-text-muted">
            Accesos directos para luces Tuya LAN, enchufes Sonoff, TV TCL y Wake-on-LAN.
          </p>
        </div>

        <div className="rounded-2xl border border-border/80 bg-surface/70 p-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-text-primary">
              <Sparkles className="h-4 w-4 text-accent" />
              <span>Escenas rápidas</span>
            </div>
            <span className="rounded-md bg-canvas px-2 py-0.5 text-[10px] text-text-muted">
              Fase 3
            </span>
          </div>
          <p className="mt-2 text-xs text-text-muted">
            Macros en un toque como &ldquo;Modo Cine&rdquo; o &ldquo;Buenas Noches&rdquo;.
          </p>
        </div>

        <div className="rounded-2xl border border-border/80 bg-surface/70 p-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-text-primary">
              <CalendarClock className="h-4 w-4 text-accent" />
              <span>Horarios y temporizadores</span>
            </div>
            <span className="rounded-md bg-canvas px-2 py-0.5 text-[10px] text-text-muted">
              Fase 3
            </span>
          </div>
          <p className="mt-2 text-xs text-text-muted">
            Programación por horario, amanecer/atardecer local y temporizadores por voz.
          </p>
        </div>
      </section>
    </div>
  );
}
