/**
 * Mapeo puro de datos Open-Meteo (weather_code, is_day, wind_speed, temperature)
 * a tema visual animado del fondo climático en el encabezado.
 */

export type WeatherVisualTheme =
  | "sunny"
  | "sunny_hot"
  | "clear_night"
  | "partly_cloudy"
  | "cloudy"
  | "fog"
  | "drizzle"
  | "rain"
  | "storm"
  | "snow"
  | "default";

export interface WeatherThemeInput {
  weather_code?: number | null;
  is_day?: boolean | null;
  wind_speed?: number | null;
  temperature?: number | null;
}

export interface WeatherThemeResult {
  theme: WeatherVisualTheme;
  isNight: boolean;
  isHot: boolean;
  isCold: boolean;
  hasWindGusts: boolean;
  hasSnowFlakes: boolean;
  hasRainDrops: boolean;
  hasStormFlash: boolean;
  hasClouds: boolean;
}

const SNOW_CODES = new Set([71, 73, 75, 77, 85, 86]);
const DRIZZLE_CODES = new Set([51, 53, 55, 56, 57]);
const RAIN_CODES = new Set([61, 63, 65, 66, 67, 80, 81, 82]);
const STORM_CODES = new Set([95, 96, 99]);
const FOG_CODES = new Set([45, 48]);

export function resolveWeatherTheme(input?: WeatherThemeInput | null): WeatherThemeResult {
  if (!input || input.weather_code === undefined || input.weather_code === null) {
    return {
      theme: "default",
      isNight: false,
      isHot: false,
      isCold: false,
      hasWindGusts: false,
      hasSnowFlakes: false,
      hasRainDrops: false,
      hasStormFlash: false,
      hasClouds: false,
    };
  }

  const code = Number(input.weather_code);
  const isDay = input.is_day !== false;
  const temp = input.temperature != null ? Number(input.temperature) : null;
  const wind = input.wind_speed != null ? Number(input.wind_speed) : null;

  const isHot = temp !== null && temp >= 33;
  const isCold = temp !== null && temp <= 8;
  const hasWindGusts = wind !== null && wind >= 30;

  let theme: WeatherVisualTheme = "cloudy";
  if (STORM_CODES.has(code)) {
    theme = "storm";
  } else if (SNOW_CODES.has(code)) {
    theme = "snow";
  } else if (RAIN_CODES.has(code)) {
    theme = "rain";
  } else if (DRIZZLE_CODES.has(code)) {
    theme = "drizzle";
  } else if (FOG_CODES.has(code)) {
    theme = "fog";
  } else if (code === 0 || code === 1) {
    if (!isDay) {
      theme = "clear_night";
    } else {
      theme = isHot ? "sunny_hot" : "sunny";
    }
  } else if (code === 2) {
    theme = "partly_cloudy";
  } else {
    theme = "cloudy";
  }

  return {
    theme,
    isNight: !isDay,
    isHot,
    isCold,
    hasWindGusts,
    hasSnowFlakes: theme === "snow",
    hasRainDrops: theme === "drizzle" || theme === "rain" || theme === "storm",
    hasStormFlash: theme === "storm",
    hasClouds:
      theme === "partly_cloudy" ||
      theme === "cloudy" ||
      theme === "fog" ||
      theme === "drizzle" ||
      theme === "rain" ||
      theme === "storm",
  };
}
