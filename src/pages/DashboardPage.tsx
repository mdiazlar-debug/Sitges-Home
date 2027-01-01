import { useEffect, useState } from "react";
import {
  Cable,
  CalendarClock,
  Clapperboard,
  Cloud,
  CloudDrizzle,
  CloudFog,
  CloudLightning,
  CloudMoon,
  CloudRain,
  CloudSun,
  Coffee,
  Cpu,
  Droplets,
  ExternalLink,
  Gamepad2,
  Globe,
  Lightbulb,
  Mic,
  MicOff,
  Monitor,
  Moon,
  Music,
  Pause,
  Play,
  PlayCircle,
  Plus,
  Radio,
  RotateCcw,
  RotateCw,
  Settings2,
  SkipBack,
  SkipForward,
  Snowflake,
  Sparkles,
  Square,
  Sun,
  Terminal,
  Tv,
  Volume2,
  VolumeX,
  Wifi,
  WifiOff,
  Wind,
} from "lucide-react";
import { AdvancedDevicePanel } from "../components/AdvancedDevicePanel";
import { api } from "../services/api";
import type { AdvancedDevice, LauncherApp, SystemOverview, WeatherInfo } from "../types/api";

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
  onToggleVoiceListening: () => Promise<void>;
  onPushToTalk: () => Promise<void>;
  onRunQuickScene: (sceneId: string) => Promise<void>;
  onQuickDomoticsToggle: (provider: string, id: string, on: boolean) => Promise<void>;
  onGoToSettings: () => void;
  onGoToVoice: () => void;
  onGoToDomotica: () => void;
  onGoToScenes: () => void;
  onNotice?: (message: string) => void;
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

const WEATHER_ICONS: Record<string, typeof CloudSun> = {
  sun: Sun,
  moon: Moon,
  "cloud-sun": CloudSun,
  "cloud-moon": CloudMoon,
  cloud: Cloud,
  "cloud-drizzle": CloudDrizzle,
  "cloud-rain": CloudRain,
  "cloud-lightning": CloudLightning,
  "cloud-fog": CloudFog,
  snowflake: Snowflake,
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
  onToggleVoiceListening,
  onPushToTalk,
  onRunQuickScene,
  onQuickDomoticsToggle,
  onGoToSettings,
  onGoToVoice,
  onGoToDomotica,
  onGoToScenes,
  onNotice,
}: DashboardPageProps) {
  const [now, setNow] = useState(() => new Date());
  const [online, setOnline] = useState(() => navigator.onLine);
  const [launchingId, setLaunchingId] = useState<string | null>(null);
  const [failedIcons, setFailedIcons] = useState<Record<string, boolean>>({});
  const [localVolume, setLocalVolume] = useState<number>(overview?.volume.level ?? 50);
  const [weather, setWeather] = useState<WeatherInfo | null>(null);
  const [weatherOpen, setWeatherOpen] = useState(false);
  const [pinnedDevices, setPinnedDevices] = useState<AdvancedDevice[]>([]);
  const [activeControlTab, setActiveControlTab] = useState<string>("tv");

  const loadPinnedDevices = async (refresh = false) => {
    try {
      const res = await api.listAdvancedDevices(refresh, true);
      const list = res.devices || [];
      setPinnedDevices(list);
      setActiveControlTab((cur) =>
        cur === "tv" || list.some((d) => d.id === cur) ? cur : "tv"
      );
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    void loadPinnedDevices(false);
  }, []);

  useEffect(() => {
    let active = true;
    const fetchWeather = () => {
      void api
        .getWeather()
        .then((w) => {
          if (active) setWeather(w);
        })
        .catch(() => {
          if (active) setWeather({ available: false });
        });
    };
    fetchWeather();
    const iv = window.setInterval(fetchWeather, 20 * 60 * 1000);
    return () => {
      active = false;
      window.clearInterval(iv);
    };
  }, [overview?.location?.latitude, overview?.location?.longitude]);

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
      {/* Franja superior: fila 1 = hora/fecha + clima real + acciones de voz; fila 2 = 3 pastillas limpias */}
      <header className="flex flex-col gap-3 rounded-2xl border border-border bg-surface px-6 py-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-5">
            <div className="flex items-baseline gap-4">
              <span className="text-4xl font-bold tracking-tight text-text-primary tabular-nums">
                {timeString}
              </span>
              <span className="text-sm font-medium text-text-secondary">{dateString}</span>
            </div>

            {/* Clima real Open-Meteo al lado de la hora/fecha */}
            <div className="relative">
              {(() => {
                const WIcon = WEATHER_ICONS[weather?.current?.icon || "cloud-sun"] || CloudSun;
                const cur = weather?.current;
                const today = weather?.today;
                const tomorrow = weather?.tomorrow;
                return (
                  <>
                    <button
                      type="button"
                      onClick={() => setWeatherOpen((prev) => !prev)}
                      title={
                        weather?.available
                          ? "Clic para ver detalle y pronóstico de mañana"
                          : weather?.message || "Sin conexión de clima"
                      }
                      className="flex items-center gap-2.5 rounded-xl border border-border/80 bg-canvas/70 px-3 py-1.5 text-left transition hover:border-accent/60"
                    >
                      <WIcon className="h-5 w-5 shrink-0 text-accent" />
                      {weather?.available && cur ? (
                        <div className="leading-tight">
                          <div className="flex items-baseline gap-1.5">
                            <span className="text-base font-bold tabular-nums text-text-primary">
                              {Math.round(cur.temperature ?? 0)}°C
                            </span>
                            <span className="text-xs text-text-secondary">{cur.condition}</span>
                          </div>
                          {today && (
                            <p className="text-[11px] tabular-nums text-text-muted">
                              Máx {Math.round(today.temp_max ?? 0)}° / Mín {Math.round(today.temp_min ?? 0)}°
                            </p>
                          )}
                        </div>
                      ) : (
                        <span className="text-xs text-text-muted">--°C · Sin conexión</span>
                      )}
                    </button>

                    {weatherOpen && weather?.available && cur && (
                      <div className="absolute left-0 top-14 z-40 w-72 rounded-2xl border border-border bg-surface-elevated p-4 text-xs shadow-2xl space-y-3">
                        <div className="flex items-center justify-between border-b border-border pb-2">
                          <span className="font-semibold text-text-primary">
                            Clima actual {weather.city_name ? `· ${weather.city_name}` : ""}
                          </span>
                          <button
                            type="button"
                            onClick={() => setWeatherOpen(false)}
                            className="text-text-muted hover:text-text-primary"
                          >
                            ✕
                          </button>
                        </div>
                        <div className="grid grid-cols-3 gap-2 text-center">
                          <div className="rounded-lg bg-canvas/80 p-2">
                            <p className="text-[10px] text-text-muted">Sensación</p>
                            <p className="mt-0.5 font-semibold text-text-primary tabular-nums">
                              {cur.apparent_temperature != null ? `${Math.round(cur.apparent_temperature)}°C` : "--"}
                            </p>
                          </div>
                          <div className="rounded-lg bg-canvas/80 p-2">
                            <p className="flex items-center justify-center gap-0.5 text-[10px] text-text-muted">
                              <Droplets className="h-3 w-3 text-accent" /> Humedad
                            </p>
                            <p className="mt-0.5 font-semibold text-text-primary tabular-nums">
                              {cur.humidity != null ? `${cur.humidity}%` : "--"}
                            </p>
                          </div>
                          <div className="rounded-lg bg-canvas/80 p-2">
                            <p className="flex items-center justify-center gap-0.5 text-[10px] text-text-muted">
                              <Wind className="h-3 w-3 text-accent" /> Viento
                            </p>
                            <p className="mt-0.5 font-semibold text-text-primary tabular-nums">
                              {cur.wind_speed != null ? `${Math.round(cur.wind_speed)} km/h` : "--"}
                            </p>
                          </div>
                        </div>
                        {tomorrow && (
                          <div className="rounded-xl border border-border bg-canvas/70 p-2.5">
                            <p className="text-[11px] font-semibold text-accent">Pronóstico de mañana</p>
                            <p className="mt-0.5 text-text-secondary">
                              {tomorrow.condition} · Máx {Math.round(tomorrow.temp_max ?? 0)}° / Mín{" "}
                              {Math.round(tomorrow.temp_min ?? 0)}°
                              {tomorrow.precipitation_probability_max != null
                                ? ` · Lluvia ${tomorrow.precipitation_probability_max}%`
                                : ""}
                            </p>
                          </div>
                        )}
                      </div>
                    )}
                  </>
                );
              })()}
            </div>
          </div>

          {/* Botones de acción de voz arriba a la derecha */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onToggleVoiceListening}
              title={overview?.voice?.running ? "Detener escucha continua" : "Activar escucha continua"}
              className={`flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-semibold transition ${
                overview?.voice?.running
                  ? "bg-active text-slate-950 hover:bg-emerald-400"
                  : "bg-accent text-slate-950 hover:bg-accent-hover"
              }`}
            >
              {overview?.voice?.running ? <Square className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5" />}
              <span>{overview?.voice?.running ? "Detener" : "Escuchar"}</span>
            </button>
            <button
              type="button"
              onClick={onPushToTalk}
              title="Pulsar para hablar (también interrumpe si está respondiendo)"
              className={`flex items-center gap-1.5 rounded-xl border px-3.5 py-2 text-xs font-medium transition ${
                voiceState === "recording"
                  ? "border-rose-500 bg-rose-500/20 text-rose-200 animate-pulse"
                  : "border-border bg-canvas/80 text-text-secondary hover:border-accent/60 hover:text-text-primary"
              }`}
            >
              <Radio className="h-3.5 w-3.5" />
              <span>Hablar</span>
            </button>
            <button
              type="button"
              onClick={onToggleMicMute}
              title={micMuted ? "Activar micrófono" : "Silenciar micrófono"}
              className={`rounded-xl border p-2 transition ${
                micMuted
                  ? "border-rose-500/40 bg-rose-500/15 text-rose-300"
                  : "border-border bg-canvas/80 text-text-secondary hover:border-accent/60 hover:text-text-primary"
              }`}
            >
              {micMuted ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
            </button>
          </div>
        </div>

        {/* Fila inferior: 3 pastillas limpias (Red SSID/Ethernet, TV, Estado de voz) */}
        <div className="flex flex-wrap items-center gap-2 border-t border-border/60 pt-3">
          {(() => {
            const net = overview?.network;
            const isOnline = net ? net.online : online;
            const netType = net?.net_type || (isOnline ? "unknown" : "offline");
            const ssid = net?.ssid || null;
            const netLabel = !isOnline || netType === "offline"
              ? "Sin conexión"
              : netType === "wifi"
                ? ssid || "Wi-Fi · En línea"
                : netType === "ethernet"
                  ? "Ethernet · En línea"
                  : "En línea";
            return (
              <div
                title={ssid ? `Red Wi-Fi: ${ssid}` : netLabel}
                className="flex items-center gap-2 rounded-xl border border-border bg-canvas/80 px-3 py-1.5 text-xs"
              >
                {!isOnline || netType === "offline" ? (
                  <>
                    <WifiOff className="h-3.5 w-3.5 text-amber-400" />
                    <span className="text-amber-300">Sin conexión</span>
                  </>
                ) : netType === "ethernet" ? (
                  <>
                    <Cable className="h-3.5 w-3.5 text-active" />
                    <span className="text-text-secondary">{netLabel}</span>
                  </>
                ) : (
                  <>
                    <Wifi className="h-3.5 w-3.5 text-active" />
                    <span className="max-w-[180px] truncate text-text-secondary">{netLabel}</span>
                  </>
                )}
              </div>
            );
          })()}

          <button
            type="button"
            onClick={onGoToSettings}
            className="flex items-center gap-2 rounded-xl border border-border bg-canvas/80 px-3 py-1.5 text-xs text-text-secondary transition hover:border-accent/60 hover:text-text-primary"
          >
            <Monitor className="h-3.5 w-3.5 text-accent" />
            <span>
              {tvMonitor
                ? `TV: ${tvMonitor.width}×${tvMonitor.height}`
                : "Configurar pantallas"}
            </span>
          </button>

          <button
            type="button"
            onClick={onGoToVoice}
            title="Abrir configuración de Voz e IAs"
            className={`flex items-center gap-2 rounded-xl border px-3 py-1.5 text-xs font-medium transition ${
              micMuted || voiceState === "muted"
                ? "border-rose-500/40 bg-rose-500/10 text-rose-300"
                : voiceState === "listening" || voiceState === "speaking" || voiceState === "recording"
                  ? "border-active/40 bg-active/10 text-active"
                  : "border-border bg-canvas/80 text-text-secondary hover:border-accent/60 hover:text-text-primary"
            }`}
          >
            {micMuted ? <MicOff className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5" />}
            <span>{voiceBadgeText}</span>
          </button>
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
                    className="flex h-12 w-12 items-center justify-center overflow-hidden rounded-xl border border-white/10"
                    style={{
                      backgroundColor: `${app.accent || "#0EA5E9"}22`,
                      color: app.accent || "#0EA5E9",
                    }}
                  >
                    {app.custom_icon && !failedIcons[app.id] ? (
                      <img
                        src={api.getAppIconUrl(app.custom_icon)}
                        alt={app.name}
                        className="h-8 w-8 object-contain"
                        onError={() =>
                          setFailedIcons((prev) => ({ ...prev, [app.id]: true }))
                        }
                      />
                    ) : (
                      <Icon className="h-6 w-6" />
                    )}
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

      {/* Selector dinámico TV / Otros dispositivos fijados (solo visible si al menos 1 tiene show_on_dashboard=true) */}
      {pinnedDevices.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex flex-wrap rounded-xl border border-border bg-surface p-1">
            <button
              type="button"
              onClick={() => setActiveControlTab("tv")}
              className={`flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                activeControlTab === "tv"
                  ? "bg-accent text-slate-950"
                  : "text-text-secondary hover:text-text-primary"
              }`}
            >
              <Tv className="h-3.5 w-3.5" />
              <span>TV / Multimedia</span>
            </button>
            {pinnedDevices.map((dev) => (
              <button
                key={dev.id}
                type="button"
                onClick={() => setActiveControlTab(dev.id)}
                className={`flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                  activeControlTab === dev.id
                    ? "bg-accent text-slate-950"
                    : "text-text-secondary hover:text-text-primary"
                }`}
              >
                <Cpu className="h-3.5 w-3.5" />
                <span>{dev.display_name || dev.name}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {pinnedDevices.length > 0 && activeControlTab !== "tv" ? (
        (() => {
          const activeDev = pinnedDevices.find((d) => d.id === activeControlTab);
          return activeDev ? (
            <AdvancedDevicePanel
              device={activeDev}
              onDeviceUpdated={(updated) =>
                setPinnedDevices((prev) =>
                  prev.map((d) => (d.id === updated.id ? updated : d))
                )
              }
              onRefreshAll={() => loadPinnedDevices(true)}
              onNotice={onNotice}
            />
          ) : null;
        })()
      ) : (
      /* Acciones rápidas reales de Fase 1: Multimedia + Volumen + Keep-Awake */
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
      )}

      {/* Widgets reales de Fase 3: Domótica rápida, Escenas rápidas y Próximo horario / Temporizadores */}
      <section className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {/* Domótica rápida */}
        <div className="rounded-2xl border border-border bg-surface p-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-text-primary">
              <Lightbulb className="h-4 w-4 text-accent" />
              <span>Domótica rápida</span>
            </div>
            <button
              type="button"
              onClick={onGoToDomotica}
              className="text-[11px] font-medium text-accent hover:underline"
            >
              Configurar
            </button>
          </div>
          {overview?.domotics_favorites && overview.domotics_favorites.length > 0 ? (
            <div className="mt-3 space-y-2">
              {overview.domotics_favorites.slice(0, 3).map((dev) => (
                <div key={dev.id} className="flex items-center justify-between rounded-xl bg-canvas/70 px-3 py-2 text-xs">
                  <div className="min-w-0 pr-2">
                    <span className="block truncate font-medium text-text-primary">{dev.name}</span>
                    {typeof dev.is_on === "boolean" && (
                      <span className={`text-[10px] ${dev.is_on ? "text-active" : "text-text-muted"}`}>
                        {dev.is_on ? "Encendido" : "Apagado"}
                      </span>
                    )}
                  </div>
                  {dev.category === "sd" || dev.device_type === "vacuum" || dev.is_vacuum ? (
                    <button
                      type="button"
                      onClick={() => {
                        const pinned = pinnedDevices.find((p) => p.id === dev.id);
                        if (pinned) setActiveControlTab(pinned.id);
                        else onGoToDomotica();
                      }}
                      className="rounded-lg border border-accent/40 bg-accent/15 px-2.5 py-1 text-[11px] font-semibold text-accent hover:bg-accent/25"
                    >
                      Controlar
                    </button>
                  ) : dev.supports_power !== false ? (
                    <div className="flex gap-1">
                      <button
                        type="button"
                        onClick={() => onQuickDomoticsToggle(dev.provider, dev.id, true)}
                        className={`rounded px-2 py-0.5 font-semibold ${
                          dev.is_on === true
                            ? "bg-active text-slate-950"
                            : "bg-surface text-text-secondary hover:text-active"
                        }`}
                      >
                        ON
                      </button>
                      <button
                        type="button"
                        onClick={() => onQuickDomoticsToggle(dev.provider, dev.id, false)}
                        className={`rounded px-2 py-0.5 font-semibold ${
                          dev.is_on === false
                            ? "bg-rose-500/20 text-rose-200"
                            : "bg-surface text-text-secondary hover:text-text-primary"
                        }`}
                      >
                        OFF
                      </button>
                    </div>
                  ) : (
                    <span className="text-[10px] text-text-muted">IR / Sensor</span>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <p className="mt-3 text-xs text-text-muted">
              Todavía no tenés dispositivos favoritos. Agregá luces Tuya, Sonoff o equipos WoL desde Domótica.
            </p>
          )}
        </div>

        {/* Escenas rápidas */}
        <div className="rounded-2xl border border-border bg-surface p-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-text-primary">
              <Sparkles className="h-4 w-4 text-accent" />
              <span>Escenas rápidas</span>
            </div>
            <button
              type="button"
              onClick={onGoToScenes}
              className="text-[11px] font-medium text-accent hover:underline"
            >
              Ver todas
            </button>
          </div>
          {overview?.scenes_quick && overview.scenes_quick.length > 0 ? (
            <div className="mt-3 flex flex-wrap gap-2">
              {overview.scenes_quick.map((sc) => (
                <button
                  key={sc.id}
                  type="button"
                  disabled={!sc.enabled}
                  title={!sc.enabled ? "Escena deshabilitada" : `Ejecutar ${sc.name}`}
                  onClick={() => sc.enabled && onRunQuickScene(sc.id)}
                  className="rounded-xl border border-border bg-canvas/80 px-3 py-2 text-xs font-semibold text-text-primary transition hover:border-accent hover:text-accent disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:border-border disabled:hover:text-text-primary"
                >
                  {sc.name}
                  {!sc.enabled && <span className="ml-1 text-[10px] font-normal text-text-muted">(Pausada)</span>}
                </button>
              ))}
            </div>
          ) : (
            <p className="mt-3 text-xs text-text-muted">
              Activá una plantilla (como &ldquo;Modo Cine&rdquo;) o creá tu primera escena en Escenas y Horarios.
            </p>
          )}
        </div>

        {/* Horarios y Temporizadores */}
        <div className="rounded-2xl border border-border bg-surface p-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-text-primary">
              <CalendarClock className="h-4 w-4 text-accent" />
              <span>Horarios y temporizadores</span>
            </div>
            <button
              type="button"
              onClick={onGoToScenes}
              className="text-[11px] font-medium text-accent hover:underline"
            >
              Administrar
            </button>
          </div>
          <div className="mt-3 space-y-2 text-xs">
            {overview?.active_timers && overview.active_timers.length > 0 ? (
              overview.active_timers.slice(0, 2).map((tm) => (
                <div key={tm.id} className="flex items-center justify-between rounded-xl bg-canvas/70 px-3 py-2">
                  <span className="truncate text-text-primary">{tm.label || "Temporizador"}</span>
                  <span className="font-semibold tabular-nums text-accent">
                    {Math.ceil(tm.remaining_seconds / 60)} min
                  </span>
                </div>
              ))
            ) : overview?.next_schedule ? (
              <div className="rounded-xl bg-canvas/70 px-3 py-2 text-text-secondary">
                Próximo: <strong className="text-text-primary">{overview.next_schedule.name}</strong>
              </div>
            ) : (
              <p className="text-text-muted">
                Sin temporizadores activos ni horarios próximos. Probá decir &ldquo;poné un temporizador de 10 minutos&rdquo;.
              </p>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
