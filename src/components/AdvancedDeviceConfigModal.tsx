import { useEffect, useState } from "react";
import { Play, RotateCcw, Save, X } from "lucide-react";
import { api } from "../services/api";
import type { AdvancedActionKind, AdvancedDevice, AdvancedDeviceAction } from "../types/api";
import { ToggleSwitch } from "./ToggleSwitch";

interface AdvancedDeviceConfigModalProps {
  device: AdvancedDevice | null;
  onClose: () => void;
  onSaved: (updated: AdvancedDevice) => void;
  onNotice: (message: string) => void;
}

export function AdvancedDeviceConfigModal({
  device,
  onClose,
  onSaved,
  onNotice,
}: AdvancedDeviceConfigModalProps) {
  const [displayName, setDisplayName] = useState("");
  const [actions, setActions] = useState<AdvancedDeviceAction[]>([]);
  const [showOnDashboard, setShowOnDashboard] = useState(false);
  const [showOnRemote, setShowOnRemote] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testingId, setTestingId] = useState<string | null>(null);

  useEffect(() => {
    if (!device) return;
    setDisplayName(device.display_name || device.name);
    setShowOnDashboard(Boolean(device.show_on_dashboard));
    setShowOnRemote(Boolean(device.show_on_remote));
    setActions(
      (device.actions || []).map((a) => ({
        ...a,
        options: a.options ? [...a.options] : undefined,
      }))
    );
  }, [device?.id, device?.show_on_dashboard, device?.show_on_remote]);

  if (!device) return null;

  const updateAction = (id: string, patch: Partial<AdvancedDeviceAction>) => {
    setActions((prev) => prev.map((a) => (a.id === id ? { ...a, ...patch } : a)));
  };

  const handleTest = async (act: AdvancedDeviceAction) => {
    if (act.kind === "metric") return;
    setTestingId(act.id);
    try {
      let val: unknown = act.value !== undefined ? act.value : true;
      if (act.kind === "select") {
        val = (act.options && act.options[0]) || "";
      } else if (act.kind === "dpad") {
        val = (act.options && act.options.includes("stop") ? "stop" : act.options?.[0]) || "stop";
      }
      const res = await api.executeAdvancedDeviceAction(device.id, act.code, val);
      if (res.ok === false) {
        onNotice(res.error || `Error probando "${act.label}".`);
      } else {
        onNotice(`Prueba enviada: ${act.label} (${act.code}=${String(val)})`);
      }
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo probar la acción.");
    } finally {
      setTestingId(null);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const res = await api.saveAdvancedDeviceConfig(device.id, {
        display_name: displayName.trim() || device.name,
        actions,
        show_on_dashboard: showOnDashboard,
        show_on_remote: showOnRemote,
      });
      onSaved(res.device);
      onNotice(`Configuración guardada para "${res.device.display_name}".`);
      onClose();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo guardar la configuración.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
      <div className="flex max-h-[88vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-border bg-surface shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-border px-6 py-4">
          <div>
            <h2 className="text-lg font-semibold text-text-primary">
              Configurar acciones · {device.name}
            </h2>
            <p className="text-xs text-text-muted">
              {device.category_label} ({device.category || "genérico"}) · Elegí qué controles y métricas mostrar en Inicio y en el Remoto móvil.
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
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div className="min-w-[240px] flex-1">
              <label className="mb-1 block text-xs font-medium text-text-secondary">
                Nombre visible (en Inicio y Remoto)
              </label>
              <input
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary outline-none focus:border-accent"
              />
            </div>
            <button
              type="button"
              onClick={() =>
                setActions(
                  (device.suggested_actions || []).map((a) => ({
                    ...a,
                    options: a.options ? [...a.options] : undefined,
                  }))
                )
              }
              className="flex items-center gap-1.5 rounded-xl border border-border bg-canvas px-3 py-2 text-xs font-medium text-text-secondary hover:border-accent/60 hover:text-text-primary"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              <span>Restaurar sugeridos</span>
            </button>
          </div>

          {/* Visibilidad independiente en Inicio y Remoto móvil */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="flex items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-4 py-3">
              <div>
                <p className="text-xs font-semibold text-text-primary">Mostrar en Inicio</p>
                <p className="text-[11px] text-text-muted">Pestaña al lado de TV en la app</p>
              </div>
              <ToggleSwitch
                size="sm"
                checked={showOnDashboard}
                onChange={setShowOnDashboard}
                ariaLabel="Mostrar en Inicio"
              />
            </div>
            <div className="flex items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-4 py-3">
              <div>
                <p className="text-xs font-semibold text-text-primary">Mostrar en Remoto móvil</p>
                <p className="text-[11px] text-text-muted">Pestaña al lado de TV en /remote</p>
              </div>
              <ToggleSwitch
                size="sm"
                checked={showOnRemote}
                onChange={setShowOnRemote}
                ariaLabel="Mostrar en Remoto móvil"
              />
            </div>
          </div>

          <div className="space-y-2.5">
            <p className="text-xs font-semibold uppercase tracking-wider text-text-muted">
              Acciones y métricas detectadas ({actions.length})
            </p>

            {actions.map((act) => {
              const fnSpec = device.functions?.[act.code];
              const isEnumFn = Boolean(fnSpec?.range && fnSpec.range.length > 0);
              return (
                <div
                  key={act.id}
                  className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-canvas/70 px-4 py-3"
                >
                  <ToggleSwitch
                    size="sm"
                    checked={act.enabled}
                    onChange={(next) => updateAction(act.id, { enabled: next })}
                    ariaLabel={`Activar ${act.label}`}
                  />

                  <div className="min-w-[160px] flex-1">
                    <input
                      type="text"
                      value={act.label}
                      onChange={(e) => updateAction(act.id, { label: e.target.value })}
                      className="w-full rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs font-medium text-text-primary outline-none focus:border-accent"
                    />
                    <p className="mt-1 text-[10px] text-text-muted">
                      DP: <code>{act.code}</code>
                      {act.value !== undefined && act.kind === "button"
                        ? ` · valor=${String(act.value)}`
                        : ""}
                      {act.options && act.options.length > 0
                        ? ` · opciones: ${act.options.join(", ")}`
                        : ""}
                    </p>
                  </div>

                  {/* Tipo de control */}
                  {act.kind === "metric" ? (
                    <span className="rounded-lg bg-surface px-2.5 py-1 text-[11px] font-medium text-text-muted">
                      Métrica (lectura)
                    </span>
                  ) : isEnumFn ? (
                    <select
                      value={act.kind}
                      onChange={(e) => {
                        const nextKind = e.target.value as AdvancedActionKind;
                        updateAction(act.id, {
                          kind: nextKind,
                          options: fnSpec?.range ? [...fnSpec.range] : act.options,
                          value:
                            nextKind === "button"
                              ? act.value !== undefined
                                ? act.value
                                : fnSpec?.range?.[0]
                              : undefined,
                        });
                      }}
                      className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-secondary outline-none focus:border-accent"
                    >
                      <option value="select">Selector de opciones</option>
                      <option value="button">Botón directo</option>
                      {act.code === "direction_control" && <option value="dpad">Cruceta direccional</option>}
                    </select>
                  ) : (
                    <span className="rounded-lg bg-surface px-2.5 py-1 text-[11px] font-medium text-text-secondary">
                      Botón directo
                    </span>
                  )}

                  {/* Probar acción */}
                  {act.kind !== "metric" && (
                    <button
                      type="button"
                      disabled={testingId !== null}
                      onClick={() => void handleTest(act)}
                      title="Probar acción en el dispositivo"
                      className="flex items-center gap-1 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-[11px] font-medium text-text-secondary transition hover:border-accent/60 hover:text-accent disabled:opacity-50"
                    >
                      <Play className="h-3 w-3" />
                      <span>{testingId === act.id ? "..." : "Probar"}</span>
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-2.5 border-t border-border px-6 py-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-border bg-canvas px-4 py-2 text-xs font-medium text-text-secondary hover:text-text-primary"
          >
            Cancelar
          </button>
          <button
            type="button"
            disabled={saving}
            onClick={() => void handleSave()}
            className="flex items-center gap-1.5 rounded-xl bg-accent px-5 py-2 text-xs font-semibold text-slate-950 transition hover:bg-accent-hover disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" />
            <span>{saving ? "Guardando..." : "Guardar"}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
