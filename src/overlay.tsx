import React, { useEffect, useRef, useState } from "react";
import ReactDOM from "react-dom/client";
import { AlertTriangle, Check, CheckCircle2, Mic, Sparkles, Volume2, X } from "lucide-react";
import { api, connectRealtimeSocket } from "./services/api";
import type { VoiceEngineState } from "./types/api";
import "./index.css";

interface OverlayPayload {
  state: VoiceEngineState | "response";
  transcript?: string;
  response?: string;
  speaking?: boolean;
  requires_confirmation?: boolean;
  confirmation_action?: string;
  terminal?: boolean;
  auto_hide_seconds?: number;
  overlay_test?: boolean;
}

const STATE_LABELS: Record<string, string> = {
  idle: "EN ESPERA",
  model_missing: "SIN MODELO",
  listening: "ESCUCHANDO",
  wake_detected: "TE ESCUCHO...",
  recording: "ESCUCHANDO ORDEN...",
  transcribing: "TRANSCRIBIENDO...",
  thinking: "PROCESANDO...",
  speaking: "HABLANDO...",
  response: "RESPUESTA",
  confirm_pending: "CONFIRMACIÓN",
  muted: "SILENCIADO",
  error: "AVISO",
};

const HIDDEN_STATES = new Set(["idle", "model_missing", "listening", "muted"]);

function VoiceOverlayApp() {
  const [data, setData] = useState<OverlayPayload>({
    state: "idle",
  });
  const hideTimerRef = useRef<number | null>(null);

  const hideSelf = async () => {
    if (hideTimerRef.current !== null) {
      window.clearTimeout(hideTimerRef.current);
      hideTimerRef.current = null;
    }
    if ("__TAURI_INTERNALS__" in window) {
      try {
        const { invoke } = await import("@tauri-apps/api/core");
        await invoke("set_voice_overlay", { visible: false });
      } catch {
        // ignore
      }
    }
  };

  useEffect(() => {
    const disconnect = connectRealtimeSocket(
      (event, payload) => {
        if (event !== "voice_state" || !payload || typeof payload !== "object") return;
        const p = payload as OverlayPayload;
        const nextState = p.state || "idle";

        if (hideTimerRef.current !== null) {
          window.clearTimeout(hideTimerRef.current);
          hideTimerRef.current = null;
        }

        // Nunca mostrar ni dejar pegado el overlay en estados pasivos
        if (HIDDEN_STATES.has(nextState) && !p.overlay_test) {
          void hideSelf();
          return;
        }

        setData({
          state: nextState,
          transcript: p.transcript,
          response: p.response,
          speaking: p.speaking ?? nextState === "speaking",
          requires_confirmation: Boolean(p.requires_confirmation),
          confirmation_action: p.confirmation_action,
          terminal: Boolean(p.terminal),
          auto_hide_seconds: p.auto_hide_seconds,
          overlay_test: Boolean(p.overlay_test),
        });

        // Auto-ocultado garantizado en estados terminales (cuando ya no está hablando)
        if ((nextState === "error" || nextState === "response" || p.terminal || p.overlay_test) && !p.speaking) {
          const secs = Math.max(2, Number(p.auto_hide_seconds ?? 6));
          hideTimerRef.current = window.setTimeout(() => {
            void hideSelf();
          }, secs * 1000);
        }
      },
      () => {}
    );
    return () => {
      if (hideTimerRef.current !== null) window.clearTimeout(hideTimerRef.current);
      disconnect();
    };
  }, []);

  const handleConfirm = async (confirmed: boolean) => {
    await api.confirmShutdown(confirmed);
    void hideSelf();
  };

  const isConfirm = data.state === "confirm_pending" || data.requires_confirmation;
  const isError = data.state === "error";
  const isResponse = data.state === "response";

  return (
    <div className="flex h-screen w-screen items-center justify-center bg-transparent p-4">
      <div className="relative w-full rounded-2xl border border-[#1E293B] bg-[#0F172A]/95 px-5 py-4 shadow-[0_12px_32px_rgba(0,0,0,0.55)] backdrop-blur-md">
        <button
          type="button"
          onClick={() => void hideSelf()}
          title="Ocultar"
          className="absolute right-3 top-3 rounded-lg p-1 text-slate-400 transition hover:bg-white/10 hover:text-slate-100"
        >
          <X className="h-4 w-4" />
        </button>

        <div className="flex items-center gap-3.5 pr-6">
          <div
            className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${
              isConfirm || isError
                ? "bg-amber-500/20 text-amber-400"
                : data.state === "speaking" || isResponse
                  ? "bg-[#10B981]/20 text-[#10B981]"
                  : "bg-[#0EA5E9]/20 text-[#0EA5E9]"
            }`}
          >
            {isConfirm || isError ? (
              <AlertTriangle className="h-5 w-5" />
            ) : isResponse ? (
              <CheckCircle2 className="h-5 w-5" />
            ) : data.state === "speaking" ? (
              <Volume2 className="h-5 w-5 animate-pulse" />
            ) : data.state === "thinking" || data.state === "transcribing" ? (
              <Sparkles className="h-5 w-5 animate-spin" />
            ) : (
              <Mic className="h-5 w-5 animate-pulse" />
            )}
          </div>

          <div className="min-w-0 flex-1">
            <p
              className={`text-xs font-semibold uppercase tracking-wider ${
                isConfirm || isError
                  ? "text-amber-400"
                  : isResponse || data.state === "speaking"
                    ? "text-[#10B981]"
                    : "text-[#0EA5E9]"
              }`}
            >
              Sitges Home · {STATE_LABELS[data.state] || data.state}
            </p>
            {data.transcript && (
              <p className="mt-0.5 truncate text-xs text-slate-400">
                &ldquo;{data.transcript}&rdquo;
              </p>
            )}
            {data.response && (
              <p className="mt-1 line-clamp-3 text-sm font-medium text-slate-100">
                {data.response}
              </p>
            )}
          </div>
        </div>

        {data.speaking && (
          <div className="mt-3 flex justify-end border-t border-[#1E293B] pt-2.5">
            <button
              type="button"
              onMouseDown={() => {
                void api.stopSpeaking("button");
              }}
              onClick={async () => {
                await api.stopSpeaking("button");
                void hideSelf();
              }}
              className="flex items-center gap-1.5 rounded-xl border border-rose-500/40 bg-rose-500/15 px-3.5 py-1.5 text-xs font-semibold text-rose-200 hover:bg-rose-500/25"
            >
              <X className="h-3.5 w-3.5" />
              <span>Callar / Detener</span>
            </button>
          </div>
        )}

        {isConfirm && (
          <div className="mt-3 flex justify-end gap-2 border-t border-[#1E293B] pt-3">
            <button
              type="button"
              onClick={() => handleConfirm(false)}
              className="flex items-center gap-1.5 rounded-xl border border-[#1E293B] bg-[#0B1220] px-3.5 py-1.5 text-xs font-medium text-slate-200 hover:border-slate-500"
            >
              <X className="h-3.5 w-3.5" />
              <span>Cancelar</span>
            </button>
            <button
              type="button"
              onClick={() => handleConfirm(true)}
              className="flex items-center gap-1.5 rounded-xl bg-rose-500 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-rose-400"
            >
              <Check className="h-3.5 w-3.5" />
              <span>Sí, apagar PC</span>
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

ReactDOM.createRoot(document.getElementById("overlay-root")!).render(
  <React.StrictMode>
    <VoiceOverlayApp />
  </React.StrictMode>
);
