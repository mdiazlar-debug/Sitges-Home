import { useEffect, useState } from "react";
import {
  Cable,
  Cloud,
  CloudDrizzle,
  CloudFog,
  CloudLightning,
  CloudMoon,
  CloudRain,
  CloudSun,
  Copy,
  Droplets,
  Mic,
  MicOff,
  Monitor,
  Moon,
  Radio,
  Snowflake,
  Square,
  Sun,
  Wifi,
  WifiOff,
  Wind,
} from "lucide-react";
import { api } from "../services/api";
import type { SystemOverview, WeatherInfo } from "../types/api";
import { WeatherHeaderBackdrop } from "./WeatherHeaderBackdrop";

interface PersistentHeaderProps {
  overview: SystemOverview | null;
  compact?: boolean;
  onToggleVoiceListening: () => Promise<void>;
  onPushToTalk: () => Promise<void>;
  onToggleMicMute: () => Promise<void>;
  onGoToSettings: () => void;
  onGoToVoice: () => void;
  onNotice: (message: string) => void;
}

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

async function copyTextWithFallback(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fallback debajo
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

export function PersistentHeader({
  overview,
  compact = false,
  onToggleVoiceListening,
  onPushToTalk,
  onToggleMicMute,
  onGoToSettings,
  onGoToVoice,
  onNotice,
}: PersistentHeaderProps) {
  const [now, setNow] = useState(() => new Date());
  const [online, setOnline] = useState(() => navigator.onLine);
  const [weather, setWeather] = useState<WeatherInfo | null>(null);
  const [weatherOpen, setWeatherOpen] = useState(false);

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

  const tvMonitor = overview?.tv_monitor;
  const micMuted = overview?.mic_muted ?? false;
  const voiceState = overview?.voice?.state ?? (micMuted ? "muted" : "model_missing");
  const weatherBgEnabled = overview?.display_config?.header_weather_bg !== false;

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

  const net = overview?.network;
  const isOnline = net ? net.online : online;
  const netType = net?.net_type || (isOnline ? "unknown" : "offline");
  const ssid = net?.ssid || null;
  const hostIp = net?.ip || null;
  const remotePort = net?.remote_port || 8766;
  const remoteUrl = hostIp ? `http://${hostIp}:${remotePort}/remote` : null;

  const netLabel =
    !isOnline || netType === "offline"
      ? "Sin conexión"
      : ssid
        ? hostIp
          ? `${ssid} · ${hostIp}`
          : ssid
        : hostIp
          ? `LAN · ${hostIp}`
          : netType === "ethernet"
            ? "Ethernet · En línea"
            : "En línea";

  const handleCopyIp = async () => {
    if (!hostIp) return;
    const copied = await copyTextWithFallback(hostIp);
    if (copied) {
      onNotice(
        remoteUrl ? `IP copiada: ${hostIp} (Remoto: ${remoteUrl})` : `IP copiada: ${hostIp}`
      );
    } else {
      onNotice(`IP local: ${hostIp}${remoteUrl ? ` · ${remoteUrl}` : ""}`);
    }
  };

  return (
    <header
      className={`relative flex flex-col rounded-2xl border border-border bg-surface transition-all ${
        compact ? "gap-2 px-4 py-2.5" : "gap-2.5 px-5 py-3.5"
      }`}
    >
      {/* Capa animada de fondo climático (estrictamente contenida y debajo del texto) */}
      <WeatherHeaderBackdrop weather={weather} enabled={weatherBgEnabled} />

      {/* Fila superior: Hora/Fecha + Clima + Botones de voz */}
      <div className="relative z-10 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-4">
          <div className="flex items-baseline gap-3">
            <span
              className={`font-bold tracking-tight text-text-primary tabular-nums ${
                compact ? "text-2xl" : "text-3xl xl:text-4xl"
              }`}
            >
              {timeString}
            </span>
            <span className="text-xs font-medium text-text-secondary sm:text-sm">{dateString}</span>
          </div>

          {/* Clima real Open-Meteo */}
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
                    className={`flex items-center gap-2 rounded-xl border border-border/80 bg-canvas/75 text-left backdrop-blur-sm transition hover:border-accent/60 ${
                      compact ? "px-2.5 py-1" : "px-3 py-1.5"
                    }`}
                  >
                    <WIcon className="h-4 w-4 shrink-0 text-accent" />
                    {weather?.available && cur ? (
                      <div className="leading-tight">
                        <div className="flex items-baseline gap-1.5">
                          <span className="text-sm font-bold tabular-nums text-text-primary">
                            {Math.round(cur.temperature ?? 0)}°C
                          </span>
                          <span className="text-xs text-text-secondary">{cur.condition}</span>
                        </div>
                        {!compact && today && (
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
                    <div className="absolute left-0 top-12 z-50 w-72 space-y-3 rounded-2xl border border-border bg-surface-elevated p-4 text-xs shadow-2xl">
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
                          <p className="mt-0.5 font-semibold tabular-nums text-text-primary">
                            {cur.apparent_temperature != null
                              ? `${Math.round(cur.apparent_temperature)}°C`
                              : "--"}
                          </p>
                        </div>
                        <div className="rounded-lg bg-canvas/80 p-2">
                          <p className="flex items-center justify-center gap-0.5 text-[10px] text-text-muted">
                            <Droplets className="h-3 w-3 text-accent" /> Humedad
                          </p>
                          <p className="mt-0.5 font-semibold tabular-nums text-text-primary">
                            {cur.humidity != null ? `${cur.humidity}%` : "--"}
                          </p>
                        </div>
                        <div className="rounded-lg bg-canvas/80 p-2">
                          <p className="flex items-center justify-center gap-0.5 text-[10px] text-text-muted">
                            <Wind className="h-3 w-3 text-accent" /> Viento
                          </p>
                          <p className="mt-0.5 font-semibold tabular-nums text-text-primary">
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

        {/* Botones de acción de voz */}
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onToggleVoiceListening}
            title={overview?.voice?.running ? "Detener escucha continua" : "Activar escucha continua"}
            className={`flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
              overview?.voice?.running
                ? "bg-active text-slate-950 hover:bg-emerald-400"
                : "bg-accent text-slate-950 hover:bg-accent-hover"
            }`}
          >
            {overview?.voice?.running ? (
              <Square className="h-3.5 w-3.5" />
            ) : (
              <Mic className="h-3.5 w-3.5" />
            )}
            <span>{overview?.voice?.running ? "Detener" : "Escuchar"}</span>
          </button>
          <button
            type="button"
            onClick={onPushToTalk}
            title="Pulsar para hablar (también interrumpe si está respondiendo)"
            className={`flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-medium backdrop-blur-sm transition ${
              voiceState === "recording"
                ? "animate-pulse border-rose-500 bg-rose-500/20 text-rose-200"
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
            className={`rounded-xl border p-1.5 backdrop-blur-sm transition ${
              micMuted
                ? "border-rose-500/40 bg-rose-500/15 text-rose-300"
                : "border-border bg-canvas/80 text-text-secondary hover:border-accent/60 hover:text-text-primary"
            }`}
          >
            {micMuted ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
          </button>
        </div>
      </div>

      {/* Fila inferior: chips Red (SSID · IP), TV y Estado de voz */}
      <div
        className={`relative z-10 flex flex-wrap items-center gap-2 border-t border-border/50 ${
          compact ? "pt-2" : "pt-2.5"
        }`}
      >
        <button
          type="button"
          disabled={!hostIp}
          onClick={handleCopyIp}
          title={
            remoteUrl
              ? `Clic para copiar IP (${hostIp}) · Remoto móvil: ${remoteUrl}`
              : ssid
                ? `Red Wi-Fi: ${ssid}`
                : netLabel
          }
          className={`flex items-center gap-1.5 rounded-xl border border-border bg-canvas/80 px-2.5 py-1 text-xs backdrop-blur-sm transition ${
            hostIp ? "cursor-pointer hover:border-accent/60 hover:text-text-primary" : "cursor-default"
          }`}
        >
          {!isOnline || netType === "offline" ? (
            <>
              <WifiOff className="h-3.5 w-3.5 text-amber-400" />
              <span className="text-amber-300">Sin conexión</span>
            </>
          ) : netType === "ethernet" ? (
            <>
              <Cable className="h-3.5 w-3.5 text-active" />
              <span className="max-w-[260px] truncate text-text-secondary">{netLabel}</span>
            </>
          ) : (
            <>
              <Wifi className="h-3.5 w-3.5 text-active" />
              <span className="max-w-[260px] truncate text-text-secondary">{netLabel}</span>
            </>
          )}
          {hostIp && <Copy className="h-3 w-3 text-text-muted" />}
        </button>

        <button
          type="button"
          onClick={onGoToSettings}
          className="flex items-center gap-1.5 rounded-xl border border-border bg-canvas/80 px-2.5 py-1 text-xs text-text-secondary backdrop-blur-sm transition hover:border-accent/60 hover:text-text-primary"
        >
          <Monitor className="h-3.5 w-3.5 text-accent" />
          <span>
            {tvMonitor ? `TV: ${tvMonitor.width}×${tvMonitor.height}` : "Configurar pantallas"}
          </span>
        </button>

        <button
          type="button"
          onClick={onGoToVoice}
          title="Abrir configuración de Voz e IAs"
          className={`flex items-center gap-1.5 rounded-xl border px-2.5 py-1 text-xs font-medium backdrop-blur-sm transition ${
            micMuted || voiceState === "muted"
              ? "border-rose-500/40 bg-rose-500/15 text-rose-300"
              : voiceState === "listening" || voiceState === "speaking" || voiceState === "recording"
                ? "border-active/40 bg-active/15 text-active"
                : "border-border bg-canvas/80 text-text-secondary hover:border-accent/60 hover:text-text-primary"
          }`}
        >
          {micMuted ? <MicOff className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5" />}
          <span>{voiceBadgeText}</span>
        </button>
      </div>
    </header>
  );
}
