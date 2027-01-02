import { useCallback, useEffect, useState } from "react";
import {
  CloudSun,
  Play,
  Plus,
  Sun,
  Timer,
  Trash2,
  Zap,
} from "lucide-react";
import { ToggleSwitch } from "./ToggleSwitch";
import { api } from "../services/api";
import type {
  ConditionalRule,
  ConditionalRuleTriggerType,
  SceneItem,
} from "../types/api";

interface ConditionalRulesTabProps {
  scenes: SceneItem[];
  onNotice: (message: string) => void;
}

const WEEK_DAYS = [
  { id: "mon", label: "Lun" },
  { id: "tue", label: "Mar" },
  { id: "wed", label: "Mié" },
  { id: "thu", label: "Jue" },
  { id: "fri", label: "Vie" },
  { id: "sat", label: "Sáb" },
  { id: "sun", label: "Dom" },
];

export function ConditionalRulesTab({ scenes, onNotice }: ConditionalRulesTabProps) {
  const [rules, setRules] = useState<ConditionalRule[]>([]);
  const [devices, setDevices] = useState<Array<{ id: string; name: string }>>([]);
  const [loading, setLoading] = useState(true);
  const [testingId, setTestingId] = useState<string | null>(null);

  // Formulario nueva regla
  const [name, setName] = useState("");
  const [triggerType, setTriggerType] = useState<ConditionalRuleTriggerType>("solar");
  // Solar
  const [solarEvent, setSolarEvent] = useState<"sunrise" | "sunset">("sunset");
  const [solarOffset, setSolarOffset] = useState(-15);
  const [solarDays, setSolarDays] = useState<string[]>(["mon", "tue", "wed", "thu", "fri", "sat", "sun"]);
  // Clima
  const [weatherMetric, setWeatherMetric] = useState<
    "temperature_2m" | "precipitation_probability_max" | "wind_speed_10m"
  >("temperature_2m");
  const [weatherOp, setWeatherOp] = useState<">" | "<">(">");
  const [weatherThreshold, setWeatherThreshold] = useState(30);
  const [weatherHysteresis, setWeatherHysteresis] = useState(2);
  const [weatherCooldown, setWeatherCooldown] = useState(60);
  // Auto-apagado por duración
  const [durDeviceId, setDurDeviceId] = useState("");
  const [durMinutes, setDurMinutes] = useState(45);
  const [durTtsText, setDurTtsText] = useState("");
  // Condiciones
  const [windowEnabled, setWindowEnabled] = useState(false);
  const [windowStart, setWindowStart] = useState("08:00");
  const [windowEnd, setWindowEnd] = useState("23:00");
  const [onlyAtNight, setOnlyAtNight] = useState(false);
  const [onlyWhenHome, setOnlyWhenHome] = useState(false);
  // Acción
  const [actionType, setActionType] = useState<"device" | "scene" | "tts">("device");
  const [actionDeviceId, setActionDeviceId] = useState("");
  const [actionDeviceOn, setActionDeviceOn] = useState(true);
  const [actionSceneId, setActionSceneId] = useState("");
  const [actionTtsText, setActionTtsText] = useState("");

  const loadAll = useCallback(async () => {
    try {
      const [rulesRes, tuyaRes] = await Promise.all([
        api.listRules(),
        api.listTuyaDevices().catch(() => ({ devices: [] })),
      ]);
      setRules(rulesRes.rules || []);
      const devs = (tuyaRes.devices || [])
        .filter((d) => d.supports_power !== false)
        .map((d) => ({ id: String(d.id ?? ""), name: String(d.name ?? "") }));
      setDevices(devs);
      if (devs.length > 0 && !actionDeviceId) setActionDeviceId(devs[0].id);
      if (devs.length > 0 && !durDeviceId) setDurDeviceId(devs[0].id);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error cargando reglas condicionales.");
    } finally {
      setLoading(false);
    }
  }, [onNotice, actionDeviceId, durDeviceId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const toggleDay = (d: string) => {
    setSolarDays((prev) =>
      prev.includes(d) ? prev.filter((x) => x !== d) : [...prev, d]
    );
  };

  const handleCreate = async () => {
    if (!name.trim()) {
      onNotice("Ingresá un nombre para la regla.");
      return;
    }

    let trigger_config: Record<string, unknown> = {};
    if (triggerType === "solar") {
      trigger_config = {
        event: solarEvent,
        offset_minutes: Number(solarOffset) || 0,
        days: solarDays,
      };
    } else if (triggerType === "weather") {
      trigger_config = {
        metric: weatherMetric,
        operator: weatherOp,
        threshold: Number(weatherThreshold),
        hysteresis: Math.max(0, Number(weatherHysteresis) || 0),
        cooldown_minutes: Math.max(5, Number(weatherCooldown) || 60),
      };
    } else {
      if (!durDeviceId) {
        onNotice("Elegí un dispositivo para el auto-apagado por duración.");
        return;
      }
      trigger_config = {
        provider: "tuya_lan",
        device_id: durDeviceId,
        duration_minutes: Math.max(1, Number(durMinutes) || 30),
        tts_text: durTtsText.trim(),
      };
    }

    const conditions = {
      window_enabled: windowEnabled,
      window_start: windowStart,
      window_end: windowEnd,
      only_at_night: onlyAtNight,
      only_when_home: onlyWhenHome,
    };

    const action: ConditionalRule["action"] =
      triggerType === "duration"
        ? {
            type: "device",
            provider: "tuya_lan",
            device_id: durDeviceId,
            on: false,
            tts_text: durTtsText.trim(),
          }
        : actionType === "device"
          ? {
              type: "device",
              provider: "tuya_lan",
              device_id: actionDeviceId,
              on: actionDeviceOn,
            }
          : actionType === "scene"
            ? { type: "scene", scene_id: actionSceneId }
            : { type: "tts", text: actionTtsText.trim() };

    if (triggerType !== "duration") {
      if (actionType === "device" && !actionDeviceId) {
        onNotice("Elegí un dispositivo de acción.");
        return;
      }
      if (actionType === "scene" && !actionSceneId) {
        onNotice("Elegí una escena de acción.");
        return;
      }
      if (actionType === "tts" && !actionTtsText.trim()) {
        onNotice("Escribí el texto a anunciar por voz.");
        return;
      }
    }

    try {
      await api.createRule({
        name: name.trim(),
        enabled: true,
        trigger_type: triggerType,
        trigger_config,
        conditions,
        action,
      });
      setName("");
      onNotice("Regla condicional creada.");
      await loadAll();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo crear la regla.");
    }
  };

  const handleToggleRule = async (rule: ConditionalRule, enabled: boolean) => {
    try {
      await api.updateRule(rule.id, { enabled });
      setRules((prev) => prev.map((r) => (r.id === rule.id ? { ...r, enabled } : r)));
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error actualizando regla.");
    }
  };

  const handleDeleteRule = async (ruleId: string) => {
    try {
      await api.deleteRule(ruleId);
      setRules((prev) => prev.filter((r) => r.id !== ruleId));
      onNotice("Regla eliminada.");
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error eliminando regla.");
    }
  };

  const handleTestRule = async (rule: ConditionalRule) => {
    setTestingId(rule.id);
    try {
      const res = await api.testRule(rule.id);
      if (res.ok) {
        onNotice(`Regla "${rule.name}" ejecutada correctamente.`);
      } else {
        onNotice(res.error || res.reason || "La regla fue omitida o falló.");
      }
      await loadAll();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error probando regla.");
    } finally {
      setTestingId(null);
    }
  };

  const describeTrigger = (r: ConditionalRule): string => {
    const cfg = r.trigger_config || {};
    if (r.trigger_type === "solar") {
      const ev = cfg.event === "sunrise" ? "Amanecer" : "Atardecer";
      const off = Number(cfg.offset_minutes || 0);
      const offTxt = off === 0 ? "" : off > 0 ? ` +${off} min` : ` ${off} min`;
      return `${ev}${offTxt}`;
    }
    if (r.trigger_type === "weather") {
      const metricLabels: Record<string, string> = {
        temperature_2m: "Temperatura",
        precipitation_probability_max: "Prob. lluvia",
        wind_speed_10m: "Viento",
      };
      const m = metricLabels[String(cfg.metric)] || String(cfg.metric);
      return `${m} ${cfg.operator || ">"} ${cfg.threshold ?? 0} (cooldown ${cfg.cooldown_minutes ?? 60}m)`;
    }
    const devName =
      devices.find((d) => d.id === cfg.device_id)?.name || String(cfg.device_id || "Equipo");
    return `Si "${devName}" queda ON ${cfg.duration_minutes ?? 30} min → Apagar`;
  };

  return (
    <div className="space-y-6">
      {/* Formulario de creación */}
      <div className="rounded-2xl border border-border bg-surface p-5 space-y-4">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold text-text-primary">
            <Zap className="h-4 w-4 text-accent" />
            Nueva regla condicional local
          </h2>
          <p className="text-xs text-text-secondary">
            Automatizaciones 100% locales sin Home Assistant: astronómicas con offset, clima (Open-Meteo en caché) o auto-apagado por duración.
          </p>
        </div>

        <div className="grid gap-3 md:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs text-text-secondary">Nombre de la regla</label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Ej. Prender afuera antes del atardecer si estoy en casa"
              className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary outline-none focus:border-accent"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs text-text-secondary">Disparador</label>
            <select
              value={triggerType}
              onChange={(e) => setTriggerType(e.target.value as ConditionalRuleTriggerType)}
              className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary outline-none focus:border-accent"
            >
              <option value="solar">Astronómico (Amanecer / Atardecer + offset)</option>
              <option value="weather">Clima local (Open-Meteo)</option>
              <option value="duration">Auto-apagado por duración encendido</option>
            </select>
          </div>
        </div>

        {/* Configuración según disparador */}
        {triggerType === "solar" && (
          <div className="rounded-xl border border-border bg-canvas/60 p-4 space-y-3">
            <div className="grid gap-3 md:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs text-text-muted">Evento solar</label>
                <select
                  value={solarEvent}
                  onChange={(e) => setSolarEvent(e.target.value as "sunrise" | "sunset")}
                  className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-xs text-text-primary"
                >
                  <option value="sunset">Atardecer</option>
                  <option value="sunrise">Amanecer</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs text-text-muted">
                  Offset en minutos (negativo = antes, ej. -15)
                </label>
                <input
                  type="number"
                  min={-180}
                  max={180}
                  value={solarOffset}
                  onChange={(e) => setSolarOffset(Number(e.target.value))}
                  className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-xs text-text-primary"
                />
              </div>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {WEEK_DAYS.map((d) => {
                const active = solarDays.includes(d.id);
                return (
                  <button
                    key={d.id}
                    type="button"
                    onClick={() => toggleDay(d.id)}
                    className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                      active
                        ? "bg-accent text-slate-950"
                        : "border border-border bg-surface text-text-muted"
                    }`}
                  >
                    {d.label}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {triggerType === "weather" && (
          <div className="grid gap-3 rounded-xl border border-border bg-canvas/60 p-4 md:grid-cols-5">
            <div className="md:col-span-2">
              <label className="mb-1 block text-xs text-text-muted">Variable Open-Meteo</label>
              <select
                value={weatherMetric}
                onChange={(e) =>
                  setWeatherMetric(
                    e.target.value as
                      | "temperature_2m"
                      | "precipitation_probability_max"
                      | "wind_speed_10m"
                  )
                }
                className="w-full rounded-lg border border-border bg-surface px-2.5 py-2 text-xs text-text-primary"
              >
                <option value="temperature_2m">Temperatura (°C)</option>
                <option value="precipitation_probability_max">Probabilidad de lluvia (%)</option>
                <option value="wind_speed_10m">Viento (km/h)</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs text-text-muted">Condición</label>
              <select
                value={weatherOp}
                onChange={(e) => setWeatherOp(e.target.value as ">" | "<")}
                className="w-full rounded-lg border border-border bg-surface px-2.5 py-2 text-xs text-text-primary"
              >
                <option value=">">Mayor que (&gt;)</option>
                <option value="<">Menor que (&lt;)</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs text-text-muted">Umbral / Histéresis</label>
              <div className="flex gap-1">
                <input
                  type="number"
                  value={weatherThreshold}
                  onChange={(e) => setWeatherThreshold(Number(e.target.value))}
                  className="w-1/2 rounded-lg border border-border bg-surface px-2 py-2 text-xs text-text-primary"
                  title="Umbral"
                />
                <input
                  type="number"
                  min={0}
                  value={weatherHysteresis}
                  onChange={(e) => setWeatherHysteresis(Number(e.target.value))}
                  className="w-1/2 rounded-lg border border-border bg-surface px-2 py-2 text-xs text-text-primary"
                  title="Histéresis"
                />
              </div>
            </div>
            <div>
              <label className="mb-1 block text-xs text-text-muted">Cooldown (min)</label>
              <input
                type="number"
                min={5}
                max={1440}
                value={weatherCooldown}
                onChange={(e) => setWeatherCooldown(Number(e.target.value))}
                className="w-full rounded-lg border border-border bg-surface px-2.5 py-2 text-xs text-text-primary"
              />
            </div>
          </div>
        )}

        {triggerType === "duration" && (
          <div className="grid gap-3 rounded-xl border border-border bg-canvas/60 p-4 md:grid-cols-3">
            <div>
              <label className="mb-1 block text-xs text-text-muted">Dispositivo a vigilar</label>
              <select
                value={durDeviceId}
                onChange={(e) => setDurDeviceId(e.target.value)}
                className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-xs text-text-primary"
              >
                <option value="">Elegí un dispositivo...</option>
                {devices.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs text-text-muted">Apagar tras (min continuos ON)</label>
              <input
                type="number"
                min={1}
                max={1440}
                value={durMinutes}
                onChange={(e) => setDurMinutes(Number(e.target.value))}
                className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-xs text-text-primary"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-text-muted">Aviso TTS opcional al apagar</label>
              <input
                value={durTtsText}
                onChange={(e) => setDurTtsText(e.target.value)}
                placeholder="Ej. Apagué el termotanque automáticamente."
                className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-xs text-text-primary"
              />
            </div>
          </div>
        )}

        {/* Condiciones opcionales */}
        <div className="grid gap-3 rounded-xl border border-border bg-canvas/40 p-4 md:grid-cols-3">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs text-text-secondary">Solo de noche</span>
            <ToggleSwitch
              checked={onlyAtNight}
              ariaLabel="Solo de noche"
              onChange={setOnlyAtNight}
            />
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs text-text-secondary">Solo si hay presencia en casa</span>
            <ToggleSwitch
              checked={onlyWhenHome}
              ariaLabel="Solo cuando hay presencia en casa"
              onChange={setOnlyWhenHome}
            />
          </div>
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs text-text-secondary">Ventana horaria</span>
              <ToggleSwitch
                checked={windowEnabled}
                ariaLabel="Habilitar ventana horaria"
                onChange={setWindowEnabled}
              />
            </div>
            {windowEnabled && (
              <div className="flex items-center gap-2">
                <input
                  type="time"
                  value={windowStart}
                  onChange={(e) => setWindowStart(e.target.value)}
                  className="w-1/2 rounded border border-border bg-surface px-2 py-1 text-xs text-text-primary"
                />
                <input
                  type="time"
                  value={windowEnd}
                  onChange={(e) => setWindowEnd(e.target.value)}
                  className="w-1/2 rounded border border-border bg-surface px-2 py-1 text-xs text-text-primary"
                />
              </div>
            )}
          </div>
        </div>

        {/* Acción (para solar y clima) */}
        {triggerType !== "duration" && (
          <div className="grid gap-3 md:grid-cols-3">
            <div>
              <label className="mb-1 block text-xs text-text-secondary">Acción a ejecutar</label>
              <select
                value={actionType}
                onChange={(e) => setActionType(e.target.value as "device" | "scene" | "tts")}
                className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
              >
                <option value="device">Encender / Apagar dispositivo</option>
                <option value="scene">Ejecutar escena (respeta Habilitada)</option>
                <option value="tts">Anuncio por voz (TTS)</option>
              </select>
            </div>

            {actionType === "device" && (
              <>
                <div>
                  <label className="mb-1 block text-xs text-text-secondary">Dispositivo</label>
                  <select
                    value={actionDeviceId}
                    onChange={(e) => setActionDeviceId(e.target.value)}
                    className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
                  >
                    <option value="">Elegí un dispositivo...</option>
                    {devices.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs text-text-secondary">Estado</label>
                  <select
                    value={actionDeviceOn ? "on" : "off"}
                    onChange={(e) => setActionDeviceOn(e.target.value === "on")}
                    className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
                  >
                    <option value="on">Encender</option>
                    <option value="off">Apagar</option>
                  </select>
                </div>
              </>
            )}

            {actionType === "scene" && (
              <div className="md:col-span-2">
                <label className="mb-1 block text-xs text-text-secondary">Escena</label>
                <select
                  value={actionSceneId}
                  onChange={(e) => setActionSceneId(e.target.value)}
                  className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
                >
                  <option value="">Elegí una escena...</option>
                  {scenes.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} {s.enabled ? "" : "(Deshabilitada)"}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {actionType === "tts" && (
              <div className="md:col-span-2">
                <label className="mb-1 block text-xs text-text-secondary">Mensaje de voz</label>
                <input
                  value={actionTtsText}
                  onChange={(e) => setActionTtsText(e.target.value)}
                  placeholder="Ej. Atención: subió la probabilidad de lluvia."
                  className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
                />
              </div>
            )}
          </div>
        )}

        <div className="flex justify-end">
          <button
            type="button"
            onClick={handleCreate}
            className="flex items-center gap-2 rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 transition hover:bg-sky-400"
          >
            <Plus className="h-4 w-4" />
            Crear regla condicional
          </button>
        </div>
      </div>

      {/* Listado de reglas */}
      <div className="space-y-3">
        {loading ? (
          <div className="text-xs text-text-muted">Cargando reglas...</div>
        ) : rules.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-border p-6 text-center text-xs text-text-muted">
            Todavía no hay reglas condicionales creadas.
          </div>
        ) : (
          rules.map((rule) => (
            <div
              key={rule.id}
              className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-border bg-surface p-4"
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  {rule.trigger_type === "solar" ? (
                    <Sun className="h-4 w-4 text-amber-400" />
                  ) : rule.trigger_type === "weather" ? (
                    <CloudSun className="h-4 w-4 text-sky-400" />
                  ) : (
                    <Timer className="h-4 w-4 text-emerald-400" />
                  )}
                  <span className="font-semibold text-sm text-text-primary">{rule.name}</span>
                  <span className="rounded-full bg-canvas px-2 py-0.5 text-[11px] text-text-secondary">
                    {describeTrigger(rule)}
                  </span>
                  {rule.conditions?.only_at_night && (
                    <span className="rounded bg-indigo-500/15 px-1.5 py-0.5 text-[10px] text-indigo-300">
                      Solo noche
                    </span>
                  )}
                  {rule.conditions?.only_when_home && (
                    <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-300">
                      Solo en casa
                    </span>
                  )}
                </div>

                <div className="text-[11px] text-text-muted">
                  {rule.last_run_at ? `Última ejecución: ${rule.last_run_at}` : "Sin ejecuciones todavía"}
                  {rule.last_error ? (
                    <span className="ml-2 text-rose-400">· Error: {rule.last_error}</span>
                  ) : rule.last_result ? (
                    <span className="ml-2 text-emerald-400">· {rule.last_result}</span>
                  ) : null}
                </div>
              </div>

              <div className="flex items-center gap-3">
                <button
                  type="button"
                  disabled={testingId === rule.id}
                  onClick={() => handleTestRule(rule)}
                  className="flex items-center gap-1.5 rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs font-medium text-text-primary transition hover:border-accent disabled:opacity-50"
                >
                  <Play className="h-3.5 w-3.5 text-accent" />
                  {testingId === rule.id ? "Probando..." : "Probar ahora"}
                </button>
                <ToggleSwitch
                  checked={rule.enabled}
                  ariaLabel={`Activar regla ${rule.name}`}
                  onChange={(val) => handleToggleRule(rule, val)}
                />
                <button
                  type="button"
                  onClick={() => handleDeleteRule(rule.id)}
                  title="Eliminar regla"
                  className="rounded-lg p-1.5 text-text-muted transition hover:bg-rose-500/15 hover:text-rose-400"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
