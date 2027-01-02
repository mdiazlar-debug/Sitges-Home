import { resolveWeatherTheme } from "../utils/weatherTheme";
import type { WeatherInfo } from "../types/api";

interface WeatherHeaderBackdropProps {
  weather: WeatherInfo | null;
  enabled: boolean;
}

const RAIN_LINES = [6, 14, 22, 31, 40, 49, 58, 67, 76, 85, 93];
const SNOW_FLAKES = [9, 20, 33, 46, 59, 72, 84, 92];
const STARS = [
  { x: 10, y: 22, r: 1.2, delay: "0s" },
  { x: 24, y: 14, r: 1.5, delay: "1.1s" },
  { x: 38, y: 30, r: 1.0, delay: "2.3s" },
  { x: 52, y: 18, r: 1.4, delay: "0.7s" },
  { x: 66, y: 28, r: 1.1, delay: "1.9s" },
  { x: 78, y: 15, r: 1.5, delay: "3.1s" },
  { x: 89, y: 26, r: 1.2, delay: "0.4s" },
  { x: 16, y: 58, r: 1.0, delay: "2.7s" },
  { x: 61, y: 52, r: 1.1, delay: "1.5s" },
  { x: 83, y: 56, r: 1.0, delay: "2.0s" },
];

export function WeatherHeaderBackdrop({ weather, enabled }: WeatherHeaderBackdropProps) {
  if (!enabled || !weather?.available || !weather.current) {
    return null;
  }

  const info = resolveWeatherTheme({
    weather_code: weather.current.weather_code,
    is_day: weather.current.is_day,
    wind_speed: weather.current.wind_speed,
    temperature: weather.current.temperature,
  });

  if (info.theme === "default") {
    return null;
  }

  const skyGradient = (() => {
    switch (info.theme) {
      case "sunny_hot":
        return "bg-gradient-to-br from-amber-600/35 via-orange-600/20 to-slate-950/75";
      case "sunny":
        return "bg-gradient-to-br from-sky-600/35 via-amber-400/15 to-slate-950/75";
      case "clear_night":
        return "bg-gradient-to-br from-indigo-950/85 via-slate-900/75 to-slate-950/85";
      case "partly_cloudy":
        return info.isNight
          ? "bg-gradient-to-br from-indigo-950/70 via-slate-800/60 to-slate-950/80"
          : "bg-gradient-to-br from-sky-700/30 via-slate-700/35 to-slate-950/80";
      case "cloudy":
      case "fog":
        return "bg-gradient-to-br from-slate-600/35 via-slate-700/35 to-slate-950/85";
      case "drizzle":
      case "rain":
        return "bg-gradient-to-br from-slate-800/75 via-sky-950/60 to-slate-950/90";
      case "storm":
        return "bg-gradient-to-br from-slate-900/85 via-indigo-950/70 to-slate-950/95";
      case "snow":
        return "bg-gradient-to-br from-sky-900/50 via-cyan-950/45 to-slate-950/85";
      default:
        return "";
    }
  })();

  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 z-0 overflow-hidden rounded-2xl"
    >
      {/* Capa base de cielo */}
      <div className={`absolute inset-0 ${skyGradient}`} />

      {/* Tinte azul hielo si hace frío (<= 8 °C) */}
      {info.isCold && (
        <div className="absolute inset-0 bg-gradient-to-tr from-cyan-500/12 via-sky-400/8 to-transparent" />
      )}

      {/* Halo solar sutil (día despejado / calor) */}
      {(info.theme === "sunny" || info.theme === "sunny_hot") && (
        <div
          className={`absolute -right-10 -top-12 h-44 w-44 rounded-full blur-2xl ${
            info.theme === "sunny_hot" ? "bg-orange-400/30" : "bg-amber-300/22"
          }`}
        />
      )}

      {/* Estrellas sutiles en noche despejada */}
      {info.theme === "clear_night" && (
        <svg className="absolute inset-0 h-full w-full" preserveAspectRatio="none" viewBox="0 0 100 100">
          {STARS.map((st, idx) => (
            <circle
              key={idx}
              cx={st.x}
              cy={st.y}
              r={st.r * 0.45}
              fill="#E2E8F0"
              className="sh-weather-star"
              style={{ animationDelay: st.delay }}
            />
          ))}
        </svg>
      )}

      {/* Nubes translúcidas lentas */}
      {info.hasClouds && (
        <>
          <svg
            className="sh-weather-cloud absolute -left-8 top-0 h-28 w-[62%] opacity-25"
            viewBox="0 0 320 90"
            fill="none"
          >
            <ellipse cx="95" cy="52" rx="70" ry="26" fill="#CBD5E1" />
            <ellipse cx="155" cy="40" rx="58" ry="28" fill="#E2E8F0" />
            <ellipse cx="220" cy="54" rx="64" ry="24" fill="#94A3B8" />
          </svg>
          <svg
            className="sh-weather-cloud-slow absolute -right-10 top-2 h-24 w-[52%] opacity-20"
            viewBox="0 0 300 85"
            fill="none"
          >
            <ellipse cx="100" cy="48" rx="66" ry="22" fill="#94A3B8" />
            <ellipse cx="170" cy="42" rx="58" ry="24" fill="#CBD5E1" />
          </svg>
        </>
      )}

      {/* Niebla suave */}
      {info.theme === "fog" && (
        <div className="absolute inset-0 bg-gradient-to-t from-slate-300/12 via-slate-400/10 to-transparent" />
      )}

      {/* Lluvia / Llovizna / Tormenta */}
      {info.hasRainDrops && (
        <div className="absolute inset-0">
          {RAIN_LINES.map((leftPct, idx) => (
            <span
              key={leftPct}
              className="sh-weather-rain absolute top-0 block w-[1.5px] rounded-full bg-sky-300/60"
              style={{
                left: `${leftPct}%`,
                height: info.theme === "drizzle" ? "14px" : "22px",
                animationDelay: `${(idx * 0.23) % 1.4}s`,
                animationDuration: info.theme === "drizzle" ? "1.8s" : "1.15s",
              }}
            />
          ))}
        </div>
      )}

      {/* Destello muy tenue opcional en tormenta (WMO 95-99) */}
      {info.hasStormFlash && (
        <div className="sh-weather-storm-flash absolute inset-0 bg-sky-100/20" />
      )}

      {/* Copos suaves solo con códigos de nieve */}
      {info.hasSnowFlakes && (
        <div className="absolute inset-0">
          {SNOW_FLAKES.map((leftPct, idx) => (
            <span
              key={leftPct}
              className="sh-weather-snow absolute top-0 block h-1.5 w-1.5 rounded-full bg-sky-100/75"
              style={{
                left: `${leftPct}%`,
                animationDelay: `${(idx * 0.67) % 4.5}s`,
              }}
            />
          ))}
        </div>
      )}

      {/* Ráfagas suaves de viento fuerte (>= 30 km/h) combinables con cualquier cielo */}
      {info.hasWindGusts && (
        <div className="absolute inset-0">
          <div
            className="sh-weather-wind absolute top-[26%] h-[1.5px] w-36 rounded-full bg-gradient-to-r from-transparent via-slate-200/45 to-transparent"
            style={{ animationDelay: "0s" }}
          />
          <div
            className="sh-weather-wind absolute top-[58%] h-[1.5px] w-44 rounded-full bg-gradient-to-r from-transparent via-sky-200/40 to-transparent"
            style={{ animationDelay: "1.4s" }}
          />
          <div
            className="sh-weather-wind absolute top-[78%] h-[1px] w-28 rounded-full bg-gradient-to-r from-transparent via-slate-200/35 to-transparent"
            style={{ animationDelay: "2.6s" }}
          />
        </div>
      )}

      {/* Scrim oscuro semitransparente para garantizar excelente contraste */}
      <div className="absolute inset-0 bg-gradient-to-r from-slate-950/65 via-slate-950/50 to-slate-950/65" />
    </div>
  );
}
