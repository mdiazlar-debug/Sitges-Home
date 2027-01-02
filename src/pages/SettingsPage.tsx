import { useEffect, useRef, useState } from "react";
import { Coffee, FileText, FolderOpen, Info, Monitor, Moon, Power, RefreshCw, ShieldAlert, Trash2 } from "lucide-react";
import { BackupAccountSection } from "../components/BackupAccountSection";
import { ToggleSwitch } from "../components/ToggleSwitch";
import { BRANDING } from "../config/branding";
import type { DisplayConfig, LoggingStatus, MonitorInfo, OverlayPosition, SystemOverview } from "../types/api";

interface SettingsPageProps {
  overview: SystemOverview | null;
  dataDir: string;
  onRefreshMonitors: () => Promise<void>;
  onSaveDisplays: (config: DisplayConfig) => Promise<void>;
  onSaveKeepAwake: (payload: {
    enabled: boolean;
    keep_display_on: boolean;
    only_when_plugged_in: boolean;
  }) => Promise<void>;
  onPowerAction: (action: "sleep" | "shutdown") => Promise<void>;
  onNotice: (message: string) => void;
}

export function SettingsPage({
  overview,
  dataDir,
  onRefreshMonitors,
  onSaveDisplays,
  onSaveKeepAwake,
  onPowerAction,
  onNotice,
}: SettingsPageProps) {
  const monitors: MonitorInfo[] = overview?.monitors ?? [];
  const [controlMon, setControlMon] = useState<string>(
    overview?.display_config.control_monitor_id ?? ""
  );
  const [tvMon, setTvMon] = useState<string>(overview?.display_config.tv_monitor_id ?? "");
  const [overlayMon, setOverlayMon] = useState<string>(
    overview?.display_config.overlay_monitor_id ?? ""
  );
  const [overlayPos, setOverlayPos] = useState<OverlayPosition>(
    overview?.display_config.overlay_position ?? "top_center"
  );
  const [latDraft, setLatDraft] = useState<string>(
    overview?.location?.latitude != null ? String(overview.location.latitude) : ""
  );
  const [lonDraft, setLonDraft] = useState<string>(
    overview?.location?.longitude != null ? String(overview.location.longitude) : ""
  );
  const [tzDraft, setTzDraft] = useState<string>(
    overview?.location?.timezone ?? "America/Argentina/Buenos_Aires"
  );
  const [autostart, setAutostart] = useState<boolean>(false);
  const [savingAutostart, setSavingAutostart] = useState<boolean>(false);
  const [autoListen, setAutoListen] = useState<boolean>(
    Boolean(overview?.voice?.config?.voice_auto_listen_on_start)
  );
  const [savingAutoListen, setSavingAutoListen] = useState<boolean>(false);
  const [savingKeepAwake, setSavingKeepAwake] = useState<boolean>(false);
  const [savingDisplays, setSavingDisplays] = useState(false);
  const [headerWeatherBg, setHeaderWeatherBg] = useState<boolean>(
    overview?.display_config?.header_weather_bg !== false
  );
  const [savingWeatherBg, setSavingWeatherBg] = useState(false);
  const [logStatus, setLogStatus] = useState<LoggingStatus | null>(null);
  const [savingVerboseLog, setSavingVerboseLog] = useState(false);
  const initializedDisplaysRef = useRef(false);

  const savedControl = overview?.display_config.control_monitor_id ?? "";
  const savedTv = overview?.display_config.tv_monitor_id ?? "";
  const savedOverlay = overview?.display_config.overlay_monitor_id ?? "";
  const savedPos: OverlayPosition = overview?.display_config.overlay_position ?? "top_center";

  const hasUnsavedDisplays =
    controlMon !== savedControl ||
    tvMon !== savedTv ||
    overlayMon !== savedOverlay ||
    overlayPos !== savedPos;

  useEffect(() => {
    if (!overview?.display_config) return;
    // Inicializar una sola vez al cargar para nunca pisar cambios sin guardar durante la vista previa
    if (!initializedDisplaysRef.current) {
      initializedDisplaysRef.current = true;
      setControlMon(savedControl);
      setTvMon(savedTv);
      setOverlayMon(savedOverlay);
      setOverlayPos(savedPos);
      if (overview?.location) {
        setLatDraft(overview.location.latitude != null ? String(overview.location.latitude) : "");
        setLonDraft(overview.location.longitude != null ? String(overview.location.longitude) : "");
        setTzDraft(overview.location.timezone || "America/Argentina/Buenos_Aires");
      }
    }
  }, [overview?.display_config, overview?.location, savedControl, savedTv, savedOverlay, savedPos]);

  useEffect(() => {
    if (typeof overview?.display_config?.header_weather_bg === "boolean") {
      setHeaderWeatherBg(overview.display_config.header_weather_bg);
    }
  }, [overview?.display_config?.header_weather_bg]);

  const handleToggleHeaderWeatherBg = async (next: boolean) => {
    if (savingWeatherBg) return;
    const prev = headerWeatherBg;
    setSavingWeatherBg(true);
    try {
      await onSaveDisplays({
        control_monitor_id: savedControl || null,
        tv_monitor_id: savedTv || null,
        overlay_monitor_id: savedOverlay || null,
        overlay_position: savedPos,
        header_weather_bg: next,
      });
      setHeaderWeatherBg(next);
      onNotice(
        next
          ? "Guardado · Fondo climático en encabezado activado."
          : "Guardado · Fondo climático en encabezado desactivado."
      );
    } catch (err) {
      setHeaderWeatherBg(prev);
      onNotice(err instanceof Error ? err.message : "No se pudo guardar la preferencia visual.");
    } finally {
      setSavingWeatherBg(false);
    }
  };

  useEffect(() => {
    if (overview?.voice?.config && typeof overview.voice.config.voice_auto_listen_on_start === "boolean") {
      setAutoListen(overview.voice.config.voice_auto_listen_on_start);
    }
  }, [overview?.voice?.config?.voice_auto_listen_on_start]);

  useEffect(() => {
    void import("../services/api").then(({ api }) => {
      api
        .getConfig()
        .then((res) => {
          const v = (res.config?.voice as Record<string, unknown> | undefined)?.voice_auto_listen_on_start;
          if (typeof v === "boolean") setAutoListen(v);
        })
        .catch(() => {});
      api
        .getLoggingStatus()
        .then((st) => setLogStatus(st))
        .catch(() => {});
    });
  }, []);

  const formatLogBytes = (b: number) => {
    if (b < 1024) return `${b} B`;
    if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
    return `${(b / (1024 * 1024)).toFixed(2)} MB`;
  };

  const handleToggleVerboseLog = async (next: boolean) => {
    if (savingVerboseLog) return;
    setSavingVerboseLog(true);
    try {
      const { api } = await import("../services/api");
      const st = await api.updateLoggingConfig(next);
      setLogStatus(st);
      onNotice(
        st.verbose_logging
          ? "Guardado · Registro detallado activado en backend.log."
          : "Guardado · Registro detallado desactivado (solo errores y arranque)."
      );
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo cambiar el nivel de log.");
    } finally {
      setSavingVerboseLog(false);
    }
  };

  const handleToggleAutoListen = async (next: boolean) => {
    if (savingAutoListen) return;
    const prev = autoListen;
    setSavingAutoListen(true);
    try {
      const { api } = await import("../services/api");
      const res = await api.updateVoiceConfig({ voice_auto_listen_on_start: next });
      const confirmed =
        typeof (res as { voice?: { voice_auto_listen_on_start?: boolean } })?.voice
          ?.voice_auto_listen_on_start === "boolean"
          ? Boolean(
              (res as { voice?: { voice_auto_listen_on_start?: boolean } }).voice
                ?.voice_auto_listen_on_start
            )
          : next;
      setAutoListen(confirmed);
      await onRefreshMonitors();
      onNotice(
        confirmed
          ? "Guardado · Auto-escucha activada."
          : "Guardado · Auto-escucha desactivada."
      );
    } catch (err) {
      setAutoListen(prev);
      onNotice(err instanceof Error ? err.message : "No se pudo guardar la preferencia.");
    } finally {
      setSavingAutoListen(false);
    }
  };

  const handleSaveKeepAwakeSafe = async (payload: {
    enabled: boolean;
    keep_display_on: boolean;
    only_when_plugged_in: boolean;
  }) => {
    if (savingKeepAwake) return;
    setSavingKeepAwake(true);
    try {
      await onSaveKeepAwake(payload);
      onNotice("Guardado · Preferencia de energía actualizada.");
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo guardar Keep-Awake.");
    } finally {
      setSavingKeepAwake(false);
    }
  };

  useEffect(() => {
    // Consultar estado de autostart si corre dentro de Tauri v2
    const checkAutostart = async () => {
      try {
        if ("__TAURI_INTERNALS__" in window) {
          const mod = await import("@tauri-apps/plugin-autostart");
          setAutostart(await mod.isEnabled());
        }
      } catch {
        // En navegador web estándar no aplica
      }
    };
    checkAutostart();
  }, []);

  const handleToggleAutostart = async (next: boolean) => {
    if (savingAutostart) return;
    const prev = autostart;
    setSavingAutostart(true);
    try {
      if ("__TAURI_INTERNALS__" in window) {
        const mod = await import("@tauri-apps/plugin-autostart");
        if (next) await mod.enable();
        else await mod.disable();
        setAutostart(next);
        onNotice(
          next
            ? "Guardado · Autoarranque con Windows activado."
            : "Guardado · Autoarranque desactivado."
        );
      } else {
        setAutostart(next);
        onNotice("El autoarranque nativo se aplica al ejecutar la app de escritorio Tauri.");
      }
    } catch (err) {
      setAutostart(prev);
      onNotice(err instanceof Error ? err.message : "No se pudo cambiar el autoarranque.");
    } finally {
      setSavingAutostart(false);
    }
  };

  const handleSaveDisplays = async () => {
    setSavingDisplays(true);
    try {
      await onSaveDisplays({
        control_monitor_id: controlMon || null,
        tv_monitor_id: tvMon || null,
        overlay_monitor_id: overlayMon || null,
        overlay_position: overlayPos,
      });
      onNotice("Configuración de pantallas guardada.");
    } finally {
      setSavingDisplays(false);
    }
  };

  const ka = overview?.keep_awake;

  return (
    <div className="mx-auto max-w-5xl space-y-6 pb-8">
      <div>
        <h1 className="text-2xl font-bold text-text-primary">Ajustes</h1>
        <p className="mt-1 text-sm text-text-secondary">
          Configurá tus pantallas (notebook + TV), comportamiento de energía y preferencias locales.
        </p>
      </div>

      {/* Sección Pantallas (Multi-monitor "Ampliar pantalla") */}
      <section className="rounded-2xl border border-border bg-surface p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent/15 text-accent">
              <Monitor className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2.5">
                <h2 className="text-lg font-semibold text-text-primary">Pantallas (Multi-Monitor)</h2>
                {hasUnsavedDisplays && (
                  <span className="rounded-md border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 text-[11px] font-medium text-amber-300">
                    Cambios sin guardar
                  </span>
                )}
              </div>
              <p className="text-xs text-text-muted">
                Ideal para modo &ldquo;Ampliar pantalla&rdquo; en Windows: controlá en la notebook y reproducí en la TV.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onRefreshMonitors}
            className="flex items-center gap-2 rounded-xl border border-border bg-canvas px-3.5 py-2 text-xs font-medium text-text-secondary hover:border-accent/60 hover:text-text-primary"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Detectar pantallas</span>
          </button>
        </div>

        {/* Lista de monitores detectados */}
        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
          {monitors.map((mon) => (
            <div
              key={mon.id}
              className="rounded-xl border border-border bg-canvas/70 px-4 py-3 text-xs"
            >
              <div className="flex items-center justify-between">
                <span className="font-semibold text-text-primary">{mon.name}</span>
                {mon.is_primary && (
                  <span className="rounded bg-accent/15 px-2 py-0.5 text-[10px] font-medium text-accent">
                    Principal
                  </span>
                )}
              </div>
              <p className="mt-1 text-text-muted">
                ID: <code>{mon.id}</code> · Posición ({mon.x}, {mon.y}) · {mon.width}×{mon.height}
              </p>
            </div>
          ))}
        </div>

        <div className="mt-5 grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
          <div>
            <label className="mb-1.5 block text-xs font-medium text-text-secondary">
              Monitor de Control ({BRANDING.appName})
            </label>
            <select
              value={controlMon}
              onChange={(e) => setControlMon(e.target.value)}
              className="w-full rounded-xl border border-border bg-canvas px-3 py-2.5 text-sm text-text-primary outline-none focus:border-accent"
            >
              <option value="">Automático (Principal)</option>
              {monitors.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-text-secondary">
              Monitor de Reproducción / TV
            </label>
            <select
              value={tvMon}
              onChange={(e) => setTvMon(e.target.value)}
              className="w-full rounded-xl border border-border bg-canvas px-3 py-2.5 text-sm text-text-primary outline-none focus:border-accent"
            >
              <option value="">Automático (Secundaria si hay TV)</option>
              {monitors.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-text-secondary">
              Monitor del overlay de voz
            </label>
            <select
              value={overlayMon}
              onChange={(e) => setOverlayMon(e.target.value)}
              className="w-full rounded-xl border border-border bg-canvas px-3 py-2.5 text-sm text-text-primary outline-none focus:border-accent"
            >
              <option value="">Mismo que Monitor TV</option>
              {monitors.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-text-secondary">
              Posición del overlay
            </label>
            <select
              value={overlayPos}
              onChange={(e) => setOverlayPos(e.target.value as OverlayPosition)}
              className="w-full rounded-xl border border-border bg-canvas px-3 py-2.5 text-sm text-text-primary outline-none focus:border-accent"
            >
              <option value="top_center">Arriba al centro (recomendado)</option>
              <option value="bottom_center">Abajo al centro</option>
              <option value="top_right">Arriba a la derecha</option>
              <option value="bottom_right">Abajo a la derecha</option>
            </select>
          </div>
        </div>

        <div className="mt-4 flex items-center justify-between gap-4 rounded-xl border border-border bg-canvas/60 px-4 py-3">
          <div>
            <p className="text-sm font-medium text-text-primary">Fondo climático en encabezado</p>
            <p className="text-xs text-text-muted">
              Muestra un fondo animado liviano acorde al clima actual (Open-Meteo) respetando contraste y reducción de movimiento.
            </p>
          </div>
          <ToggleSwitch
            checked={headerWeatherBg}
            disabled={savingWeatherBg}
            ariaLabel="Fondo climático en encabezado"
            onChange={handleToggleHeaderWeatherBg}
          />
        </div>

        <div className="mt-4 flex flex-wrap justify-end gap-2.5">
          <button
            type="button"
            onClick={async () => {
              const { api } = await import("../services/api");
              await api.testOverlayPosition({
                monitor_id: overlayMon || tvMon || null,
                overlay_position: overlayPos,
              });
              onNotice("Mostrando vista previa del overlay por 3 segundos...");
            }}
            className="rounded-xl border border-border bg-canvas px-4 py-2.5 text-sm font-medium text-text-secondary transition hover:border-accent/60 hover:text-text-primary"
          >
            Probar posición del overlay
          </button>
          <button
            type="button"
            disabled={savingDisplays}
            onClick={handleSaveDisplays}
            className="rounded-xl bg-accent px-5 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-accent-hover disabled:opacity-50"
          >
            {savingDisplays ? "Guardando..." : "Guardar pantallas"}
          </button>
        </div>
      </section>

      {/* Sección Energía y Keep-Awake */}
      <section className="rounded-2xl border border-border bg-surface p-6">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-active/15 text-active">
            <Coffee className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-lg font-semibold text-text-primary">Energía y Keep-Awake</h2>
            <p className="text-xs text-text-muted">
              Usa <code>SetThreadExecutionState</code> en Windows y se restaura automáticamente al cerrar {BRANDING.appName}.
            </p>
          </div>
        </div>

        <div className="mt-4 space-y-3">
          <div
            onClick={() =>
              void handleSaveKeepAwakeSafe({
                enabled: !Boolean(ka?.enabled),
                keep_display_on: Boolean(ka?.keep_display_on),
                only_when_plugged_in: Boolean(ka?.only_when_plugged_in ?? true),
              })
            }
            className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-4 py-3"
          >
            <div>
              <p className="text-sm font-medium text-text-primary">Mantener PC despierta</p>
              <p className="text-xs text-text-muted">
                Evita que el equipo entre en suspensión mientras usás el centro de control.
              </p>
            </div>
            <ToggleSwitch
              checked={Boolean(ka?.enabled)}
              disabled={savingKeepAwake}
              onChange={(next) =>
                void handleSaveKeepAwakeSafe({
                  enabled: next,
                  keep_display_on: Boolean(ka?.keep_display_on),
                  only_when_plugged_in: Boolean(ka?.only_when_plugged_in ?? true),
                })
              }
              ariaLabel="Mantener PC despierta"
            />
          </div>

          <div
            onClick={() =>
              void handleSaveKeepAwakeSafe({
                enabled: Boolean(ka?.enabled),
                keep_display_on: !Boolean(ka?.keep_display_on),
                only_when_plugged_in: Boolean(ka?.only_when_plugged_in ?? true),
              })
            }
            className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-4 py-3"
          >
            <div>
              <p className="text-sm font-medium text-text-primary">
                Mantener pantalla encendida
              </p>
              <p className="text-xs text-text-muted">
                Evita que se apague la pantalla o la salida HDMI hacia la TV.
              </p>
            </div>
            <ToggleSwitch
              checked={Boolean(ka?.keep_display_on)}
              disabled={savingKeepAwake}
              onChange={(next) =>
                void handleSaveKeepAwakeSafe({
                  enabled: Boolean(ka?.enabled),
                  keep_display_on: next,
                  only_when_plugged_in: Boolean(ka?.only_when_plugged_in ?? true),
                })
              }
              ariaLabel="Mantener pantalla encendida"
            />
          </div>

          <div
            onClick={() =>
              void handleSaveKeepAwakeSafe({
                enabled: Boolean(ka?.enabled),
                keep_display_on: Boolean(ka?.keep_display_on),
                only_when_plugged_in: !Boolean(ka?.only_when_plugged_in ?? true),
              })
            }
            className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-4 py-3"
          >
            <div>
              <p className="text-sm font-medium text-text-primary">
                Solo mientras esté enchufada a la corriente
              </p>
              <p className="text-xs text-text-muted">
                Estado actual:{" "}
                {ka?.ac_plugged_in ? "Conectada a corriente AC" : "Usando batería"}
                {ka?.battery_percent !== null && ka?.battery_percent !== undefined
                  ? ` (${ka.battery_percent}%)`
                  : ""}
                .
              </p>
            </div>
            <ToggleSwitch
              checked={Boolean(ka?.only_when_plugged_in ?? true)}
              disabled={savingKeepAwake}
              onChange={(next) =>
                void handleSaveKeepAwakeSafe({
                  enabled: Boolean(ka?.enabled),
                  keep_display_on: Boolean(ka?.keep_display_on),
                  only_when_plugged_in: next,
                })
              }
              ariaLabel="Solo mientras esté enchufada a la corriente"
            />
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
          <div className="flex items-center gap-2 text-xs text-text-muted">
            <ShieldAlert className="h-4 w-4 text-amber-400" />
            <span>
              La opción avanzada &ldquo;Usar con tapa cerrada&rdquo; (powercfg + UAC) se agregará con restauración guiada.
            </span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onPowerAction("sleep")}
              className="flex items-center gap-2 rounded-xl border border-border bg-canvas px-3.5 py-2 text-xs font-medium text-text-secondary hover:border-accent/60 hover:text-text-primary"
            >
              <Moon className="h-4 w-4" />
              <span>Suspender PC</span>
            </button>
          </div>
        </div>
      </section>

      {/* Ubicación local para amanecer / atardecer (sin coordenadas hardcodeadas) */}
      <section className="rounded-2xl border border-border bg-surface p-6">
        <h2 className="text-lg font-semibold text-text-primary">
          Ubicación local (para amanecer y atardecer)
        </h2>
        <p className="mt-1 text-xs text-text-muted">
          Ingresá tus coordenadas para programar horarios automáticos al amanecer o atardecer.
          {overview?.solar?.configured && (
            <span className="ml-2 text-active">
              Hoy: amanecer {overview.solar.sunrise_hhmm} · atardecer {overview.solar.sunset_hhmm}
            </span>
          )}
        </p>
        <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div>
            <label className="mb-1 block text-xs font-medium text-text-secondary">Latitud</label>
            <input
              type="text"
              value={latDraft}
              onChange={(e) => setLatDraft(e.target.value)}
              placeholder="Ej. -34.6037"
              className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-text-secondary">Longitud</label>
            <input
              type="text"
              value={lonDraft}
              onChange={(e) => setLonDraft(e.target.value)}
              placeholder="Ej. -58.3816"
              className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-text-secondary">Zona horaria</label>
            <input
              type="text"
              value={tzDraft}
              onChange={(e) => setTzDraft(e.target.value)}
              className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary"
            />
          </div>
        </div>
        <div className="mt-4 flex justify-end">
          <button
            type="button"
            onClick={async () => {
              const { api } = await import("../services/api");
              const lat = latDraft.trim() === "" ? null : Number(latDraft);
              const lon = lonDraft.trim() === "" ? null : Number(lonDraft);
              if ((lat !== null && Number.isNaN(lat)) || (lon !== null && Number.isNaN(lon))) {
                onNotice("Ingresá valores numéricos válidos de latitud y longitud.");
                return;
              }
              await api.updateLocation({ latitude: lat, longitude: lon, timezone: tzDraft.trim() || "America/Argentina/Buenos_Aires" });
              onNotice("Ubicación local guardada.");
            }}
            className="rounded-xl bg-accent px-5 py-2 text-sm font-semibold text-slate-950 hover:bg-accent-hover"
          >
            Guardar ubicación
          </button>
        </div>
      </section>

      {/* Inicio con Windows */}
      <section className="rounded-2xl border border-border bg-surface p-5">
        <div className="flex items-center gap-2 text-base font-semibold text-text-primary">
          <Power className="h-4 w-4 text-accent" />
          <span>Inicio con Windows</span>
        </div>
        <p className="mt-1 text-xs text-text-muted">
          Iniciá {BRANDING.appName} automáticamente en la bandeja del sistema al encender la PC.
        </p>
        <div className="mt-4 flex items-center justify-between rounded-xl border border-border bg-canvas/70 px-4 py-3">
          <span className="text-sm text-text-primary">Autoarranque con Windows</span>
          <ToggleSwitch
            checked={autostart}
            disabled={savingAutostart}
            onChange={(next) => void handleToggleAutostart(next)}
            ariaLabel="Autoarranque con Windows"
          />
        </div>

        <div className="mt-3 flex items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-4 py-3">
          <div>
            <p className="text-sm font-medium text-text-primary">
              Iniciar escucha de voz automáticamente al abrir Sitges Home
            </p>
            <p className="text-xs text-text-muted">
              Activa la detección de la palabra de activación apenas inicia la app.
            </p>
          </div>
          <ToggleSwitch
            checked={autoListen}
            disabled={savingAutoListen}
            onChange={(next) => void handleToggleAutoListen(next)}
            ariaLabel="Iniciar escucha de voz automáticamente al abrir Sitges Home"
          />
        </div>
      </section>

      {/* Respaldo cifrado (.sitgesbackup) y Cuenta Google Drive (opcional) */}
      <BackupAccountSection onNotice={onNotice} onRefreshGlobal={onRefreshMonitors} />

      {/* Diagnóstico y registro en backend.log */}
      <section className="rounded-2xl border border-border bg-surface p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-base font-semibold text-text-primary">
            <FileText className="h-4 w-4 text-accent" />
            <span>Diagnóstico y registro</span>
            {logStatus?.verbose_logging && (
              <span className="rounded-full bg-amber-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-amber-300">
                Log activo
              </span>
            )}
          </div>
          <span className="text-xs text-text-muted">
            backend.log: <strong className="text-text-secondary">{formatLogBytes(logStatus?.size_bytes ?? 0)}</strong>
          </span>
        </div>

        <div className="flex items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-4 py-3">
          <div>
            <p className="text-sm font-medium text-text-primary">
              Registro detallado en backend.log
            </p>
            <p className="text-xs text-text-muted">
              Apagado (recomendado) guarda únicamente el arranque y errores/advertencias. Encendido registra eventos [vosk], [stt] y [tv] con rotación automática (2 MB × 2).
            </p>
          </div>
          <ToggleSwitch
            checked={Boolean(logStatus?.verbose_logging)}
            disabled={savingVerboseLog}
            onChange={(next) => void handleToggleVerboseLog(next)}
            ariaLabel="Registro detallado en backend.log"
          />
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2">
          <button
            type="button"
            onClick={async () => {
              const { api } = await import("../services/api");
              const res = await api.openLogsFolder();
              if (!res.ok) onNotice(res.error || "No se pudo abrir la carpeta de logs.");
            }}
            className="flex items-center gap-1.5 rounded-xl border border-border bg-canvas px-3.5 py-2 text-xs font-medium text-text-secondary hover:border-accent/60 hover:text-text-primary"
          >
            <FolderOpen className="h-3.5 w-3.5" />
            <span>Abrir carpeta de logs</span>
          </button>
          <button
            type="button"
            onClick={async () => {
              const { api } = await import("../services/api");
              const st = await api.clearLogFile();
              setLogStatus(st);
              onNotice("Archivo backend.log vaciado.");
            }}
            className="flex items-center gap-1.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2 text-xs font-medium text-rose-300 hover:bg-rose-500/20"
          >
            <Trash2 className="h-3.5 w-3.5" />
            <span>Vaciar log</span>
          </button>
        </div>
      </section>

      {/* Información de la aplicación */}
      <section className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-border bg-surface/70 px-5 py-4 text-xs text-text-muted">
        <div className="flex items-center gap-2">
          <Info className="h-4 w-4 text-accent" />
          <span>
            {BRANDING.appName} v{BRANDING.appVersion} · Licencia {BRANDING.appLicense} · Datos locales:{" "}
            <code className="text-slate-300">{dataDir || "..."}</code>
          </span>
        </div>
      </section>
    </div>
  );
}
