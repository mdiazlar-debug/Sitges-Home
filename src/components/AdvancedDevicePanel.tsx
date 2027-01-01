import { useState } from "react";
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Cpu,
  RefreshCw,
  Square,
} from "lucide-react";
import { api } from "../services/api";
import type { AdvancedDevice } from "../types/api";

const VALUE_LABELS_ES: Record<string, string> = {
  standby: "En espera",
  random: "Aleatorio",
  smart: "Automático",
  wall_follow: "Bordes",
  spiral: "Espiral",
  chargego: "Volver a base",
  mop: "Trapeo",
  spot: "Puntual",
};

interface AdvancedDevicePanelProps {
  device: AdvancedDevice;
  onDeviceUpdated: (updated: AdvancedDevice) => void;
  onRefreshAll?: () => Promise<void>;
  onNotice?: (message: string) => void;
}

export function AdvancedDevicePanel({
  device,
  onDeviceUpdated,
  onRefreshAll,
  onNotice,
}: AdvancedDevicePanelProps) {
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const enabledActions = (device.actions || []).filter((a) => a.enabled);
  const metrics = enabledActions.filter((a) => a.kind === "metric");
  const buttons = enabledActions.filter((a) => a.kind === "button");
  const selects = enabledActions.filter((a) => a.kind === "select");
  const dpads = enabledActions.filter((a) => a.kind === "dpad");
  const st = device.status || {};

  const runAction = async (code: string, value: unknown, label: string) => {
    setBusyKey(`${code}:${String(value)}`);
    try {
      const res = await api.executeAdvancedDeviceAction(device.id, code, value);
      if (res.ok === false) {
        onNotice?.(res.error || `No se pudo ejecutar "${label}".`);
        return;
      }
      if (res.device) {
        onDeviceUpdated(res.device);
      }
      onNotice?.(`${device.display_name || device.name}: ${label}`);
    } catch (err) {
      onNotice?.(err instanceof Error ? err.message : "Error ejecutando acción.");
    } finally {
      setBusyKey(null);
    }
  };

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      if (onRefreshAll) {
        await onRefreshAll();
      } else {
        const res = await api.listAdvancedDevices(true, false);
        const found = res.devices.find((d) => d.id === device.id);
        if (found) onDeviceUpdated(found);
      }
      onNotice?.(`Estado actualizado: ${device.display_name || device.name}`);
    } catch (err) {
      onNotice?.(err instanceof Error ? err.message : "No se pudo actualizar el estado.");
    } finally {
      setRefreshing(false);
    }
  };

  const formatMetricValue = (code: string, unit?: string) => {
    const raw = code === "status" && st.status_es ? st.status_es : st[code];
    if (raw === undefined || raw === null || raw === "") return "—";
    return `${String(raw)}${unit ? ` ${unit}` : ""}`;
  };

  const colCount =
    (buttons.length > 0 ? 1 : 0) + (selects.length > 0 ? 1 : 0) + (dpads.length > 0 ? 1 : 0);

  return (
    <div className="rounded-2xl border border-border bg-surface p-5">
      {/* Encabezado */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-accent/15 text-accent">
            <Cpu className="h-5 w-5" />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-base font-semibold text-text-primary">
                {device.display_name || device.name}
              </h3>
              <span className="rounded-full bg-canvas px-2.5 py-0.5 text-[11px] font-medium text-text-secondary">
                {device.category_label}
              </span>
              <span
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                  device.online === false
                    ? "bg-surface text-text-muted"
                    : "bg-active/20 text-active"
                }`}
              >
                {device.status_label}
              </span>
            </div>
            {metrics.length > 0 && (
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                {metrics.map((m) => (
                  <span
                    key={m.id}
                    className="rounded-lg border border-border bg-canvas/80 px-2.5 py-0.5 text-[11px] text-text-secondary"
                  >
                    {m.label}:{" "}
                    <strong className="text-text-primary">
                      {formatMetricValue(m.code, m.unit)}
                    </strong>
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>

        <button
          type="button"
          disabled={refreshing}
          onClick={handleRefresh}
          className="flex items-center gap-1.5 rounded-xl border border-border bg-canvas/80 px-3 py-2 text-xs font-medium text-text-secondary transition hover:border-accent/60 hover:text-text-primary disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
          <span>Actualizar estado</span>
        </button>
      </div>

      {/* Controles habilitados */}
      {colCount === 0 ? (
        <p className="mt-4 text-xs text-text-muted">
          Este dispositivo solo tiene métricas visibles o ninguna acción habilitada. Podés personalizarlo en Domótica → Otros dispositivos.
        </p>
      ) : (
        <div
          className={`mt-4 grid grid-cols-1 gap-4 ${
            colCount >= 3 ? "lg:grid-cols-3" : colCount === 2 ? "lg:grid-cols-2" : ""
          }`}
        >
          {buttons.length > 0 && (
            <div className="space-y-2.5">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-text-muted">
                Acciones rápidas
              </p>
              <div className="grid grid-cols-2 gap-2">
                {buttons.map((b, idx) => (
                  <button
                    key={b.id}
                    type="button"
                    disabled={busyKey !== null}
                    onClick={() =>
                      void runAction(b.code, b.value !== undefined ? b.value : true, b.label)
                    }
                    className={`rounded-xl px-3 py-2.5 text-xs font-semibold transition disabled:opacity-50 ${
                      idx === 0
                        ? "bg-active text-slate-950 hover:bg-emerald-400"
                        : "border border-border bg-canvas/80 text-text-primary hover:border-accent/60 hover:text-accent"
                    }`}
                  >
                    {b.label}
                  </button>
                ))}
              </div>
            </div>
          )}

          {selects.length > 0 && (
            <div className="space-y-2.5">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-text-muted">
                Selectores
              </p>
              <div className="space-y-2.5">
                {selects.map((s) => (
                  <div key={s.id}>
                    <label className="mb-1 block text-xs text-text-secondary">{s.label}</label>
                    <select
                      value={String(st[s.code] ?? "")}
                      disabled={busyKey !== null}
                      onChange={(e) =>
                        void runAction(
                          s.code,
                          e.target.value,
                          `${s.label}: ${VALUE_LABELS_ES[e.target.value] ?? e.target.value}`
                        )
                      }
                      className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary outline-none focus:border-accent disabled:opacity-50"
                    >
                      {(s.options || []).map((opt) => (
                        <option key={opt} value={opt}>
                          {VALUE_LABELS_ES[opt] ?? opt}
                        </option>
                      ))}
                    </select>
                  </div>
                ))}
              </div>
            </div>
          )}

          {dpads.map((dp) => {
            const dirs = dp.options || [];
            return (
              <div key={dp.id} className="space-y-2.5">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-text-muted">
                  {dp.label}
                </p>
                <div className="mx-auto grid max-w-[180px] grid-cols-3 gap-1.5">
                  <div />
                  {dirs.includes("forward") ? (
                    <button
                      type="button"
                      disabled={busyKey !== null}
                      onClick={() => void runAction(dp.code, "forward", "Avanzar")}
                      title="Avanzar"
                      className="flex h-11 items-center justify-center rounded-xl border border-border bg-canvas/80 text-text-secondary transition hover:border-accent/60 hover:text-text-primary disabled:opacity-50"
                    >
                      <ArrowUp className="h-4 w-4" />
                    </button>
                  ) : (
                    <div />
                  )}
                  <div />

                  {dirs.includes("turn_left") ? (
                    <button
                      type="button"
                      disabled={busyKey !== null}
                      onClick={() => void runAction(dp.code, "turn_left", "Izquierda")}
                      title="Izquierda"
                      className="flex h-11 items-center justify-center rounded-xl border border-border bg-canvas/80 text-text-secondary transition hover:border-accent/60 hover:text-text-primary disabled:opacity-50"
                    >
                      <ArrowLeft className="h-4 w-4" />
                    </button>
                  ) : (
                    <div />
                  )}
                  {dirs.includes("stop") ? (
                    <button
                      type="button"
                      disabled={busyKey !== null}
                      onClick={() => void runAction(dp.code, "stop", "Detener")}
                      title="Detener"
                      className="flex h-11 items-center justify-center rounded-xl bg-accent/20 text-accent transition hover:bg-accent/30 disabled:opacity-50"
                    >
                      <Square className="h-3.5 w-3.5 fill-current" />
                    </button>
                  ) : (
                    <div />
                  )}
                  {dirs.includes("turn_right") ? (
                    <button
                      type="button"
                      disabled={busyKey !== null}
                      onClick={() => void runAction(dp.code, "turn_right", "Derecha")}
                      title="Derecha"
                      className="flex h-11 items-center justify-center rounded-xl border border-border bg-canvas/80 text-text-secondary transition hover:border-accent/60 hover:text-text-primary disabled:opacity-50"
                    >
                      <ArrowRight className="h-4 w-4" />
                    </button>
                  ) : (
                    <div />
                  )}

                  <div />
                  {dirs.includes("backward") ? (
                    <button
                      type="button"
                      disabled={busyKey !== null}
                      onClick={() => void runAction(dp.code, "backward", "Retroceder")}
                      title="Retroceder"
                      className="flex h-11 items-center justify-center rounded-xl border border-border bg-canvas/80 text-text-secondary transition hover:border-accent/60 hover:text-text-primary disabled:opacity-50"
                    >
                      <ArrowDown className="h-4 w-4" />
                    </button>
                  ) : (
                    <div />
                  )}
                  <div />
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
