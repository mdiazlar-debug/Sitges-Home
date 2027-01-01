import { useCallback, useEffect, useState } from "react";
import {
  Copy,
  KeyRound,
  LogOut,
  Power,
  RefreshCw,
  ShieldAlert,
  Smartphone,
  Trash2,
  Wifi,
} from "lucide-react";
import { api } from "../services/api";
import type { RemoteStatus } from "../types/api";

interface MobileRemotePageProps {
  onNotice: (message: string) => void;
}

function formatCountdown(secs: number): string {
  const safe = Math.max(0, Math.floor(secs));
  const m = Math.floor(safe / 60);
  const s = safe % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export function MobileRemotePage({ onNotice }: MobileRemotePageProps) {
  const [status, setStatus] = useState<RemoteStatus | null>(null);
  const [portDraft, setPortDraft] = useState("8766");
  const [busy, setBusy] = useState(false);

  const loadStatus = useCallback(async () => {
    try {
      const st = await api.getRemoteStatus();
      setStatus(st);
      setPortDraft(String(st.port));
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    loadStatus();
    const iv = window.setInterval(() => {
      void api.getRemoteStatus().then(setStatus).catch(() => {});
    }, 5000);
    return () => window.clearInterval(iv);
  }, [loadStatus]);

  const handleToggle = async () => {
    if (!status) return;
    setBusy(true);
    try {
      if (status.enabled) {
        const next = await api.stopRemote();
        setStatus(next);
        onNotice("Remoto móvil LAN desactivado.");
      } else {
        const portNum = Math.max(1024, Math.min(65535, Number(portDraft) || 8766));
        const next = await api.startRemote(portNum, status.selected_ip);
        setStatus(next);
        onNotice(
          next.enabled
            ? `Remoto móvil activo en ${next.remote_url}`
            : "No se pudo iniciar el servidor remoto en ese puerto."
        );
      }
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error cambiando estado del remoto móvil.");
    } finally {
      setBusy(false);
    }
  };

  const handleCopyUrl = async () => {
    if (!status?.remote_url) return;
    try {
      await navigator.clipboard.writeText(status.remote_url);
      onNotice("URL copiada al portapapeles.");
    } catch {
      onNotice(`URL del remoto: ${status.remote_url}`);
    }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-5 pb-8">
      <div>
        <h1 className="text-2xl font-bold text-text-primary">Remoto móvil LAN</h1>
        <p className="mt-1 text-sm text-text-secondary">
          Controlá tu TV, luces, escenas y apps desde el navegador del celular en tu red Wi-Fi local, con emparejamiento por QR y PIN temporal.
        </p>
      </div>

      {/* Activación y configuración de red */}
      <section className="rounded-2xl border border-border bg-surface p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div
              className={`flex h-11 w-11 items-center justify-center rounded-xl ${
                status?.enabled ? "bg-active/15 text-active" : "bg-canvas text-text-muted"
              }`}
            >
              <Smartphone className="h-5 w-5" />
            </div>
            <div>
              <p className="text-base font-semibold text-text-primary">
                Habilitar remoto móvil en red local (LAN)
              </p>
              <p className="text-xs text-text-muted">
                Corre en un puerto aislado solo mientras esté activo. La API principal de Sitges Home sigue cerrada en <code>127.0.0.1</code>.
              </p>
            </div>
          </div>

          <button
            type="button"
            disabled={busy || !status}
            onClick={handleToggle}
            className={`flex items-center gap-2 rounded-xl px-5 py-2.5 text-xs font-semibold transition disabled:opacity-50 ${
              status?.enabled
                ? "bg-rose-500/20 text-rose-300 ring-1 ring-rose-500/40 hover:bg-rose-500/30"
                : "bg-active text-slate-950 hover:brightness-110"
            }`}
          >
            <Power className="h-4 w-4" />
            <span>{status?.enabled ? "Desactivar remoto" : "Activar remoto LAN"}</span>
          </button>
        </div>

        <div className="grid grid-cols-1 gap-3 border-t border-border pt-4 sm:grid-cols-3">
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs font-medium text-text-secondary">
              IP local de esta PC (Wi-Fi / Ethernet)
            </label>
            <select
              value={status?.selected_ip || ""}
              onChange={async (e) => {
                const st = await api.setRemoteIp(e.target.value);
                setStatus(st);
              }}
              className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary"
            >
              {(status?.available_ips || []).length === 0 && (
                <option value="127.0.0.1">Sin IP LAN detectada</option>
              )}
              {(status?.available_ips || []).map((ip) => (
                <option key={ip} value={ip}>
                  {ip}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-text-secondary">
              Puerto dedicado
            </label>
            <input
              type="number"
              min={1024}
              max={65535}
              disabled={Boolean(status?.enabled)}
              value={portDraft}
              onChange={(e) => setPortDraft(e.target.value)}
              className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary disabled:opacity-50"
            />
          </div>
        </div>

        <div className="flex items-start gap-2 rounded-xl border border-amber-500/25 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-200/90">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <span>
            {status?.firewall_note ||
              "Si Windows Firewall pregunta la primera vez, marcá solo Red privada. Nunca abras este puerto en el router hacia internet."}
          </span>
        </div>
      </section>

      {/* QR + PIN temporal cuando está activo */}
      {status?.enabled && (
        <section className="grid grid-cols-1 gap-5 rounded-2xl border border-border bg-surface p-6 md:grid-cols-2">
          <div className="flex flex-col items-center justify-center rounded-2xl border border-border bg-white p-5">
            {status.qr_svg ? (
              <div
                className="h-52 w-52 [&>svg]:h-full [&>svg]:w-full"
                dangerouslySetInnerHTML={{ __html: status.qr_svg }}
              />
            ) : (
              <p className="text-xs text-slate-600">Generando QR...</p>
            )}
          </div>

          <div className="flex flex-col justify-between space-y-4">
            <div className="space-y-3">
              <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-active">
                <Wifi className="h-4 w-4" />
                <span>Escaneá con la cámara del celular</span>
              </div>

              <div>
                <p className="mb-1 text-xs text-text-muted">Dirección en red local:</p>
                <div className="flex items-center gap-2">
                  <code className="flex-1 truncate rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-accent">
                    {status.remote_url}
                  </code>
                  <button
                    type="button"
                    onClick={handleCopyUrl}
                    className="flex items-center gap-1 rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-secondary hover:border-accent hover:text-text-primary"
                  >
                    <Copy className="h-3.5 w-3.5" />
                    <span>Copiar</span>
                  </button>
                </div>
              </div>

              <div className="rounded-xl border border-border bg-canvas/70 p-4">
                <div className="flex items-center justify-between">
                  <span className="flex items-center gap-1.5 text-xs text-text-muted">
                    <KeyRound className="h-3.5 w-3.5 text-accent" />
                    <span>PIN temporal de emparejamiento</span>
                  </span>
                  <span className="text-[11px] text-amber-300 tabular-nums">
                    Vence en {formatCountdown(status.pin_remaining_seconds)}
                  </span>
                </div>
                <div className="mt-2 flex items-center justify-between gap-3">
                  <span className="font-mono text-3xl font-bold tracking-[0.25em] text-text-primary">
                    {status.pin || "------"}
                  </span>
                  <button
                    type="button"
                    onClick={async () => {
                      const next = await api.regenerateRemotePin();
                      setStatus(next);
                      onNotice("PIN regenerado.");
                    }}
                    className="flex items-center gap-1.5 rounded-xl border border-border bg-surface px-3 py-2 text-xs font-medium text-accent hover:border-accent"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    <span>Regenerar PIN</span>
                  </button>
                </div>
              </div>
            </div>

            <p className="text-[11px] text-text-muted">
              Tras 5 intentos fallidos de PIN se bloquea la IP por 5 minutos. Los tokens de sesión se guardan como hash SHA-256.
            </p>
          </div>
        </section>
      )}

      {/* Dispositivos vinculados */}
      <section className="rounded-2xl border border-border bg-surface p-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-text-primary">
              Dispositivos vinculados ({status?.sessions.length ?? 0})
            </h2>
            <p className="text-xs text-text-muted">
              Podés revocar cualquier celular en cualquier momento.
            </p>
          </div>
          {(status?.sessions.length ?? 0) > 0 && (
            <button
              type="button"
              onClick={async () => {
                const res = await api.revokeAllRemoteSessions();
                setStatus(res.status);
                onNotice(`Se cerraron ${res.revoked_count} sesión(es).`);
              }}
              className="flex items-center gap-1.5 rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-300 hover:bg-rose-500/20"
            >
              <LogOut className="h-3.5 w-3.5" />
              <span>Cerrar todas las sesiones</span>
            </button>
          )}
        </div>

        {(status?.sessions.length ?? 0) === 0 ? (
          <div className="rounded-xl border border-dashed border-border bg-canvas/40 p-6 text-center text-xs text-text-muted">
            Todavía no hay celulares vinculados. Activá el remoto LAN y escaneá el código QR.
          </div>
        ) : (
          <div className="space-y-2.5">
            {status!.sessions.map((s) => (
              <div
                key={s.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-4 py-3"
              >
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-text-primary">{s.device_name}</p>
                  <p className="truncate text-xs text-text-muted">
                    IP: {s.client_ip} · Último uso: {s.last_seen_at}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={async () => {
                    const res = await api.revokeRemoteSession(s.id);
                    setStatus(res.status);
                    onNotice(`Dispositivo "${s.device_name}" revocado.`);
                  }}
                  className="flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs text-rose-300 hover:border-rose-500/50"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  <span>Revocar</span>
                </button>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
