import { useCallback, useEffect, useState } from "react";
import {
  CalendarClock,
  Clock,
  Hourglass,
  Pencil,
  Play,
  Plus,
  Sparkles,
  Square,
  Sun,
  Timer,
  Trash2,
  Zap,
} from "lucide-react";
import { ConditionalRulesTab } from "../components/ConditionalRulesTab";
import {
  SceneEditorModal,
  type DomoticsDeviceOption,
  type TvDeviceOption,
} from "../components/SceneEditorModal";
import { ToggleSwitch } from "../components/ToggleSwitch";
import { api } from "../services/api";
import type {
  LauncherApp,
  SceneItem,
  ScheduleItem,
  SolarInfo,
  StopwatchStatus,
  TimerItem,
} from "../types/api";

interface ScenesSchedulesPageProps {
  onNotice: (message: string) => void;
  onRefreshGlobal: () => Promise<void>;
}

type TabKey = "scenes" | "schedules" | "rules" | "timers" | "stopwatch";

function formatHms(totalSeconds: number): string {
  const safe = Math.max(0, Math.floor(totalSeconds));
  const h = Math.floor(safe / 3600);
  const m = Math.floor((safe % 3600) / 60);
  const s = safe % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function formatDateTimeShort(iso: string): string {
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString("es-AR", {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  } catch {
    return iso;
  }
}

export function ScenesSchedulesPage({ onNotice, onRefreshGlobal }: ScenesSchedulesPageProps) {
  const [tab, setTab] = useState<TabKey>("scenes");
  const [scenes, setScenes] = useState<SceneItem[]>([]);
  const [schedules, setSchedules] = useState<ScheduleItem[]>([]);
  const [solar, setSolar] = useState<SolarInfo | null>(null);
  const [timers, setTimers] = useState<TimerItem[]>([]);

  // Recursos para el editor visual de escenas
  const [domoticsDevices, setDomoticsDevices] = useState<DomoticsDeviceOption[]>([]);
  const [tvs, setTvs] = useState<TvDeviceOption[]>([]);
  const [launcherApps, setLauncherApps] = useState<LauncherApp[]>([]);

  // Modal editor de escena (null = cerrado; { mode: "new" } o { mode: "edit", scene })
  const [editorState, setEditorState] = useState<
    { mode: "new" } | { mode: "edit"; scene: SceneItem } | null
  >(null);

  // Form nuevo horario
  const [schedName, setSchedName] = useState("");
  const [schedTrigger, setSchedTrigger] = useState<"fixed" | "sunrise" | "sunset">("fixed");
  const [schedTime, setSchedTime] = useState("20:00");
  const [schedOffset, setSchedOffset] = useState("0");
  const [schedSceneId, setSchedSceneId] = useState("");
  const [schedRetryOffline, setSchedRetryOffline] = useState(true);

  // Form nuevo temporizador
  const [timerMinutes, setTimerMinutes] = useState("10");
  const [timerLabel, setTimerLabel] = useState("");

  // Cronómetro persistido en SQLite
  const [stopwatch, setStopwatch] = useState<StopwatchStatus>({
    running: false,
    label: "",
    started_at: null,
    elapsed_seconds: 0,
    logs: [],
  });
  const [swLabelInput, setSwLabelInput] = useState("");
  const [swLiveSeconds, setSwLiveSeconds] = useState(0);

  const loadEditorResources = useCallback(async () => {
    const devOpts: DomoticsDeviceOption[] = [];
    try {
      const tuyaRes = await api.listTuyaDevices();
      for (const d of tuyaRes.devices || []) {
        if (d.supports_power === false) continue;
        devOpts.push({
          id: String(d.id),
          name: String(d.name),
          provider: "tuya_lan",
          providerLabel: d.control_mode === "smartlife_cloud" ? "Smart Life" : "Tuya LAN",
        });
      }
    } catch {
      // fixture desactivado
    }
    try {
      const sonoffRes = await api.listSonoffDevices();
      for (const d of sonoffRes.devices || []) {
        devOpts.push({
          id: String(d.id),
          name: String(d.name),
          provider: "sonoff_lan",
          providerLabel: "Sonoff",
        });
      }
    } catch {
      // fixture desactivado
    }
    try {
      const fxRes = await api.listFixtures();
      const haEnabled = fxRes.fixtures.some((f) => f.id === "home_assistant" && f.enabled);
      if (haEnabled) {
        const haRes = await api.listHaEntities();
        for (const e of haRes.entities || []) {
          devOpts.push({
            id: String(e.entity_id),
            name: String(e.name || e.entity_id),
            provider: "home_assistant",
            providerLabel: "Home Assistant",
          });
        }
      }
    } catch {
      // ignore
    }
    setDomoticsDevices(devOpts);

    try {
      const tvRes = await api.listAndroidTvs();
      setTvs((tvRes.tvs || []).map((t) => ({ id: String(t.id), name: String(t.name) })));
    } catch {
      setTvs([]);
    }

    try {
      const appRes = await api.listApps();
      setLauncherApps(appRes.apps || []);
    } catch {
      setLauncherApps([]);
    }
  }, []);

  const loadAll = useCallback(async () => {
    try {
      const [scRes, shRes, tmRes, swRes] = await Promise.all([
        api.listScenes(),
        api.listSchedules(),
        api.listTimers(true),
        api.getStopwatch(),
      ]);
      setScenes(scRes.scenes);
      setSchedules(shRes.schedules);
      setSolar(shRes.solar);
      setTimers(tmRes.timers);
      setStopwatch(swRes);
      if (swRes.running && swRes.started_at) {
        setSwLabelInput(swRes.label || "");
      }
      if (!schedSceneId && scRes.scenes.length > 0) {
        setSchedSceneId(scRes.scenes[0].id);
      }
    } catch {
      // ignore
    }
  }, [schedSceneId]);

  useEffect(() => {
    loadAll();
    loadEditorResources();
    const iv = window.setInterval(() => {
      void api.listTimers(true).then((r) => setTimers(r.timers)).catch(() => {});
    }, 1000);
    return () => window.clearInterval(iv);
  }, [loadAll, loadEditorResources]);

  // Reloj en vivo del cronómetro basado en started_at persistido
  useEffect(() => {
    if (!stopwatch.running || !stopwatch.started_at) {
      setSwLiveSeconds(0);
      return;
    }
    const updateTick = () => {
      const startedMs = new Date(stopwatch.started_at!).getTime();
      if (!Number.isNaN(startedMs)) {
        setSwLiveSeconds(Math.max(0, Math.floor((Date.now() - startedMs) / 1000)));
      }
    };
    updateTick();
    const iv = window.setInterval(updateTick, 500);
    return () => window.clearInterval(iv);
  }, [stopwatch.running, stopwatch.started_at]);

  const formatRemaining = (secs: number) => {
    const m = Math.floor(secs / 60);
    const s = secs % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  };

  const describeStep = (st: { type: string; params: Record<string, unknown>; delay_seconds?: number }) => {
    const delaySuffix = st.delay_seconds ? ` (+${st.delay_seconds}s)` : "";
    if (st.type === "tuya_power" || st.type === "sonoff_power") {
      const dev = domoticsDevices.find((d) => d.id === String(st.params.device_id));
      const label = dev ? dev.name : String(st.params.device_id || "Dispositivo");
      return `${st.params.on ? "Encender" : "Apagar"} ${label}${delaySuffix}`;
    }
    if (st.type === "ha_action") {
      const dev = domoticsDevices.find((d) => d.id === String(st.params.entity_id));
      return `${st.params.action === "turn_off" ? "Apagar" : "Encender"} ${dev ? dev.name : st.params.entity_id}${delaySuffix}`;
    }
    if (st.type === "android_tv_key") {
      const tv = tvs.find((t) => t.id === String(st.params.tv_id));
      return `TV ${tv ? tv.name : ""}: ${String(st.params.key || "POWER")}${delaySuffix}`;
    }
    if (st.type === "launch_app") {
      const app = launcherApps.find((a) => a.id === String(st.params.app_id));
      return `Abrir ${app ? app.name : String(st.params.app_id || "App")}${delaySuffix}`;
    }
    if (st.type === "pc_volume") return `Volumen PC ${st.params.level ?? 50}%${delaySuffix}`;
    if (st.type === "keep_awake") return `Mantener PC despierta: ${st.params.enabled ? "ON" : "OFF"}${delaySuffix}`;
    if (st.type === "media_action") return `Multimedia: ${String(st.params.action || "play_pause")}${delaySuffix}`;
    if (st.type === "tts") return `Voz: "${String(st.params.text || "")}"${delaySuffix}`;
    return `${st.type}${delaySuffix}`;
  };

  return (
    <div className="mx-auto max-w-6xl space-y-5 pb-8">
      <div>
        <h1 className="text-2xl font-bold text-text-primary">Escenas, Horarios y Temporizadores</h1>
        <p className="mt-1 text-sm text-text-secondary">
          Combiná acciones en un toque, programá rutinas por horario o sol local, usá temporizadores y registrá tiempos con el cronómetro.
        </p>
      </div>

      <div className="flex flex-wrap gap-2 rounded-2xl border border-border bg-surface p-2">
        {[
          { id: "scenes" as TabKey, label: "Escenas", icon: Sparkles },
          { id: "schedules" as TabKey, label: "Horarios y Sol", icon: CalendarClock },
          { id: "rules" as TabKey, label: "Reglas condicionales", icon: Zap },
          { id: "timers" as TabKey, label: `Temporizadores (${timers.length})`, icon: Timer },
          {
            id: "stopwatch" as TabKey,
            label: stopwatch.running ? `Cronómetro (${formatHms(swLiveSeconds)})` : "Cronómetro",
            icon: Hourglass,
          },
        ].map((t) => {
          const Icon = t.icon;
          const active = tab === t.id;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-medium transition ${
                active
                  ? "bg-accent/15 text-accent ring-1 ring-accent/30"
                  : "text-text-secondary hover:bg-canvas/70 hover:text-text-primary"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{t.label}</span>
            </button>
          );
        })}
      </div>

      {/* TAB 1: Escenas */}
      {tab === "scenes" && (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-border bg-surface px-5 py-4">
            <div className="text-xs text-text-secondary">
              <strong className="text-text-primary">Habilitada / Deshabilitada</strong> controla si la escena puede ejecutarse (manualmente con <strong>Ejecutar</strong>, por voz, horarios o remoto móvil).
            </div>
            <button
              type="button"
              onClick={() => setEditorState({ mode: "new" })}
              className="flex items-center gap-1.5 rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
            >
              <Plus className="h-4 w-4" />
              <span>Crear escena</span>
            </button>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {scenes.map((sc) => (
              <div key={sc.id} className="flex flex-col justify-between rounded-2xl border border-border bg-surface p-5">
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-base font-semibold text-text-primary">{sc.name}</h3>
                      {sc.is_template && (
                        <span className="rounded bg-canvas px-2 py-0.5 text-[10px] text-text-muted">
                          Plantilla editable
                        </span>
                      )}
                    </div>
                    <button
                      type="button"
                      title={
                        sc.enabled
                          ? "Habilitada para voz y horarios (clic para deshabilitar)"
                          : "Deshabilitada para voz y horarios (clic para habilitar)"
                      }
                      onClick={async () => {
                        await api.updateScene(sc.id, { enabled: !sc.enabled });
                        await loadAll();
                        await onRefreshGlobal();
                      }}
                      className={`rounded-lg px-2.5 py-1 text-[11px] font-semibold transition ${
                        sc.enabled
                          ? "bg-active/15 text-active ring-1 ring-active/30"
                          : "bg-canvas text-text-muted ring-1 ring-border"
                      }`}
                    >
                      {sc.enabled ? "Habilitada" : "Deshabilitada"}
                    </button>
                  </div>

                  <p className="text-xs text-text-muted">
                    Alias de voz: <span className="text-text-secondary">{sc.aliases.join(", ") || "ninguno"}</span>
                  </p>

                  {sc.steps.length > 0 ? (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {sc.steps.slice(0, 5).map((st, i) => (
                        <span
                          key={i}
                          className="rounded-lg border border-border bg-canvas/80 px-2 py-0.5 text-[11px] text-text-secondary"
                        >
                          {describeStep(st)}
                        </span>
                      ))}
                      {sc.steps.length > 5 && (
                        <span className="rounded-lg bg-canvas px-2 py-0.5 text-[11px] text-text-muted">
                          +{sc.steps.length - 5} más
                        </span>
                      )}
                    </div>
                  ) : (
                    <p className="text-xs italic text-text-muted">Sin pasos configurados todavía.</p>
                  )}
                </div>

                <div className="mt-4 flex items-center justify-between gap-2 border-t border-border pt-3">
                  <button
                    type="button"
                    onClick={() => setEditorState({ mode: "edit", scene: sc })}
                    className="flex items-center gap-1.5 rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs font-medium text-text-secondary hover:border-accent hover:text-accent"
                  >
                    <Pencil className="h-3.5 w-3.5" />
                    <span>Editar</span>
                  </button>

                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={!sc.enabled}
                      title={!sc.enabled ? "Habilitá la escena para ejecutarla" : "Ejecutar escena ahora"}
                      onClick={async () => {
                        try {
                          const r = await api.runScene(sc.id);
                          onNotice(r.ok ? `Escena "${sc.name}" ejecutada.` : r.error || "Error ejecutando escena.");
                          await onRefreshGlobal();
                        } catch (err) {
                          onNotice(err instanceof Error ? err.message : "La escena está deshabilitada.");
                        }
                      }}
                      className="flex items-center gap-1.5 rounded-xl bg-accent px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <Play className="h-3.5 w-3.5" />
                      <span>Ejecutar</span>
                    </button>
                    <button
                      type="button"
                      title="Eliminar escena"
                      onClick={async () => {
                        await api.deleteScene(sc.id);
                        await loadAll();
                        await onRefreshGlobal();
                        onNotice(`Escena "${sc.name}" eliminada.`);
                      }}
                      className="rounded-lg p-1.5 text-text-muted hover:text-rose-400"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* TAB 2: Horarios y Sol */}
      {tab === "schedules" && (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-border bg-surface px-5 py-4 text-xs">
            <div className="flex items-center gap-2 text-text-secondary">
              <Sun className="h-4 w-4 text-amber-400" />
              {solar?.configured ? (
                <span>
                  Sol local hoy ({solar.date}): <strong>Amanecer {solar.sunrise_hhmm}</strong> ·{" "}
                  <strong>Atardecer {solar.sunset_hhmm}</strong>
                </span>
              ) : (
                <span>
                  Configurá tu latitud y longitud en <strong>Ajustes → Ubicación local</strong> para usar horarios de amanecer y atardecer.
                </span>
              )}
            </div>
          </div>

          <section className="space-y-4 rounded-2xl border border-border bg-surface p-6">
            <h2 className="text-lg font-semibold text-text-primary">Nuevo horario</h2>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
              <input
                placeholder="Nombre (ej. Encender al atardecer)"
                value={schedName}
                onChange={(e) => setSchedName(e.target.value)}
                className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
              />
              <select
                value={schedTrigger}
                onChange={(e) => setSchedTrigger(e.target.value as "fixed" | "sunrise" | "sunset")}
                className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
              >
                <option value="fixed">Hora fija</option>
                <option value="sunrise">Amanecer local</option>
                <option value="sunset">Atardecer local</option>
              </select>
              {schedTrigger === "fixed" ? (
                <input
                  type="time"
                  value={schedTime}
                  onChange={(e) => setSchedTime(e.target.value)}
                  className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
                />
              ) : (
                <input
                  type="number"
                  value={schedOffset}
                  onChange={(e) => setSchedOffset(e.target.value)}
                  placeholder="Desfase min (ej. -15)"
                  className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
                />
              )}
              <select
                value={schedSceneId}
                onChange={(e) => setSchedSceneId(e.target.value)}
                className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
              >
                {scenes.map((sc) => (
                  <option key={sc.id} value={sc.id}>
                    Escena: {sc.name}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div
                onClick={() => setSchedRetryOffline((prev) => !prev)}
                className="flex cursor-pointer items-center gap-2.5 text-xs text-text-secondary"
              >
                <ToggleSwitch
                  checked={schedRetryOffline}
                  onChange={setSchedRetryOffline}
                  size="sm"
                  ariaLabel="Reintentar si falta luz o equipo offline"
                />
                <span>Reintentar si falta luz / equipo offline (ventana de 120 min)</span>
              </div>
              <button
                type="button"
                onClick={async () => {
                  if (!schedName.trim() || !schedSceneId) {
                    onNotice("Completá nombre y elegí una escena.");
                    return;
                  }
                  await api.createSchedule({
                    name: schedName.trim(),
                    trigger_type: schedTrigger,
                    time_hhmm: schedTrigger === "fixed" ? schedTime : null,
                    offset_minutes: Number(schedOffset) || 0,
                    action_type: "scene",
                    action_payload: { scene_id: schedSceneId },
                    enabled: true,
                    retry_on_offline: schedRetryOffline,
                    retry_window_minutes: 120,
                  });
                  setSchedName("");
                  await loadAll();
                  await onRefreshGlobal();
                  onNotice("Horario guardado.");
                }}
                className="rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
              >
                Agregar horario
              </button>
            </div>
          </section>

          <div className="space-y-3">
            {schedules.map((sh) => (
              <div key={sh.id} className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-border bg-surface p-4">
                <div>
                  <p className="text-sm font-semibold text-text-primary">{sh.name}</p>
                  <p className="text-xs text-text-muted">
                    {sh.trigger_type === "fixed"
                      ? `Todos los días a las ${sh.time_hhmm}`
                      : `${sh.trigger_type === "sunrise" ? "Amanecer" : "Atardecer"} (${sh.offset_minutes >= 0 ? "+" : ""}${sh.offset_minutes} min)`}
                    {sh.retry_on_offline ? ` · Reintento offline (${sh.retry_window_minutes ?? 120} min)` : ""}
                    {sh.last_run_at ? ` · Última ejecución: ${sh.last_run_at}` : ""}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    title="Reintentar si falta luz / equipo offline (ventana 120 min)"
                    onClick={async () => {
                      await api.updateSchedule(sh.id, { retry_on_offline: !sh.retry_on_offline });
                      await loadAll();
                    }}
                    className={`rounded-lg px-2.5 py-1.5 text-[11px] font-medium ${
                      sh.retry_on_offline
                        ? "bg-accent/15 text-accent ring-1 ring-accent/30"
                        : "bg-canvas text-text-muted"
                    }`}
                  >
                    {sh.retry_on_offline ? "Reintento ON" : "Reintento OFF"}
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      await api.runSchedule(sh.id);
                      await loadAll();
                      onNotice(`Horario "${sh.name}" ejecutado.`);
                    }}
                    className="rounded-lg border border-border bg-canvas px-3 py-1.5 text-xs text-accent hover:border-accent"
                  >
                    Ejecutar ahora
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      await api.updateSchedule(sh.id, { enabled: !sh.enabled });
                      await loadAll();
                    }}
                    className={`rounded-lg px-2.5 py-1.5 text-xs font-semibold ${
                      sh.enabled ? "bg-active/15 text-active" : "bg-canvas text-text-muted"
                    }`}
                  >
                    {sh.enabled ? "Activo" : "Pausado"}
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      await api.deleteSchedule(sh.id);
                      await loadAll();
                    }}
                    className="rounded-lg p-1.5 text-text-muted hover:text-rose-400"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* TAB 3: Temporizadores */}
      {tab === "timers" && (
        <div className="space-y-5">
          <section className="space-y-4 rounded-2xl border border-border bg-surface p-6">
            <h2 className="text-lg font-semibold text-text-primary">Nuevo temporizador</h2>
            <div className="flex flex-wrap gap-3">
              <input
                type="number"
                min={1}
                max={1440}
                value={timerMinutes}
                onChange={(e) => setTimerMinutes(e.target.value)}
                className="w-28 rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary"
              />
              <span className="self-center text-xs text-text-muted">minutos</span>
              <input
                placeholder="Etiqueta opcional (ej. Riego, Horno)"
                value={timerLabel}
                onChange={(e) => setTimerLabel(e.target.value)}
                className="min-w-[200px] flex-1 rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary"
              />
              <button
                type="button"
                onClick={async () => {
                  const mins = Math.max(1, Number(timerMinutes) || 1);
                  await api.createTimer(mins * 60, timerLabel.trim());
                  setTimerLabel("");
                  await loadAll();
                  await onRefreshGlobal();
                  onNotice(`Temporizador de ${mins} min iniciado.`);
                }}
                className="rounded-xl bg-accent px-5 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
              >
                Iniciar
              </button>
            </div>
          </section>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {timers.map((tm) => (
              <div key={tm.id} className="flex items-center justify-between rounded-2xl border border-border bg-surface p-5">
                <div className="flex items-center gap-3">
                  <Clock className="h-5 w-5 text-accent" />
                  <div>
                    <p className="text-base font-bold tabular-nums text-text-primary">
                      {formatRemaining(tm.remaining_seconds)}
                    </p>
                    <p className="text-xs text-text-muted">{tm.label || "Temporizador activo"}</p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={async () => {
                    await api.cancelTimer(tm.id);
                    await loadAll();
                    await onRefreshGlobal();
                    onNotice("Temporizador cancelado.");
                  }}
                  className="rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs text-rose-300 hover:border-rose-500/50"
                >
                  Cancelar
                </button>
              </div>
            ))}
            {timers.length === 0 && (
              <div className="rounded-2xl border border-dashed border-border bg-surface/50 p-8 text-center text-sm text-text-muted md:col-span-2">
                No hay temporizadores activos. También podés crearlos por voz diciendo &ldquo;poné un temporizador de un minuto&rdquo; o &ldquo;de media hora&rdquo;.
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 4: Cronómetro con historial */}
      {tab === "stopwatch" && (
        <div className="space-y-5">
          <section className="rounded-2xl border border-border bg-surface p-6">
            <div className="flex flex-col items-center justify-between gap-5 md:flex-row">
              <div className="space-y-2 text-center md:text-left">
                <p className="text-xs font-medium uppercase tracking-wider text-text-muted">
                  {stopwatch.running ? "Cronómetro en marcha" : "Listo para iniciar"}
                </p>
                <p className="font-mono text-5xl font-bold tabular-nums tracking-tight text-text-primary">
                  {formatHms(stopwatch.running ? swLiveSeconds : 0)}
                </p>
                {stopwatch.running && stopwatch.label && (
                  <p className="text-xs text-accent">Etiqueta: {stopwatch.label}</p>
                )}
              </div>

              <div className="flex w-full flex-col gap-3 md:w-auto md:min-w-[320px]">
                <input
                  placeholder="Etiqueta opcional (ej. Horno, Entrenamiento)"
                  value={swLabelInput}
                  disabled={stopwatch.running}
                  onChange={(e) => setSwLabelInput(e.target.value)}
                  className="rounded-xl border border-border bg-canvas px-3.5 py-2.5 text-sm text-text-primary disabled:opacity-60"
                />
                <div className="flex gap-2">
                  {!stopwatch.running ? (
                    <button
                      type="button"
                      onClick={async () => {
                        const st = await api.startStopwatch(swLabelInput.trim());
                        setStopwatch(st);
                        onNotice("Cronómetro iniciado.");
                      }}
                      className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-active px-5 py-2.5 text-sm font-semibold text-slate-950 hover:brightness-110"
                    >
                      <Play className="h-4 w-4" />
                      <span>Iniciar</span>
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={async () => {
                        const res = await api.stopStopwatch();
                        if (res.status) setStopwatch(res.status);
                        setSwLabelInput("");
                        if (res.ok && res.entry) {
                          onNotice(`Cronómetro guardado (${formatHms(res.entry.duration_seconds)}).`);
                        }
                      }}
                      className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-rose-500 px-5 py-2.5 text-sm font-semibold text-white hover:bg-rose-400"
                    >
                      <Square className="h-4 w-4" />
                      <span>Detener y guardar</span>
                    </button>
                  )}
                </div>
              </div>
            </div>
          </section>

          {/* Grilla histórica de registros */}
          <section className="overflow-hidden rounded-2xl border border-border bg-surface">
            <div className="border-b border-border px-5 py-3.5">
              <h3 className="text-sm font-semibold text-text-primary">
                Historial de cronómetros ({stopwatch.logs.length})
              </h3>
            </div>
            {stopwatch.logs.length === 0 ? (
              <div className="p-8 text-center text-sm text-text-muted">
                Todavía no hay registros guardados. Al detener un cronómetro se guardará automáticamente aquí.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border bg-canvas/60 text-text-muted">
                    <tr>
                      <th className="px-5 py-3 font-medium">Etiqueta</th>
                      <th className="px-5 py-3 font-medium">Inicio</th>
                      <th className="px-5 py-3 font-medium">Fin</th>
                      <th className="px-5 py-3 font-medium">Duración</th>
                      <th className="px-5 py-3 text-right font-medium">Eliminar</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {stopwatch.logs.map((row) => (
                      <tr key={row.id} className="hover:bg-canvas/40">
                        <td className="px-5 py-3 font-medium text-text-primary">
                          {row.label || <span className="italic text-text-muted">Sin etiqueta</span>}
                        </td>
                        <td className="px-5 py-3 tabular-nums text-text-secondary">
                          {formatDateTimeShort(row.started_at)}
                        </td>
                        <td className="px-5 py-3 tabular-nums text-text-secondary">
                          {formatDateTimeShort(row.ended_at)}
                        </td>
                        <td className="px-5 py-3 font-mono font-semibold tabular-nums text-accent">
                          {formatHms(row.duration_seconds)}
                        </td>
                        <td className="px-5 py-3 text-right">
                          <button
                            type="button"
                            title="Eliminar registro"
                            onClick={async () => {
                              await api.deleteStopwatchLog(row.id);
                              const st = await api.getStopwatch();
                              setStopwatch(st);
                              onNotice("Registro eliminado.");
                            }}
                            className="rounded-lg p-1.5 text-text-muted hover:bg-canvas hover:text-rose-400"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      )}

      {/* TAB: Reglas condicionales */}
      {tab === "rules" && <ConditionalRulesTab scenes={scenes} onNotice={onNotice} />}

      {/* Modal Editor Visual de Escenas */}
      {editorState && (
        <SceneEditorModal
          scene={editorState.mode === "edit" ? editorState.scene : null}
          domoticsDevices={domoticsDevices}
          tvs={tvs}
          launcherApps={launcherApps}
          onClose={() => setEditorState(null)}
          onSave={async (payload) => {
            if (editorState.mode === "edit") {
              await api.updateScene(editorState.scene.id, payload);
              onNotice(`Escena "${payload.name}" actualizada.`);
            } else {
              await api.createScene(payload);
              onNotice(`Escena "${payload.name}" creada.`);
            }
            await loadAll();
            await onRefreshGlobal();
          }}
        />
      )}
    </div>
  );
}
