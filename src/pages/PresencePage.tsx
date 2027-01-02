import { useCallback, useEffect, useState } from "react";
import {
  Info,
  Plus,
  RefreshCw,
  Sparkles,
  Trash2,
  UserCheck,
  UserX,
  Volume2,
  Wifi,
} from "lucide-react";
import { ToggleSwitch } from "../components/ToggleSwitch";
import { api } from "../services/api";
import type { PresenceConfig, PresenceStatus, SceneItem } from "../types/api";

interface PresencePageProps {
  onNotice: (message: string) => void;
}

function formatLocalTime(iso?: string | null): string {
  if (!iso) return "Nunca";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("es-AR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function PresencePage({ onNotice }: PresencePageProps) {
  const [status, setStatus] = useState<PresenceStatus | null>(null);
  const [scenes, setScenes] = useState<SceneItem[]>([]);
  const [tuyaDevices, setTuyaDevices] = useState<Array<{ id: string; name: string }>>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [polling, setPolling] = useState(false);
  const [simulating, setSimulating] = useState(false);

  // Nuevo dispositivo Wi-Fi
  const [devName, setDevName] = useState("");
  const [devIp, setDevIp] = useState("");
  const [devMac, setDevMac] = useState("");

  // Borrador editable de saludo y parámetros
  const [draft, setDraft] = useState<PresenceConfig | null>(null);

  const loadAll = useCallback(async () => {
    try {
      const [st, sc, dom] = await Promise.all([
        api.getPresenceStatus(),
        api.listScenes(),
        api.listTuyaDevices().catch(() => ({ devices: [] })),
      ]);
      setStatus(st);
      setDraft(st.config);
      setScenes(sc.scenes || []);
      setTuyaDevices(
        (dom.devices || [])
          .filter((d) => d.supports_power !== false)
          .map((d) => ({ id: String(d.id ?? ""), name: String(d.name ?? "") }))
      );
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error cargando Presencia.");
    } finally {
      setLoading(false);
    }
  }, [onNotice]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const patchConfigImmediate = async (partial: Partial<PresenceConfig>, label?: string) => {
    setSaving(true);
    try {
      const res = await api.updatePresenceConfig(partial);
      setStatus(res.status);
      setDraft(res.status.config);
      if (label) onNotice(label);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo guardar la configuración.");
    } finally {
      setSaving(false);
    }
  };

  const handleSaveDraft = async () => {
    if (!draft) return;
    await patchConfigImmediate(draft, "Configuración de Presencia guardada.");
  };

  const handleAddDevice = async () => {
    if (!devName.trim()) {
      onNotice("Ingresá un nombre para el celular o dispositivo.");
      return;
    }
    if (!devIp.trim() && !devMac.trim()) {
      onNotice("Indicá al menos una IP local o dirección MAC.");
      return;
    }
    try {
      const res = await api.addPresenceDevice({
        name: devName.trim(),
        ip: devIp.trim(),
        mac: devMac.trim(),
        enabled: true,
      });
      setStatus(res.status);
      setDevName("");
      setDevIp("");
      setDevMac("");
      onNotice(`Dispositivo "${res.device.name}" agregado.`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error agregando dispositivo.");
    }
  };

  const handleToggleDevice = async (id: string, enabled: boolean) => {
    try {
      const res = await api.updatePresenceDevice(id, { enabled });
      setStatus(res.status);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error actualizando dispositivo.");
    }
  };

  const handleDeleteDevice = async (id: string) => {
    try {
      const res = await api.deletePresenceDevice(id);
      setStatus(res.status);
      onNotice("Dispositivo eliminado.");
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error eliminando dispositivo.");
    }
  };

  const handlePollNow = async () => {
    setPolling(true);
    try {
      const res = await api.pollPresenceNow();
      setStatus(res.status);
      onNotice(`Estado actualizado: ${res.status.state_label}`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error comprobando red local.");
    } finally {
      setPolling(false);
    }
  };

  const handleSimulateArrival = async () => {
    setSimulating(true);
    try {
      const res = await api.simulatePresenceArrival();
      if (res.ok) {
        onNotice(res.greeting ? `Saludo: "${res.greeting}"` : "Llegada simulada.");
      } else {
        onNotice(res.error || "No se pudo simular la llegada.");
      }
      await loadAll();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error simulando llegada.");
    } finally {
      setSimulating(false);
    }
  };

  if (loading || !status || !draft) {
    return (
      <div className="p-6 text-sm text-text-secondary">
        Cargando detección de presencia por Wi-Fi...
      </div>
    );
  }

  const isHome = status.state === "home";

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-6">
      {/* Encabezado + Estado actual */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2.5 text-2xl font-bold text-text-primary">
            <Wifi className="h-6 w-6 text-accent" />
            Presencia Wi-Fi y Bienvenida
          </h1>
          <p className="mt-1 text-sm text-text-secondary">
            Detecta tu llegada o salida por red local (ping + ARP), sin sensores externos ni nube.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            disabled={polling}
            onClick={handlePollNow}
            className="flex items-center gap-2 rounded-xl border border-border bg-surface px-3.5 py-2 text-xs font-medium text-text-primary transition hover:border-accent disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${polling ? "animate-spin" : ""}`} />
            Comprobar ahora
          </button>
          <button
            type="button"
            disabled={simulating}
            onClick={handleSimulateArrival}
            className="flex items-center gap-2 rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 transition hover:bg-sky-400 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {simulating ? "Simulando..." : "Simular llegada"}
          </button>
        </div>
      </div>

      {/* Tarjeta de estado + interruptor general */}
      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-2xl border border-border bg-surface p-5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div
                className={`flex h-11 w-11 items-center justify-center rounded-xl ${
                  isHome ? "bg-active/15 text-active" : "bg-slate-800 text-text-muted"
                }`}
              >
                {isHome ? <UserCheck className="h-6 w-6" /> : <UserX className="h-6 w-6" />}
              </div>
              <div>
                <div className="text-xs uppercase tracking-wider text-text-muted">Estado actual</div>
                <div className={`text-lg font-bold ${isHome ? "text-active" : "text-text-primary"}`}>
                  {status.state_label}
                </div>
              </div>
            </div>

            <div className="flex items-center gap-2.5">
              <span className="text-xs text-text-secondary">Detección</span>
              <ToggleSwitch
                checked={draft.enabled}
                disabled={saving}
                ariaLabel="Activar detección de presencia"
                onChange={(val) =>
                  patchConfigImmediate(
                    { enabled: val },
                    val ? "Detección de presencia activada." : "Detección de presencia pausada."
                  )
                }
              />
            </div>
          </div>

          <div className="mt-4 grid grid-cols-2 gap-3 rounded-xl border border-border/70 bg-canvas/60 p-3 text-xs">
            <div>
              <span className="text-text-muted">Última vez visto:</span>
              <div className="mt-0.5 font-medium text-text-primary">
                {formatLocalTime(status.last_seen_at)}
              </div>
            </div>
            <div>
              <span className="text-text-muted">Último saludo:</span>
              <div className="mt-0.5 font-medium text-text-primary">
                {formatLocalTime(status.last_greeting_at)}
              </div>
            </div>
          </div>
        </div>

        {/* Recordatorio MAC aleatoria / IP fija */}
        <div className="rounded-2xl border border-amber-500/30 bg-amber-500/5 p-5">
          <div className="flex items-start gap-3">
            <Info className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" />
            <div className="space-y-1.5 text-xs leading-relaxed text-slate-300">
              <p className="font-semibold text-amber-300">
                Recomendación para máxima confiabilidad en Android / iOS
              </p>
              <p>
                Los celulares modernos usan <strong>MAC aleatoria</strong> y pueden cambiar de IP al reconectarse al Wi-Fi.
                Para evitar falsos ausentes, desactivá <em>"Dirección MAC aleatoria / privada"</em> para tu red Wi-Fi de casa
                o reservá una <strong>IP fija (DHCP)</strong> en tu router.
              </p>
              <p className="text-text-muted">
                Al iniciar Sitges Home no se dispara el saludo automáticamente: requiere una transición real de Ausente → En casa.
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Dispositivos Wi-Fi */}
      <div className="rounded-2xl border border-border bg-surface p-5 space-y-4">
        <div>
          <h2 className="text-base font-semibold text-text-primary">Dispositivos a monitorear</h2>
          <p className="text-xs text-text-secondary">
            Si al menos un dispositivo habilitado responde en la red local, el hogar figura como En casa.
          </p>
        </div>

        <div className="grid gap-3 md:grid-cols-4">
          <input
            value={devName}
            onChange={(e) => setDevName(e.target.value)}
            placeholder="Nombre (ej. Celular Maxi)"
            className="rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary outline-none focus:border-accent"
          />
          <input
            value={devIp}
            onChange={(e) => setDevIp(e.target.value)}
            placeholder="IP local (ej. 192.168.1.45)"
            className="rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary outline-none focus:border-accent"
          />
          <input
            value={devMac}
            onChange={(e) => setDevMac(e.target.value)}
            placeholder="MAC opcional (AA:BB:CC:...)"
            className="rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary outline-none focus:border-accent"
          />
          <button
            type="button"
            onClick={handleAddDevice}
            className="flex items-center justify-center gap-2 rounded-xl bg-accent/15 px-4 py-2 text-sm font-semibold text-accent transition hover:bg-accent/25"
          >
            <Plus className="h-4 w-4" />
            Agregar
          </button>
        </div>

        {status.devices.length === 0 ? (
          <div className="rounded-xl border border-dashed border-border p-4 text-center text-xs text-text-muted">
            Todavía no agregaste ningún celular o dispositivo Wi-Fi.
          </div>
        ) : (
          <div className="divide-y divide-border/60 rounded-xl border border-border bg-canvas/50">
            {status.devices.map((dev) => (
              <div key={dev.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span
                      className={`h-2 w-2 rounded-full ${
                        dev.present ? "bg-active shadow-[0_0_6px_#10B981]" : "bg-slate-600"
                      }`}
                    />
                    <span className="font-medium text-sm text-text-primary">{dev.name}</span>
                    <span className="rounded bg-surface px-2 py-0.5 text-[11px] text-text-muted">
                      {dev.ip || "Sin IP"} {dev.mac ? `· ${dev.mac}` : ""}
                    </span>
                  </div>
                  <div className="mt-0.5 text-[11px] text-text-muted">
                    {dev.present ? "Presente en LAN" : "Sin respuesta"} · Última vez:{" "}
                    {formatLocalTime(dev.last_seen_at)}
                  </div>
                </div>

                <div className="flex items-center gap-3">
                  <ToggleSwitch
                    checked={dev.enabled}
                    ariaLabel={`Habilitar ${dev.name}`}
                    onChange={(val) => handleToggleDevice(dev.id, val)}
                  />
                  <button
                    type="button"
                    onClick={() => handleDeleteDevice(dev.id)}
                    title="Eliminar dispositivo"
                    className="rounded-lg p-1.5 text-text-muted transition hover:bg-rose-500/15 hover:text-rose-400"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Saludo de bienvenida por voz + Histéresis */}
      <div className="rounded-2xl border border-border bg-surface p-5 space-y-5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <Volume2 className="h-5 w-5 text-accent" />
            <div>
              <h2 className="text-base font-semibold text-text-primary">Saludo de bienvenida por voz</h2>
              <p className="text-xs text-text-secondary">
                Se pronuncia al pasar de Ausente → En casa, respetando horario de silencio y cooldown.
              </p>
            </div>
          </div>
          <ToggleSwitch
            checked={draft.greeting_enabled}
            ariaLabel="Activar saludo de bienvenida"
            onChange={(val) => setDraft({ ...draft, greeting_enabled: val })}
          />
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <div className="md:col-span-2">
            <label className="mb-1.5 block text-xs font-medium text-text-secondary">
              Frase de bienvenida
            </label>
            <input
              value={draft.greeting_text}
              onChange={(e) => setDraft({ ...draft, greeting_text: e.target.value })}
              className="w-full rounded-xl border border-border bg-canvas px-3.5 py-2.5 text-sm text-text-primary outline-none focus:border-accent"
            />
          </div>

          <div className="flex items-center justify-between rounded-xl border border-border bg-canvas/60 px-4 py-3">
            <span className="text-xs font-medium text-text-primary">Mencionar hora actual</span>
            <ToggleSwitch
              checked={draft.greeting_include_time}
              ariaLabel="Mencionar hora actual"
              onChange={(val) => setDraft({ ...draft, greeting_include_time: val })}
            />
          </div>

          <div className="flex items-center justify-between rounded-xl border border-border bg-canvas/60 px-4 py-3">
            <span className="text-xs font-medium text-text-primary">Mencionar clima local</span>
            <ToggleSwitch
              checked={draft.greeting_include_weather}
              ariaLabel="Mencionar clima local"
              onChange={(val) => setDraft({ ...draft, greeting_include_weather: val })}
            />
          </div>

          <div className="rounded-xl border border-border bg-canvas/60 p-4 space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-text-primary">Horario de silencio</span>
              <ToggleSwitch
                checked={draft.quiet_hours_enabled}
                ariaLabel="Activar horario de silencio"
                onChange={(val) => setDraft({ ...draft, quiet_hours_enabled: val })}
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="text-[11px] text-text-muted">Desde</label>
                <input
                  type="time"
                  value={draft.quiet_start_hhmm}
                  onChange={(e) => setDraft({ ...draft, quiet_start_hhmm: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                />
              </div>
              <div>
                <label className="text-[11px] text-text-muted">Hasta</label>
                <input
                  type="time"
                  value={draft.quiet_end_hhmm}
                  onChange={(e) => setDraft({ ...draft, quiet_end_hhmm: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                />
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-border bg-canvas/60 p-4 space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-[11px] text-text-muted">Ausente tras (min)</label>
                <input
                  type="number"
                  min={2}
                  max={120}
                  value={draft.away_after_minutes}
                  onChange={(e) =>
                    setDraft({ ...draft, away_after_minutes: Math.max(2, Number(e.target.value) || 12) })
                  }
                  className="mt-1 w-full rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                />
              </div>
              <div>
                <label className="text-[11px] text-text-muted">Cooldown saludo (min)</label>
                <input
                  type="number"
                  min={5}
                  max={1440}
                  value={draft.greeting_cooldown_minutes}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      greeting_cooldown_minutes: Math.max(5, Number(e.target.value) || 120),
                    })
                  }
                  className="mt-1 w-full rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                />
              </div>
            </div>
          </div>
        </div>

        {/* Acciones opcionales al llegar / al salir */}
        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-xl border border-border bg-canvas/60 p-4 space-y-3">
            <div className="text-xs font-semibold text-text-primary">Acción opcional al llegar</div>
            <select
              value={draft.arrive_action?.type || "none"}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  arrive_action: {
                    ...draft.arrive_action,
                    type: e.target.value as "none" | "scene" | "device",
                  },
                })
              }
              className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-xs text-text-primary"
            >
              <option value="none">Ninguna</option>
              <option value="scene">Ejecutar escena</option>
              <option value="device">Encender / apagar dispositivo</option>
            </select>

            {draft.arrive_action?.type === "scene" && (
              <select
                value={draft.arrive_action.scene_id || ""}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    arrive_action: { ...draft.arrive_action, scene_id: e.target.value },
                  })
                }
                className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-xs text-text-primary"
              >
                <option value="">Elegí una escena...</option>
                {scenes.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} {s.enabled ? "" : "(Deshabilitada)"}
                  </option>
                ))}
              </select>
            )}

            {draft.arrive_action?.type === "device" && (
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={draft.arrive_action.device_id || ""}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      arrive_action: {
                        ...draft.arrive_action,
                        provider: "tuya_lan",
                        device_id: e.target.value,
                        on: draft.arrive_action.on ?? true,
                      },
                    })
                  }
                  className="rounded-lg border border-border bg-surface px-2.5 py-2 text-xs text-text-primary"
                >
                  <option value="">Equipo...</option>
                  {tuyaDevices.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name}
                    </option>
                  ))}
                </select>
                <select
                  value={draft.arrive_action.on === false ? "off" : "on"}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      arrive_action: { ...draft.arrive_action, on: e.target.value === "on" },
                    })
                  }
                  className="rounded-lg border border-border bg-surface px-2.5 py-2 text-xs text-text-primary"
                >
                  <option value="on">Encender</option>
                  <option value="off">Apagar</option>
                </select>
              </div>
            )}

            <div className="flex items-center justify-between pt-1">
              <span className="text-xs text-text-secondary">Solo de noche (después del atardecer)</span>
              <ToggleSwitch
                checked={Boolean(draft.arrive_action?.only_at_night)}
                ariaLabel="Solo de noche al llegar"
                onChange={(val) =>
                  setDraft({
                    ...draft,
                    arrive_action: { ...draft.arrive_action, only_at_night: val },
                  })
                }
              />
            </div>
          </div>

          <div className="rounded-xl border border-border bg-canvas/60 p-4 space-y-3">
            <div className="text-xs font-semibold text-text-primary">Acción opcional al salir</div>
            <select
              value={draft.leave_action?.type || "none"}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  leave_action: {
                    ...draft.leave_action,
                    type: e.target.value as "none" | "scene" | "device",
                  },
                })
              }
              className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-xs text-text-primary"
            >
              <option value="none">Ninguna</option>
              <option value="scene">Ejecutar escena</option>
              <option value="device">Encender / apagar dispositivo</option>
            </select>

            {draft.leave_action?.type === "scene" && (
              <select
                value={draft.leave_action.scene_id || ""}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    leave_action: { ...draft.leave_action, scene_id: e.target.value },
                  })
                }
                className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-xs text-text-primary"
              >
                <option value="">Elegí una escena...</option>
                {scenes.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} {s.enabled ? "" : "(Deshabilitada)"}
                  </option>
                ))}
              </select>
            )}

            {draft.leave_action?.type === "device" && (
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={draft.leave_action.device_id || ""}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      leave_action: {
                        ...draft.leave_action,
                        provider: "tuya_lan",
                        device_id: e.target.value,
                        on: draft.leave_action.on ?? false,
                      },
                    })
                  }
                  className="rounded-lg border border-border bg-surface px-2.5 py-2 text-xs text-text-primary"
                >
                  <option value="">Equipo...</option>
                  {tuyaDevices.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name}
                    </option>
                  ))}
                </select>
                <select
                  value={draft.leave_action.on === true ? "on" : "off"}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      leave_action: { ...draft.leave_action, on: e.target.value === "on" },
                    })
                  }
                  className="rounded-lg border border-border bg-surface px-2.5 py-2 text-xs text-text-primary"
                >
                  <option value="off">Apagar</option>
                  <option value="on">Encender</option>
                </select>
              </div>
            )}
          </div>
        </div>

        <div className="flex justify-end">
          <button
            type="button"
            disabled={saving}
            onClick={handleSaveDraft}
            className="rounded-xl bg-accent px-5 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 disabled:opacity-50"
          >
            {saving ? "Guardando..." : "Guardar configuración de Presencia"}
          </button>
        </div>
      </div>
    </div>
  );
}
