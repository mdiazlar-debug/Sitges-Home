import { useState } from "react";
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Battery,
  Bot,
  Home,
  Pause,
  Play,
  RefreshCw,
  Search,
  Square,
} from "lucide-react";
import { api } from "../services/api";
import type { VacuumDevice } from "../types/api";

const MODE_LABELS_ES: Record<string, string> = {
  standby: "En espera",
  random: "Aleatorio",
  smart: "Automático",
  wall_follow: "Bordes",
  spiral: "Espiral",
  chargego: "Volver a base",
  mop: "Trapeo",
  spot: "Puntual",
};

interface VacuumControlPanelProps {
  vacuums: VacuumDevice[];
  onVacuumsChange: (next: VacuumDevice[]) => void;
  onNotice?: (message: string) => void;
}

export function VacuumControlPanel({
  vacuums,
  onVacuumsChange,
  onNotice,
}: VacuumControlPanelProps) {
  const [selectedId, setSelectedId] = useState<string>(vacuums[0]?.id ?? "");
  const [busyCode, setBusyCode] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  if (!vacuums.length) {
    return null;
  }

  const active = vacuums.find((v) => v.id === selectedId) ?? vacuums[0];
  const caps = active.capabilities;
  const currentMode = String(active.status?.mode ?? "");
  const currentSuction = String(active.status?.suction ?? "");
  const currentWater = String(active.status?.cistern ?? "");
  const hasDirections = caps.directions.length > 0;

  const sendCmd = async (code: string, value: unknown, successLabel: string) => {
    setBusyCode(`${code}:${String(value)}`);
    try {
      const res = await api.sendVacuumCommand(active.id, code, value);
      if (res.ok === false) {
        onNotice?.(res.error || `No se pudo enviar '${code}' a ${active.name}.`);
        return;
      }
      if (res.vacuum) {
        onVacuumsChange(vacuums.map((v) => (v.id === res.vacuum!.id ? res.vacuum! : v)));
      }
      onNotice?.(`${active.name}: ${successLabel}`);
    } catch (err) {
      onNotice?.(err instanceof Error ? err.message : "Error enviando comando a la aspiradora.");
    } finally {
      setBusyCode(null);
    }
  };

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      const res = await api.listVacuums(true);
      onVacuumsChange(res.vacuums);
      onNotice?.("Estado de la aspiradora actualizado.");
    } catch (err) {
      onNotice?.(err instanceof Error ? err.message : "No se pudo actualizar la aspiradora.");
    } finally {
      setRefreshing(false);
    }
  };

  const statusColorClass =
    active.online === false
      ? "bg-surface text-text-muted"
      : active.status_code === "smart_clean" ||
          active.status_code === "wall_clean" ||
          active.status_code === "spot_clean" ||
          active.status_code === "mop_clean"
        ? "bg-active/20 text-active"
        : active.status_code === "charging" || active.status_code === "charge_done"
          ? "bg-accent/20 text-accent"
          : active.status_code === "goto_charge"
            ? "bg-amber-500/20 text-amber-300"
            : "bg-canvas text-text-secondary";

  return (
    <div className="rounded-2xl border border-border bg-surface p-5">
      {/* Encabezado: nombre, estado en español, batería y botón actualizar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-accent/15 text-accent">
            <Bot className="h-5 w-5" />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              {vacuums.length > 1 ? (
                <select
                  value={active.id}
                  onChange={(e) => setSelectedId(e.target.value)}
                  className="rounded-lg border border-border bg-canvas px-2.5 py-1 text-sm font-semibold text-text-primary outline-none focus:border-accent"
                >
                  {vacuums.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.name}
                    </option>
                  ))}
                </select>
              ) : (
                <h3 className="text-base font-semibold text-text-primary">{active.name}</h3>
              )}
              <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${statusColorClass}`}>
                {active.status_label}
              </span>
              {active.battery !== null && active.battery !== undefined && (
                <span className="flex items-center gap-1 rounded-full border border-border bg-canvas/80 px-2.5 py-0.5 text-[11px] font-medium text-text-secondary">
                  <Battery className="h-3.5 w-3.5 text-active" />
                  <span>{active.battery}%</span>
                </span>
              )}
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-3 text-xs text-text-muted">
              {active.clean_time !== null && active.clean_time !== undefined && (
                <span>Tiempo: {active.clean_time} min</span>
              )}
              {active.clean_area !== null && active.clean_area !== undefined && (
                <span>Área: {active.clean_area} m²</span>
              )}
              {active.edge_brush !== null && active.edge_brush !== undefined && (
                <span>Cepillo: {active.edge_brush}%</span>
              )}
              {active.filter_life !== null && active.filter_life !== undefined && (
                <span>Filtro: {active.filter_life}%</span>
              )}
            </div>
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

      {/* Cuerpo: botones principales + selectores + D-pad manual opcional */}
      <div className={`mt-4 grid grid-cols-1 gap-4 ${hasDirections ? "lg:grid-cols-3" : "lg:grid-cols-2"}`}>
        {/* Botones principales */}
        <div className="space-y-2.5">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-text-muted">
            Acciones principales
          </p>
          <div className="grid grid-cols-2 gap-2">
            {caps.can_start && (
              <button
                type="button"
                disabled={busyCode !== null}
                onClick={() => void sendCmd("power_go", true, "iniciando limpieza.")}
                className="flex items-center justify-center gap-2 rounded-xl bg-active px-3 py-2.5 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-50"
              >
                <Play className="h-4 w-4 fill-current" />
                <span>Limpiar</span>
              </button>
            )}
            {caps.can_pause && caps.pause_command && (
              <button
                type="button"
                disabled={busyCode !== null}
                onClick={() =>
                  void sendCmd(
                    caps.pause_command!.code,
                    caps.pause_command!.value,
                    "pausada."
                  )
                }
                className="flex items-center justify-center gap-2 rounded-xl border border-border bg-canvas/80 px-3 py-2.5 text-xs font-semibold text-text-primary transition hover:border-accent/60 disabled:opacity-50"
              >
                <Pause className="h-4 w-4" />
                <span>Pausar</span>
              </button>
            )}
            {caps.can_charge && caps.charge_command && (
              <button
                type="button"
                disabled={busyCode !== null}
                onClick={() =>
                  void sendCmd(
                    caps.charge_command!.code,
                    caps.charge_command!.value,
                    "volviendo a la base."
                  )
                }
                className="flex items-center justify-center gap-2 rounded-xl bg-accent px-3 py-2.5 text-xs font-semibold text-slate-950 transition hover:bg-accent-hover disabled:opacity-50"
              >
                <Home className="h-4 w-4" />
                <span>Volver a base</span>
              </button>
            )}
            {caps.can_seek && (
              <button
                type="button"
                disabled={busyCode !== null}
                onClick={() => void sendCmd("seek", true, "emitiendo sonido para ubicarla.")}
                className="flex items-center justify-center gap-2 rounded-xl border border-border bg-canvas/80 px-3 py-2.5 text-xs font-semibold text-text-secondary transition hover:border-accent/60 hover:text-text-primary disabled:opacity-50"
              >
                <Search className="h-4 w-4" />
                <span>Buscar</span>
              </button>
            )}
          </div>
        </div>

        {/* Selectores dinámicos (Modo / Succión / Agua — solo si el modelo los soporta) */}
        {(caps.modes.length > 0 || caps.suction_levels.length > 0 || caps.water_levels.length > 0) && (
          <div className="space-y-2.5">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-text-muted">
              Ajustes de limpieza
            </p>
            <div className="space-y-2.5">
              {caps.modes.length > 0 && (
                <div>
                  <label className="mb-1 block text-xs text-text-secondary">Modo</label>
                  <select
                    value={currentMode}
                    disabled={busyCode !== null}
                    onChange={(e) =>
                      void sendCmd(
                        "mode",
                        e.target.value,
                        `modo cambiado a ${MODE_LABELS_ES[e.target.value] ?? e.target.value}.`
                      )
                    }
                    className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary outline-none focus:border-accent disabled:opacity-50"
                  >
                    {caps.modes.map((m) => (
                      <option key={m} value={m}>
                        {MODE_LABELS_ES[m] ?? m}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {caps.suction_levels.length > 0 && (
                <div>
                  <label className="mb-1 block text-xs text-text-secondary">Succión</label>
                  <select
                    value={currentSuction}
                    disabled={busyCode !== null}
                    onChange={(e) => void sendCmd("suction", e.target.value, `succión: ${e.target.value}.`)}
                    className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary outline-none focus:border-accent disabled:opacity-50"
                  >
                    {caps.suction_levels.map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {caps.water_levels.length > 0 && (
                <div>
                  <label className="mb-1 block text-xs text-text-secondary">Nivel de agua</label>
                  <select
                    value={currentWater}
                    disabled={busyCode !== null}
                    onChange={(e) => void sendCmd("cistern", e.target.value, `agua: ${e.target.value}.`)}
                    className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary outline-none focus:border-accent disabled:opacity-50"
                  >
                    {caps.water_levels.map((w) => (
                      <option key={w} value={w}>
                        {w}
                      </option>
                    ))}
                  </select>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Control direccional manual (solo si direction_control está soportado) */}
        {hasDirections && (
          <div className="space-y-2.5">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-text-muted">
              Dirección manual
            </p>
            <div className="mx-auto grid max-w-[180px] grid-cols-3 gap-1.5">
              <div />
              {caps.directions.includes("forward") ? (
                <button
                  type="button"
                  disabled={busyCode !== null}
                  onClick={() => void sendCmd("direction_control", "forward", "avanzando.")}
                  title="Avanzar"
                  className="flex h-11 items-center justify-center rounded-xl border border-border bg-canvas/80 text-text-secondary transition hover:border-accent/60 hover:text-text-primary disabled:opacity-50"
                >
                  <ArrowUp className="h-4 w-4" />
                </button>
              ) : (
                <div />
              )}
              <div />

              {caps.directions.includes("turn_left") ? (
                <button
                  type="button"
                  disabled={busyCode !== null}
                  onClick={() => void sendCmd("direction_control", "turn_left", "girando izquierda.")}
                  title="Izquierda"
                  className="flex h-11 items-center justify-center rounded-xl border border-border bg-canvas/80 text-text-secondary transition hover:border-accent/60 hover:text-text-primary disabled:opacity-50"
                >
                  <ArrowLeft className="h-4 w-4" />
                </button>
              ) : (
                <div />
              )}
              {caps.directions.includes("stop") ? (
                <button
                  type="button"
                  disabled={busyCode !== null}
                  onClick={() => void sendCmd("direction_control", "stop", "detenida.")}
                  title="Detener"
                  className="flex h-11 items-center justify-center rounded-xl bg-accent/20 text-accent transition hover:bg-accent/30 disabled:opacity-50"
                >
                  <Square className="h-3.5 w-3.5 fill-current" />
                </button>
              ) : (
                <div />
              )}
              {caps.directions.includes("turn_right") ? (
                <button
                  type="button"
                  disabled={busyCode !== null}
                  onClick={() => void sendCmd("direction_control", "turn_right", "girando derecha.")}
                  title="Derecha"
                  className="flex h-11 items-center justify-center rounded-xl border border-border bg-canvas/80 text-text-secondary transition hover:border-accent/60 hover:text-text-primary disabled:opacity-50"
                >
                  <ArrowRight className="h-4 w-4" />
                </button>
              ) : (
                <div />
              )}

              <div />
              {caps.directions.includes("backward") ? (
                <button
                  type="button"
                  disabled={busyCode !== null}
                  onClick={() => void sendCmd("direction_control", "backward", "retrocediendo.")}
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
        )}
      </div>
    </div>
  );
}
