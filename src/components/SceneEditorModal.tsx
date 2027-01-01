import { useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowUp, Plus, Trash2, X } from "lucide-react";
import { ToggleSwitch } from "./ToggleSwitch";
import type { LauncherApp, SceneItem } from "../types/api";

export interface DomoticsDeviceOption {
  id: string;
  name: string;
  provider: "tuya_lan" | "sonoff_lan" | "home_assistant";
  providerLabel: string;
}

export interface TvDeviceOption {
  id: string;
  name: string;
}

export interface SceneStepPayload {
  type: string;
  params: Record<string, unknown>;
  delay_seconds: number;
}

interface DraftStep extends SceneStepPayload {
  client_id: string;
}

interface SceneEditorModalProps {
  scene: SceneItem | null;
  domoticsDevices: DomoticsDeviceOption[];
  tvs: TvDeviceOption[];
  launcherApps: LauncherApp[];
  onClose: () => void;
  onSave: (payload: {
    name: string;
    aliases: string[];
    announcement: string;
    enabled: boolean;
    steps: SceneStepPayload[];
  }) => Promise<void>;
}

const TV_KEYS: Array<{ value: string; label: string }> = [
  { value: "POWER", label: "Encender / Apagar TV" },
  { value: "VOLUME_UP", label: "Subir volumen TV" },
  { value: "VOLUME_DOWN", label: "Bajar volumen TV" },
  { value: "MUTE", label: "Silenciar TV" },
  { value: "MEDIA_PLAY_PAUSE", label: "Play / Pausa TV" },
  { value: "BACK", label: "Atrás" },
  { value: "HOME", label: "Inicio (Home)" },
];

const MEDIA_ACTIONS: Array<{ value: string; label: string }> = [
  { value: "play_pause", label: "Play / Pausa" },
  { value: "stop", label: "Detener" },
  { value: "next", label: "Siguiente" },
  { value: "previous", label: "Anterior" },
];

type StepCategory =
  | "domotics"
  | "android_tv_key"
  | "launch_app"
  | "pc_volume"
  | "keep_awake"
  | "media_action"
  | "tts";

let fallbackStepSeq = 1;
function nextStepClientId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `step_${Date.now()}_${fallbackStepSeq++}`;
}

function cloneStepsWithIds(
  rawSteps: Array<{ type: string; params: Record<string, unknown>; delay_seconds?: number }> | undefined
): DraftStep[] {
  return (rawSteps || []).map((st) => ({
    client_id: nextStepClientId(),
    type: String(st.type || "pc_volume"),
    params: JSON.parse(JSON.stringify(st.params || {})) as Record<string, unknown>,
    delay_seconds: Number(st.delay_seconds || 0),
  }));
}

export function SceneEditorModal({
  scene,
  domoticsDevices,
  tvs,
  launcherApps,
  onClose,
  onSave,
}: SceneEditorModalProps) {
  const sceneKey = scene?.id ?? "__new__";
  const initializedKeyRef = useRef<string | null>(null);

  const [name, setName] = useState(scene?.name || "");
  const [aliasesText, setAliasesText] = useState((scene?.aliases || []).join(", "));
  const [announcement, setAnnouncement] = useState(scene?.announcement || "");
  const [enabled, setEnabled] = useState(scene ? scene.enabled : true);
  const [draftSteps, setDraftSteps] = useState<DraftStep[]>(() => cloneStepsWithIds(scene?.steps));
  const [isDirty, setIsDirty] = useState(false);

  const [newStepCat, setNewStepCat] = useState<StepCategory>(
    domoticsDevices.length > 0 ? "domotics" : "pc_volume"
  );
  const [saving, setSaving] = useState(false);

  // Inicializar borrador UNA SOLA VEZ al abrir o al cambiar de scene.id (nunca pisar al agregar pasos)
  useEffect(() => {
    if (initializedKeyRef.current === sceneKey) return;
    initializedKeyRef.current = sceneKey;
    setName(scene?.name || "");
    setAliasesText((scene?.aliases || []).join(", "));
    setAnnouncement(scene?.announcement || "");
    setEnabled(scene ? scene.enabled : true);
    setDraftSteps(cloneStepsWithIds(scene?.steps));
    setIsDirty(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sceneKey]);

  const createDefaultStep = (): DraftStep => {
    const client_id = nextStepClientId();
    if (newStepCat === "domotics") {
      const first = domoticsDevices[0];
      if (!first) {
        return { client_id, type: "tuya_power", params: { device_id: "", on: true }, delay_seconds: 0 };
      }
      if (first.provider === "sonoff_lan") {
        return { client_id, type: "sonoff_power", params: { device_id: first.id, on: true }, delay_seconds: 0 };
      }
      if (first.provider === "home_assistant") {
        return { client_id, type: "ha_action", params: { entity_id: first.id, action: "turn_on" }, delay_seconds: 0 };
      }
      return { client_id, type: "tuya_power", params: { device_id: first.id, on: true }, delay_seconds: 0 };
    }
    if (newStepCat === "android_tv_key") {
      return {
        client_id,
        type: "android_tv_key",
        params: { tv_id: tvs[0]?.id || "", key: "POWER" },
        delay_seconds: 0,
      };
    }
    if (newStepCat === "launch_app") {
      return {
        client_id,
        type: "launch_app",
        params: { app_id: launcherApps[0]?.id || "" },
        delay_seconds: 0,
      };
    }
    if (newStepCat === "pc_volume") {
      return { client_id, type: "pc_volume", params: { level: 60 }, delay_seconds: 0 };
    }
    if (newStepCat === "keep_awake") {
      return { client_id, type: "keep_awake", params: { enabled: true }, delay_seconds: 0 };
    }
    if (newStepCat === "media_action") {
      return { client_id, type: "media_action", params: { action: "play_pause" }, delay_seconds: 0 };
    }
    return { client_id, type: "tts", params: { text: "" }, delay_seconds: 0 };
  };

  const addStep = () => {
    const fresh = createDefaultStep();
    setDraftSteps((prev) => [...prev, fresh]);
    setIsDirty(true);
  };

  const updateStepById = (clientId: string, updater: (cur: DraftStep) => DraftStep) => {
    setDraftSteps((prev) => prev.map((st) => (st.client_id === clientId ? updater(st) : st)));
    setIsDirty(true);
  };

  const moveStepById = (clientId: string, dir: -1 | 1) => {
    setDraftSteps((prev) => {
      const idx = prev.findIndex((st) => st.client_id === clientId);
      const target = idx + dir;
      if (idx < 0 || target < 0 || target >= prev.length) return prev;
      const next = [...prev];
      const [item] = next.splice(idx, 1);
      next.splice(target, 0, item);
      return next;
    });
    setIsDirty(true);
  };

  const removeStepById = (clientId: string) => {
    setDraftSteps((prev) => prev.filter((st) => st.client_id !== clientId));
    setIsDirty(true);
  };

  const getDomoticsKey = (step: DraftStep) => {
    if (step.type === "ha_action") return `home_assistant:${String(step.params.entity_id || "")}`;
    if (step.type === "sonoff_power") return `sonoff_lan:${String(step.params.device_id || "")}`;
    return `tuya_lan:${String(step.params.device_id || "")}`;
  };

  const handleDomoticsDeviceChange = (clientId: string, composite: string) => {
    const [prov, ...rest] = composite.split(":");
    const id = rest.join(":");
    updateStepById(clientId, (cur) => {
      const isOn =
        cur.type === "ha_action"
          ? cur.params.action !== "turn_off"
          : Boolean(cur.params.on ?? true);

      if (prov === "sonoff_lan") {
        return { ...cur, type: "sonoff_power", params: { device_id: id, on: isOn } };
      }
      if (prov === "home_assistant") {
        return { ...cur, type: "ha_action", params: { entity_id: id, action: isOn ? "turn_on" : "turn_off" } };
      }
      return { ...cur, type: "tuya_power", params: { device_id: id, on: isOn } };
    });
  };

  const handleDomoticsPowerChange = (clientId: string, on: boolean) => {
    updateStepById(clientId, (cur) => {
      if (cur.type === "ha_action") {
        return { ...cur, params: { ...cur.params, action: on ? "turn_on" : "turn_off" } };
      }
      return { ...cur, params: { ...cur.params, on } };
    });
  };

  const handleRequestClose = () => {
    if (isDirty && !window.confirm("Hay cambios sin guardar. ¿Salir igual?")) {
      return;
    }
    onClose();
  };

  const handleSubmit = async () => {
    if (!name.trim()) return;
    setSaving(true);
    try {
      const cleanSteps: SceneStepPayload[] = draftSteps.map(({ type, params, delay_seconds }) => ({
        type,
        params,
        delay_seconds,
      }));
      await onSave({
        name: name.trim(),
        aliases: aliasesText
          .split(",")
          .map((s) => s.trim().toLowerCase())
          .filter(Boolean),
        announcement: announcement.trim(),
        enabled,
        steps: cleanSteps,
      });
      setIsDirty(false);
      onClose();
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs">
      <div className="flex max-h-[90vh] w-full max-w-3xl flex-col rounded-2xl border border-border bg-surface shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-border px-6 py-4">
          <div>
            <h2 className="text-lg font-semibold text-text-primary">
              {scene ? `Editar escena: ${scene.name}` : "Nueva escena"}
            </h2>
            <p className="text-xs text-text-muted">
              Armá una secuencia de acciones entre dispositivos, TV, apps y PC con retrasos opcionales.
            </p>
          </div>
          <button
            type="button"
            onClick={handleRequestClose}
            className="rounded-lg p-1.5 text-text-muted hover:bg-canvas hover:text-text-primary"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
          {/* Datos generales */}
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-text-secondary">Nombre</label>
              <input
                value={name}
                onChange={(e) => {
                  setName(e.target.value);
                  setIsDirty(true);
                }}
                placeholder="Ej. Modo Cine"
                className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary focus:border-accent focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-secondary">
                Alias de voz (separados por coma)
              </label>
              <input
                value={aliasesText}
                onChange={(e) => {
                  setAliasesText(e.target.value);
                  setIsDirty(true);
                }}
                placeholder="Ej. modo cine, cine, película"
                className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary focus:border-accent focus:outline-none"
              />
            </div>
            <div className="md:col-span-2">
              <label className="mb-1 block text-xs font-medium text-text-secondary">
                Anuncio por voz opcional al finalizar la escena (TTS)
              </label>
              <input
                value={announcement}
                onChange={(e) => {
                  setAnnouncement(e.target.value);
                  setIsDirty(true);
                }}
                placeholder="Ej. Modo cine activado."
                className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary focus:border-accent focus:outline-none"
              />
            </div>
          </div>

          <div
            onClick={() => {
              setEnabled((prev) => !prev);
              setIsDirty(true);
            }}
            className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-border bg-canvas/60 px-4 py-3"
          >
            <div>
              <p className="text-sm font-medium text-text-primary">Escena habilitada</p>
              <p className="text-xs text-text-muted">
                Si está deshabilitada, se bloquea su ejecución desde el botón Ejecutar, voz, horarios y remoto móvil.
              </p>
            </div>
            <ToggleSwitch
              checked={enabled}
              onChange={(next) => {
                setEnabled(next);
                setIsDirty(true);
              }}
              size="md"
              ariaLabel="Escena habilitada"
            />
          </div>

          {/* Constructor de pasos */}
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-text-primary">
                Pasos de la escena ({draftSteps.length})
              </h3>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={newStepCat}
                  onChange={(e) => setNewStepCat(e.target.value as StepCategory)}
                  className="rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs text-text-primary focus:border-accent focus:outline-none"
                >
                  <option value="domotics">Dispositivo domótico (Smart Life / Sonoff / HA)</option>
                  <option value="android_tv_key">Smart TV TCL</option>
                  <option value="launch_app">Abrir app del lanzador</option>
                  <option value="pc_volume">Volumen PC (0–100%)</option>
                  <option value="keep_awake">Mantener PC despierta (ON/OFF)</option>
                  <option value="media_action">Control multimedia PC</option>
                  <option value="tts">Anuncio por voz (TTS)</option>
                </select>
                <button
                  type="button"
                  onClick={addStep}
                  className="flex items-center gap-1 rounded-xl bg-accent px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span>Agregar paso</span>
                </button>
              </div>
            </div>

            {draftSteps.length === 0 ? (
              <div className="rounded-xl border border-dashed border-border bg-canvas/40 p-6 text-center text-xs text-text-muted">
                Todavía no agregaste pasos. Elegí un tipo arriba y tocá <strong>Agregar paso</strong>.
              </div>
            ) : (
              <div className="space-y-2.5">
                {draftSteps.map((st, idx) => {
                  const isDomotics =
                    st.type === "tuya_power" || st.type === "sonoff_power" || st.type === "ha_action";
                  const domOn =
                    st.type === "ha_action"
                      ? st.params.action !== "turn_off"
                      : Boolean(st.params.on ?? true);

                  return (
                    <div
                      key={st.client_id}
                      className="flex flex-wrap items-center gap-2.5 rounded-xl border border-border bg-canvas/70 p-3"
                    >
                      <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-surface text-xs font-bold text-accent">
                        {idx + 1}
                      </span>

                      <div className="flex min-w-[220px] flex-1 flex-wrap items-center gap-2">
                        {isDomotics && (
                          <>
                            <select
                              value={getDomoticsKey(st)}
                              onChange={(e) => handleDomoticsDeviceChange(st.client_id, e.target.value)}
                              className="min-w-[180px] flex-1 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                            >
                              {domoticsDevices.length === 0 && (
                                <option value="">Sin dispositivos domóticos</option>
                              )}
                              {domoticsDevices.map((d) => (
                                <option key={`${d.provider}:${d.id}`} value={`${d.provider}:${d.id}`}>
                                  {d.name} ({d.providerLabel})
                                </option>
                              ))}
                            </select>
                            <select
                              value={domOn ? "on" : "off"}
                              onChange={(e) => handleDomoticsPowerChange(st.client_id, e.target.value === "on")}
                              className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                            >
                              <option value="on">Encender</option>
                              <option value="off">Apagar</option>
                            </select>
                          </>
                        )}

                        {st.type === "android_tv_key" && (
                          <>
                            <select
                              value={String(st.params.tv_id || "")}
                              onChange={(e) =>
                                updateStepById(st.client_id, (cur) => ({
                                  ...cur,
                                  params: { ...cur.params, tv_id: e.target.value },
                                }))
                              }
                              className="min-w-[150px] flex-1 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                            >
                              {tvs.length === 0 && <option value="">Sin Smart TV configurada</option>}
                              {tvs.map((tv) => (
                                <option key={tv.id} value={tv.id}>
                                  TV: {tv.name}
                                </option>
                              ))}
                            </select>
                            <select
                              value={String(st.params.key || "POWER")}
                              onChange={(e) =>
                                updateStepById(st.client_id, (cur) => ({
                                  ...cur,
                                  params: { ...cur.params, key: e.target.value },
                                }))
                              }
                              className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                            >
                              {TV_KEYS.map((k) => (
                                <option key={k.value} value={k.value}>
                                  {k.label}
                                </option>
                              ))}
                            </select>
                          </>
                        )}

                        {st.type === "launch_app" && (
                          <select
                            value={String(st.params.app_id || "")}
                            onChange={(e) =>
                              updateStepById(st.client_id, (cur) => ({
                                ...cur,
                                params: { ...cur.params, app_id: e.target.value },
                              }))
                            }
                            className="min-w-[200px] flex-1 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                          >
                            {launcherApps.length === 0 && <option value="">Sin apps configuradas</option>}
                            {launcherApps.map((app) => (
                              <option key={app.id} value={app.id}>
                                Abrir app: {app.name}
                              </option>
                            ))}
                          </select>
                        )}

                        {st.type === "pc_volume" && (
                          <div className="flex items-center gap-2 text-xs text-text-secondary">
                            <span>Volumen PC:</span>
                            <input
                              type="number"
                              min={0}
                              max={100}
                              value={Number(st.params.level ?? 60)}
                              onChange={(e) => {
                                const lvl = Math.max(0, Math.min(100, Number(e.target.value) || 0));
                                updateStepById(st.client_id, (cur) => ({
                                  ...cur,
                                  params: { ...cur.params, level: lvl },
                                }));
                              }}
                              className="w-16 rounded-lg border border-border bg-surface px-2 py-1 text-center text-text-primary"
                            />
                            <span>%</span>
                          </div>
                        )}

                        {st.type === "keep_awake" && (
                          <div className="flex items-center gap-2 text-xs text-text-secondary">
                            <span>Mantener PC despierta:</span>
                            <select
                              value={st.params.enabled ? "on" : "off"}
                              onChange={(e) =>
                                updateStepById(st.client_id, (cur) => ({
                                  ...cur,
                                  params: { ...cur.params, enabled: e.target.value === "on" },
                                }))
                              }
                              className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                            >
                              <option value="on">Activar (ON)</option>
                              <option value="off">Desactivar (OFF)</option>
                            </select>
                          </div>
                        )}

                        {st.type === "media_action" && (
                          <div className="flex items-center gap-2 text-xs text-text-secondary">
                            <span>Multimedia PC:</span>
                            <select
                              value={String(st.params.action || "play_pause")}
                              onChange={(e) =>
                                updateStepById(st.client_id, (cur) => ({
                                  ...cur,
                                  params: { ...cur.params, action: e.target.value },
                                }))
                              }
                              className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                            >
                              {MEDIA_ACTIONS.map((a) => (
                                <option key={a.value} value={a.value}>
                                  {a.label}
                                </option>
                              ))}
                            </select>
                          </div>
                        )}

                        {st.type === "tts" && (
                          <input
                            value={String(st.params.text || "")}
                            onChange={(e) =>
                              updateStepById(st.client_id, (cur) => ({
                                ...cur,
                                params: { ...cur.params, text: e.target.value },
                              }))
                            }
                            placeholder="Texto a decir por voz (TTS)"
                            className="min-w-[200px] flex-1 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                          />
                        )}
                      </div>

                      {/* Retraso opcional */}
                      <label className="flex items-center gap-1 text-[11px] text-text-muted">
                        <span>Espera</span>
                        <input
                          type="number"
                          min={0}
                          max={30}
                          value={st.delay_seconds}
                          onChange={(e) => {
                            const secs = Math.max(0, Math.min(30, Number(e.target.value) || 0));
                            updateStepById(st.client_id, (cur) => ({
                              ...cur,
                              delay_seconds: secs,
                            }));
                          }}
                          className="w-12 rounded-lg border border-border bg-surface px-1.5 py-1 text-center text-xs text-text-primary"
                        />
                        <span>s</span>
                      </label>

                      {/* Reordenar y borrar */}
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          disabled={idx === 0}
                          onClick={() => moveStepById(st.client_id, -1)}
                          title="Subir paso"
                          className="rounded-lg p-1 text-text-muted hover:bg-surface hover:text-text-primary disabled:opacity-30"
                        >
                          <ArrowUp className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          disabled={idx === draftSteps.length - 1}
                          onClick={() => moveStepById(st.client_id, 1)}
                          title="Bajar paso"
                          className="rounded-lg p-1 text-text-muted hover:bg-surface hover:text-text-primary disabled:opacity-30"
                        >
                          <ArrowDown className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => removeStepById(st.client_id)}
                          title="Quitar paso"
                          className="rounded-lg p-1 text-text-muted hover:bg-surface hover:text-rose-400"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between gap-2 border-t border-border px-6 py-4">
          <span className="text-[11px] text-amber-300/90">
            {isDirty ? "Hay cambios sin guardar" : ""}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleRequestClose}
              className="rounded-xl border border-border bg-canvas px-4 py-2 text-xs font-medium text-text-secondary hover:text-text-primary"
            >
              Cancelar
            </button>
            <button
              type="button"
              disabled={saving || !name.trim()}
              onClick={handleSubmit}
              className="rounded-xl bg-accent px-5 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover disabled:opacity-50"
            >
              {saving ? "Guardando..." : scene ? "Guardar cambios" : "Crear escena"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
