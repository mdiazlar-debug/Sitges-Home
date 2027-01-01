import { Cpu, ExternalLink, Terminal, X } from "lucide-react";
import { api } from "../services/api";
import type { OllamaSuggestion } from "../types/api";

interface OllamaGuideModalProps {
  suggestion: OllamaSuggestion;
  onClose: () => void;
  onDismissSession: () => void;
  onNotice?: (message: string) => void;
}

export function OllamaGuideModal({
  suggestion,
  onClose,
  onDismissSession,
  onNotice,
}: OllamaGuideModalProps) {
  const handleOpen = async (url: string) => {
    try {
      const res = await api.openExternalUrl(url);
      if (!res.ok) {
        onNotice?.(`No se pudo abrir el navegador (${res.error || "error"}). Copiá esta URL: ${url}`);
      }
    } catch (err) {
      const reason = err instanceof Error ? err.message : "error de conexión";
      onNotice?.(`No se pudo abrir ${url} (${reason}).`);
    }
  };
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs">
      <div className="w-full max-w-lg rounded-2xl border border-border bg-surface p-6 shadow-2xl space-y-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent/15 text-accent">
              <Cpu className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-text-primary">
                Sin cupo en la nube · ¿Querés usar IA local (Ollama)?
              </h2>
              <p className="text-xs text-text-muted">
                Ollama corre 100% en tu PC, sin límites de cupo ni API Keys.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-text-muted hover:bg-canvas hover:text-text-primary"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="rounded-xl border border-border bg-canvas/70 p-4 text-xs space-y-2">
          <p className="text-text-secondary">
            Estado detectado:{" "}
            <strong className="text-amber-300">
              {suggestion.running
                ? "Ollama está ejecutándose, pero todavía no tiene modelos descargados."
                : "Ollama no está instalado o no está corriendo en " + suggestion.base_url + "."}
            </strong>
          </p>
          <p className="text-text-secondary">{suggestion.recommended_reason}</p>
        </div>

        <div className="space-y-2 text-xs text-text-secondary">
          <p className="font-semibold text-text-primary">Guía rápida (vos elegís si instalarlo):</p>
          <ol className="list-decimal space-y-1.5 pl-4">
            <li>
              Descargá e instalá Ollama desde su web oficial{" "}
              <button
                type="button"
                onClick={() => handleOpen(suggestion.download_url)}
                className="inline-flex items-center gap-1 font-semibold text-accent hover:underline"
              >
                ollama.com/download <ExternalLink className="h-3 w-3" />
              </button>
              .
            </li>
            <li>
              Abrí una terminal y descargá el modelo liviano recomendado:
              <div className="mt-1 flex items-center gap-2 rounded-lg border border-border bg-canvas px-3 py-2 font-mono text-[11px] text-active">
                <Terminal className="h-3.5 w-3.5 shrink-0 text-text-muted" />
                <code>{suggestion.install_command}</code>
              </div>
            </li>
            <li>
              Volvé a <strong>Voz e IAs → Proveedores de IA</strong>, activá <strong>Ollama (Local)</strong> y tocá <strong>Actualizar modelos</strong>.
            </li>
          </ol>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
          <button
            type="button"
            onClick={onDismissSession}
            className="text-xs text-text-muted hover:text-text-primary"
          >
            No volver a preguntar en esta sesión
          </button>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => handleOpen(suggestion.download_url)}
              className="flex items-center gap-1.5 rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
            >
              <span>Abrir Ollama</span>
              <ExternalLink className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-border bg-canvas px-3.5 py-2 text-xs text-text-secondary hover:text-text-primary"
            >
              Cerrar
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
