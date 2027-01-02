import { useCallback, useEffect, useRef, useState } from "react";
import {
  Copy,
  Download,
  ExternalLink,
  FileText,
  RefreshCw,
  Send,
  Share2,
  Trash2,
  Tv,
  Upload,
} from "lucide-react";
import { api } from "../services/api";
import type { ShareItem, ShareSettings } from "../types/api";

const DEVICE_NAME_KEY = "sitges_share_device_name";

function formatBytes(b: number): string {
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
  return `${(b / (1024 * 1024)).toFixed(2)} MB`;
}

function formatLocalTime(iso: string): string {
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

interface SharePageProps {
  shareVersion: number;
  onNotice: (message: string) => void;
}

export function SharePage({ shareVersion, onNotice }: SharePageProps) {
  const [deviceName, setDeviceName] = useState<string>(() => {
    try {
      return window.localStorage.getItem(DEVICE_NAME_KEY) || "Sitges PC";
    } catch {
      return "Sitges PC";
    }
  });
  const [targetName, setTargetName] = useState<string>("Todos");
  const [peers, setPeers] = useState<string[]>(["Todos"]);
  const [items, setItems] = useState<ShareItem[]>([]);
  const [settings, setSettings] = useState<ShareSettings>({ max_file_mb: 500, retention_hours: 24 });
  const [textDraft, setTextDraft] = useState("");
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const dragCounterRef = useRef(0);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const loadItems = useCallback(async () => {
    try {
      const res = await api.listShareItems(deviceName.trim() || "Sitges PC");
      setItems(res.items || []);
      setPeers(res.peers && res.peers.length > 0 ? res.peers : ["Todos"]);
      if (res.settings) setSettings(res.settings);
    } catch {
      // ignore
    }
  }, [deviceName]);

  useEffect(() => {
    void loadItems();
  }, [loadItems, shareVersion]);

  const handleSaveDeviceName = (next: string) => {
    setDeviceName(next);
    try {
      window.localStorage.setItem(DEVICE_NAME_KEY, next.trim() || "Sitges PC");
    } catch {
      // ignore
    }
  };

  const handleSendText = async () => {
    const clean = textDraft.trim();
    if (!clean) return;
    try {
      await api.createShareText(clean, deviceName.trim() || "Sitges PC", targetName);
      setTextDraft("");
      await loadItems();
      onNotice("Nota / enlace compartido en la red local.");
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo compartir el texto.");
    }
  };

  const handleUploadFiles = useCallback(
    async (files: FileList | File[] | null) => {
      if (!files || files.length === 0) return;
      const file = files[0];
      setUploadPct(0);
      try {
        await api.uploadShareFile(file, deviceName.trim() || "Sitges PC", targetName, setUploadPct);
        await loadItems();
        onNotice(`Archivo compartido: ${file.name}`);
      } catch (err) {
        onNotice(err instanceof Error ? err.message : "Error subiendo archivo.");
      } finally {
        setUploadPct(null);
        if (fileInputRef.current) fileInputRef.current.value = "";
      }
    },
    [deviceName, targetName, loadItems, onNotice]
  );

  // Evitar navegación accidental al soltar fuera del recuadro + soporte Ctrl+V (archivos/imágenes)
  useEffect(() => {
    const preventWindowDrop = (e: DragEvent) => {
      e.preventDefault();
    };
    const handleWindowPaste = (e: ClipboardEvent) => {
      const files = e.clipboardData?.files;
      if (files && files.length > 0) {
        e.preventDefault();
        void handleUploadFiles(files);
      }
    };
    window.addEventListener("dragover", preventWindowDrop);
    window.addEventListener("drop", preventWindowDrop);
    window.addEventListener("paste", handleWindowPaste);
    return () => {
      window.removeEventListener("dragover", preventWindowDrop);
      window.removeEventListener("drop", preventWindowDrop);
      window.removeEventListener("paste", handleWindowPaste);
    };
  }, [handleUploadFiles]);

  const handleCopy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      onNotice("Copiado al portapapeles.");
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      document.execCommand("copy");
      ta.remove();
      onNotice("Copiado al portapapeles.");
    }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-5 pb-8">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-text-primary">
            <Share2 className="h-6 w-6 text-accent" />
            <span>Compartir (LAN Drop)</span>
          </h1>
          <p className="mt-1 text-sm text-text-secondary">
            Enviá notas, enlaces, fotos, videos y archivos entre esta PC, tu celular y otros equipos en tu red local. Los archivos compartidos no se incluyen en respaldos de Drive.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={settings.retention_hours}
            onChange={async (e) => {
              const hours = Number(e.target.value);
              const res = await api.updateShareSettings({ retention_hours: hours });
              setSettings(res.settings);
              onNotice("Retención automática actualizada.");
            }}
            title="Limpieza automática"
            className="rounded-xl border border-border bg-surface px-3 py-2 text-xs text-text-secondary outline-none focus:border-accent"
          >
            <option value={24}>Vence en 24 h</option>
            <option value={168}>Vence en 7 días</option>
            <option value={0}>No vencer automáticamente</option>
          </select>

          <button
            type="button"
            onClick={() => void loadItems()}
            className="rounded-xl border border-border bg-surface p-2 text-text-secondary hover:border-accent hover:text-text-primary"
            title="Actualizar"
          >
            <RefreshCw className="h-4 w-4" />
          </button>

          <button
            type="button"
            onClick={async () => {
              await api.clearShareItems();
              await loadItems();
              onNotice("Compartidos vaciados.");
            }}
            className="flex items-center gap-1.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs font-medium text-rose-300 hover:bg-rose-500/20"
          >
            <Trash2 className="h-3.5 w-3.5" />
            <span>Vaciar compartidos</span>
          </button>
        </div>
      </div>

      {/* Identidad del dispositivo + destinatario (experiencia tipo AirDrop) */}
      <section className="rounded-2xl border border-border bg-surface p-5 space-y-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-medium text-text-secondary">
              Nombre de este equipo
            </label>
            <input
              type="text"
              value={deviceName}
              onChange={(e) => handleSaveDeviceName(e.target.value)}
              onBlur={() => void loadItems()}
              placeholder="Ej. Sitges Sala, PC Dev"
              className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary outline-none focus:border-accent"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-text-secondary">
              Enviar para
            </label>
            <select
              value={targetName}
              onChange={(e) => setTargetName(e.target.value)}
              className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary outline-none focus:border-accent"
            >
              {peers.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Enviar texto / enlace */}
        <div className="flex gap-2">
          <input
            type="text"
            value={textDraft}
            onChange={(e) => setTextDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void handleSendText();
            }}
            placeholder="Pegá una nota, texto o enlace (https://...) para compartir..."
            className="flex-1 rounded-xl border border-border bg-canvas px-3.5 py-2.5 text-sm text-text-primary outline-none focus:border-accent"
          />
          <button
            type="button"
            onClick={() => void handleSendText()}
            className="flex items-center gap-1.5 rounded-xl bg-accent px-4 py-2.5 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
          >
            <Send className="h-4 w-4" />
            <span>Enviar</span>
          </button>
        </div>

        {/* Dropzone de archivos */}
        <div
          onDragEnter={(e) => {
            e.preventDefault();
            e.stopPropagation();
            dragCounterRef.current += 1;
            setDragOver(true);
          }}
          onDragOver={(e) => {
            e.preventDefault();
            e.stopPropagation();
            if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
          }}
          onDragLeave={(e) => {
            e.preventDefault();
            e.stopPropagation();
            dragCounterRef.current = Math.max(0, dragCounterRef.current - 1);
            if (dragCounterRef.current === 0) setDragOver(false);
          }}
          onDrop={(e) => {
            e.preventDefault();
            e.stopPropagation();
            dragCounterRef.current = 0;
            setDragOver(false);
            if (e.dataTransfer?.files && e.dataTransfer.files.length > 0) {
              void handleUploadFiles(e.dataTransfer.files);
            }
          }}
          onClick={() => fileInputRef.current?.click()}
          className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-7 text-center transition ${
            dragOver
              ? "border-accent bg-accent/15 ring-2 ring-accent/30"
              : "border-border bg-canvas/50 hover:border-accent/60"
          }`}
        >
          <input
            ref={fileInputRef}
            type="file"
            className="hidden"
            onChange={(e) => void handleUploadFiles(e.target.files)}
          />
          <Upload className="pointer-events-none h-6 w-6 text-accent" />
          <p className="pointer-events-none mt-2 text-sm font-medium text-text-primary">
            {dragOver
              ? "Soltá el archivo para compartirlo"
              : "Arrastrá y soltá una foto, video o archivo aquí, hacé clic o pegá con Ctrl+V"}
          </p>
          <p className="pointer-events-none mt-1 text-xs text-text-muted">
            Transferencia en streaming por red local (máx. {settings.max_file_mb} MB por archivo)
          </p>
          {uploadPct !== null && (
            <div className="pointer-events-none mt-3 w-full max-w-sm space-y-1">
              <div className="h-2 w-full overflow-hidden rounded-full bg-surface">
                <div
                  className="h-full bg-active transition-all"
                  style={{ width: `${uploadPct}%` }}
                />
              </div>
              <p className="text-xs font-medium text-active">Subiendo… {uploadPct}%</p>
            </div>
          )}
        </div>
      </section>

      {/* Lista de elementos compartidos */}
      <section className="space-y-3">
        <p className="text-xs font-semibold uppercase tracking-wider text-text-muted">
          Elementos compartidos ({items.length})
        </p>

        {items.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-border bg-surface/50 px-6 py-10 text-center text-sm text-text-muted">
            Todavía no hay archivos ni notas compartidas. Enviá algo desde aquí o desde la pestaña <strong>Compartir</strong> del Remoto móvil.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {items.map((it) => {
              const isForMe =
                it.target_name !== "Todos" &&
                it.target_name.toLowerCase() === (deviceName.trim() || "Sitges PC").toLowerCase();
              const inlineUrl = api.getShareFileUrl(it.id, true);
              const downloadUrl = api.getShareFileUrl(it.id, false);

              return (
                <div
                  key={it.id}
                  className={`flex flex-col justify-between gap-3 rounded-2xl border bg-surface p-4 ${
                    isForMe ? "border-active/70 ring-1 ring-active/30" : "border-border"
                  }`}
                >
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span
                        className={`rounded-md px-2 py-0.5 font-semibold ${
                          isForMe
                            ? "bg-active/20 text-active"
                            : "bg-canvas text-text-secondary"
                        }`}
                      >
                        {it.sender_name} → {it.target_name}
                      </span>
                      <span className="text-[11px] text-text-muted">
                        {formatLocalTime(it.created_at)}
                      </span>
                    </div>

                    {it.kind === "text" ? (
                      <div className="flex items-start gap-2 rounded-xl bg-canvas/70 p-3 text-xs text-text-primary">
                        <FileText className="mt-0.5 h-4 w-4 shrink-0 text-accent" />
                        <p className="whitespace-pre-wrap break-words">{it.text_content}</p>
                      </div>
                    ) : (
                      <div className="space-y-2">
                        <p className="break-all text-sm font-semibold text-text-primary">
                          {it.original_name}{" "}
                          <span className="text-xs font-normal text-text-muted">
                            ({formatBytes(it.size_bytes)})
                          </span>
                        </p>
                        {it.preview_kind === "image" && (
                          <img
                            src={inlineUrl}
                            alt={it.original_name}
                            className="max-h-56 w-full rounded-xl bg-canvas object-contain"
                          />
                        )}
                        {it.preview_kind === "video" && (
                          <video
                            src={inlineUrl}
                            controls
                            preload="metadata"
                            className="max-h-56 w-full rounded-xl bg-black"
                          />
                        )}
                      </div>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-2 border-t border-border/60 pt-3">
                    {it.kind === "text" ? (
                      <>
                        <button
                          type="button"
                          onClick={() => void handleCopy(it.text_content)}
                          className="flex items-center gap-1.5 rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs font-medium text-text-primary hover:border-accent"
                        >
                          <Copy className="h-3.5 w-3.5 text-accent" />
                          <span>Copiar</span>
                        </button>
                        {it.detected_url && (
                          <button
                            type="button"
                            onClick={async () => {
                              await api.openExternalUrl(it.detected_url!);
                            }}
                            className="flex items-center gap-1.5 rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs font-medium text-text-secondary hover:border-accent hover:text-text-primary"
                          >
                            <ExternalLink className="h-3.5 w-3.5" />
                            <span>Abrir enlace</span>
                          </button>
                        )}
                      </>
                    ) : (
                      <a
                        href={downloadUrl}
                        download={it.original_name}
                        className="flex items-center gap-1.5 rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs font-medium text-text-primary hover:border-accent"
                      >
                        <Download className="h-3.5 w-3.5 text-accent" />
                        <span>Descargar</span>
                      </a>
                    )}

                    {it.can_open_tv && (
                      <button
                        type="button"
                        onClick={async () => {
                          try {
                            await api.openShareItemOnTv(it.id);
                            onNotice("Abriendo en la pantalla TV...");
                          } catch (err) {
                            onNotice(err instanceof Error ? err.message : "No se pudo abrir en TV.");
                          }
                        }}
                        className="flex items-center gap-1.5 rounded-xl border border-accent/40 bg-accent/15 px-3 py-1.5 text-xs font-semibold text-accent hover:bg-accent/25"
                      >
                        <Tv className="h-3.5 w-3.5" />
                        <span>Abrir en TV</span>
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={async () => {
                        await api.deleteShareItem(it.id);
                        await loadItems();
                      }}
                      className="ml-auto rounded-xl p-1.5 text-text-muted hover:bg-rose-500/10 hover:text-rose-400"
                      title="Eliminar"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
