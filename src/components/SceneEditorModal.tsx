import { useState } from "react";
import { ArrowDown, ArrowUp, Plus, Trash2, X } from "lucide-react";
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

export interface SceneStepDraft {
  type: string;
  params: Record<string, unknown>;
  delay_seconds: number;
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
    steps: SceneStepDraft[];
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

export function SceneEditorModal({
  scene,
  domoticsDevices,
  tvs,
  launcherApps,
  onClose,
  onSave,
}: SceneEditorModalProps) {
  const [name, setName] = useState(scene?.name || "");
  const [aliasesText, setAliasesText] = useState((scene?.aliases || []).join(", "));
  const [announcement, setAnnouncement] = useState(scene?.announcement || "");
  const [enabled, setEnabled] = useState(scene ? scene.enabled : true);
  const [steps, setSteps] = useState<SceneStepDraft[]>(
    (scene?.steps || []).map((st) => ({
      type: st.type,
      params: { ...(st.params || {}) },
      delay_seconds: Number(st.delay_seconds || 0),
    }))
  );
  const [newStepCat, setNewStepCat] = useState<StepCategory>(
    domoticsDevices.length > 0 ? "domotics" : "pc_volume"
  );
  const [saving, setSaving] = useState(false);

  const addStep = () => {
    let draft: SceneStepDraft;
    if (newStepCat === "domotics") {
      const first = domoticsDevices[0];
      if (!first) {
        draft = { type: "tuya_power", params: { device_id: "", on: true }, delay_seconds: 0 };
      } else if (first.provider === "sonoff_lan") {
        draft = { type: "sonoff_power", params: { device_id: first.id, on: true }, delay_seconds: 0 };
      } else if (first.provider === "home_assistant") {
        draft = { type: "ha_action", params: { entity_id: first.id, action: "turn_on" }, delay_seconds: 0 };
      } else {
        draft = { type: "tuya_power", params: { device_id: first.id, on: true }, delay_seconds: 0 };
      }
    } else if (newStepCat === "android_tv_key") {
      draft = {
        type: "android_tv_key",
        params: { tv_id: tvs[0]?.id || "", key: "POWER" },
        delay_seconds: 0,
      };
    } else if (newStepCat === "launch_app") {
      draft = {
        type: "launch_app",
        params: { app_id: launcherApps[0]?.id || "" },
        delay_seconds: 0,
      };
    } else if (newStepCat === "pc_volume") {
      draft = { type: "pc_volume", params: { level: 60 }, delay_seconds: 0 };
    } else if (newStepCat === "keep_awake") {
      draft = { type: "keep_awake", params: { enabled: true }, delay_seconds: 0 };
    } else if (newStepCat === "media_action") {
      draft = { type: "media_action", params: { action: "play_pause" }, delay_seconds: 0 };
    } else {
      draft = { type: "tts", params: { text: "" }, delay_seconds: 0 };
    }
    setSteps((prev) => [...prev, draft]);
  };

  const updateStep = (idx: number, patch: Partial<SceneStepDraft>) => {
    setSteps((prev) => prev.map((st, i) => (i === idx ? { ...st, ...patch } : st)));
  };

  const moveStep = (idx: number, dir: -1 | 1) => {
    const target = idx + dir;
    if (target < 0 || target >= steps.length) return;
    setSteps((prev) => {
      const next = [...prev];
      const [item] = next.splice(idx, 1);
      next.splice(target, 0, item);
      return next;
    });
  };

  const removeStep = (idx: number) => {
    setSteps((prev) => prev.filter((_, i) => i !== idx));
  };

  const getDomoticsKey = (step: SceneStepDraft) => {
    if (step.type === "ha_action") return `home_assistant:${String(step.params.entity_id || "")}`;
    if (step.type === "sonoff_power") return `sonoff_lan:${String(step.params.device_id || "")}`;
    return `tuya_lan:${String(step.params.device_id || "")}`;
  };

  const handleDomoticsDeviceChange = (idx: number, composite: string) => {
    const [prov, ...rest] = composite.split(":");
    const id = rest.join(":");
    const cur = steps[idx];
    const isOn =
      cur.type === "ha_action"
        ? cur.params.action !== "turn_off"
        : Boolean(cur.params.on ?? true);

    if (prov === "sonoff_lan") {
      updateStep(idx, { type: "sonoff_power", params: { device_id: id, on: isOn } });
    } else if (prov === "home_assistant") {
      updateStep(idx, {
        type: "ha_action",
        params: { entity_id: id, action: isOn ? "turn_on" : "turn_off" },
      });
    } else {
      updateStep(idx, { type: "tuya_power", params: { device_id: id, on: isOn } });
    }
  };

  const handleDomoticsPowerChange = (idx: number, on: boolean) => {
    const cur = steps[idx];
    if (cur.type === "ha_action") {
      updateStep(idx, {
        params: { ...cur.params, action: on ? "turn_on" : "turn_off" },
      });
    } else {
      updateStep(idx, { params: { ...cur.params, on } });
    }
  };

  const handleSubmit = async () => {
    if (!name.trim()) return;
    setSaving(true);
    try {
      await onSave({
        name: name.trim(),
        aliases: aliasesText
          .split(",")
          .map((s) => s.trim().toLowerCase())
          .filter(Boolean),
        announcement: announcement.trim(),
        enabled,
        steps,
      });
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
            onClick={onClose}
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
                onChange={(e) => setName(e.target.value)}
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
                onChange={(e) => setAliasesText(e.target.value)}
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
                onChange={(e) => setAnnouncement(e.target.value)}
                placeholder="Ej. Modo cine activado."
                className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary focus:border-accent focus:outline-none"
              />
            </div>
          </div>

          <label className="flex cursor-pointer items-center justify-between rounded-xl border border-border bg-canvas/60 px-4 py-3">
            <div>
              <p className="text-sm font-medium text-text-primary">Escena habilitada</p>
              <p className="text-xs text-text-muted">
                Permite activarla por voz y desde horarios programados (siempre podés probarla manualmente con Ejecutar).
              </p>
            </div>
            <input
              type="checkbox"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
              className="h-4 w-4 accent-[#10B981]"
            />
          </label>

          {/* Constructor de pasos */}
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-text-primary">
                Pasos de la escena ({steps.length})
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

            {steps.length === 0 ? (
              <div className="rounded-xl border border-dashed border-border bg-canvas/40 p-6 text-center text-xs text-text-muted">
                Todavía no agregaste pasos. Elegí un tipo arriba y tocá <strong>Agregar paso</strong>.
              </div>
            ) : (
              <div className="space-y-2.5">
                {steps.map((st, idx) => {
                  const isDomotics =
                    st.type === "tuya_power" || st.type === "sonoff_power" || st.type === "ha_action";
                  const domOn =
                    st.type === "ha_action"
                      ? st.params.action !== "turn_off"
                      : Boolean(st.params.on ?? true);

                  return (
                    <div
                      key={idx}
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
                              onChange={(e) => handleDomoticsDeviceChange(idx, e.target.value)}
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
                              onChange={(e) => handleDomoticsPowerChange(idx, e.target.value === "on")}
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
                                updateStep(idx, { params: { ...st.params, tv_id: e.target.value } })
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
                                updateStep(idx, { params: { ...st.params, key: e.target.value } })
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
                              updateStep(idx, { params: { ...st.params, app_id: e.target.value } })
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
                              onChange={(e) =>
                                updateStep(idx, {
                                  params: {
                                    ...st.params,
                                    level: Math.max(0, Math.min(100, Number(e.target.value) || 0)),
                                  },
                                })
                              }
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
                                updateStep(idx, {
                                  params: { ...st.params, enabled: e.target.value === "on" },
                                })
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
                                updateStep(idx, { params: { ...st.params, action: e.target.value } })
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
                              updateStep(idx, { params: { ...st.params, text: e.target.value } })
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
                          onChange={(e) =>
                            updateStep(idx, {
                              delay_seconds: Math.max(0, Math.min(30, Number(e.target.value) || 0)),
                            })
                          }
                          className="w-12 rounded-lg border border-border bg-surface px-1.5 py-1 text-center text-xs text-text-primary"
                        />
                        <span>s</span>
                      </label>

                      {/* Reordenar y borrar */}
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          disabled={idx === 0}
                          onClick={() => moveStep(idx, -1)}
                          title="Subir paso"
                          className="rounded-lg p-1 text-text-muted hover:bg-surface hover:text-text-primary disabled:opacity-30"
                        >
                          <ArrowUp className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          disabled={idx === steps.length - 1}
                          onClick={() => moveStep(idx, 1)}
                          title="Bajar paso"
                          className="rounded-lg p-1 text-text-muted hover:bg-surface hover:text-text-primary disabled:opacity-30"
                        >
                          <ArrowDown className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => removeStep(idx)}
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
        <div className="flex items-center justify-end gap-2 border-t border-border px-6 py-4">
          <button
            type="button"
            onClick={onClose}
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
  );
}
