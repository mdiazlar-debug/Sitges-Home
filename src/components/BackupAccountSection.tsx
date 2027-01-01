import { useCallback, useEffect, useRef, useState } from "react";
import {
  Cloud,
  CloudUpload,
  Download,
  HardDrive,
  Lock,
  LogOut,
  RefreshCw,
  ShieldAlert,
  Trash2,
  Upload,
} from "lucide-react";
import { BRANDING } from "../config/branding";
import { ToggleSwitch } from "./ToggleSwitch";
import { api } from "../services/api";
import type { DriveBackupFile, GoogleAuthStatus } from "../types/api";

interface BackupAccountSectionProps {
  onNotice: (message: string) => void;
  onRefreshGlobal: () => Promise<void>;
}

function formatBytes(b: number): string {
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
  return `${(b / (1024 * 1024)).toFixed(2)} MB`;
}

function formatLocalDateTime(iso?: string | null): string {
  if (!iso) return "ninguno";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("es-AR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function BackupAccountSection({ onNotice, onRefreshGlobal }: BackupAccountSectionProps) {
  // Local .sitgesbackup export
  const [expPass, setExpPass] = useState("");
  const [expConfirm, setExpConfirm] = useState("");
  const [expIncludeSecrets, setExpIncludeSecrets] = useState(false);
  const [expBusy, setExpBusy] = useState(false);

  // Local .sitgesbackup import
  const [impPass, setImpPass] = useState("");
  const [impFile, setImpFile] = useState<File | null>(null);
  const [impBusy, setImpBusy] = useState(false);
  const importInputRef = useRef<HTMLInputElement | null>(null);

  // Google OAuth / Drive
  const [googleStatus, setGoogleStatus] = useState<GoogleAuthStatus | null>(null);
  const [driveFiles, setDriveFiles] = useState<DriveBackupFile[]>([]);
  const [drivePass, setDrivePass] = useState("");
  const [driveIncludeSecrets, setDriveIncludeSecrets] = useState(false);
  const [driveBusy, setDriveBusy] = useState(false);
  const clientJsonRef = useRef<HTMLInputElement | null>(null);

  const loadGoogle = useCallback(async () => {
    try {
      const st = await api.getGoogleAuthStatus();
      setGoogleStatus(st);
      if (st.authenticated) {
        const list = await api.listDriveBackups();
        setDriveFiles(list.files || []);
      } else {
        setDriveFiles([]);
      }
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    loadGoogle();
  }, [loadGoogle]);

  const handleExportLocal = async () => {
    if (expPass.length < 8) {
      onNotice("La contraseña de respaldo debe tener al menos 8 caracteres.");
      return;
    }
    if (expPass !== expConfirm) {
      onNotice("Las contraseñas no coinciden.");
      return;
    }
    setExpBusy(true);
    try {
      const { blob, filename } = await api.exportBackup(expPass, expIncludeSecrets);

      if ("__TAURI_INTERNALS__" in window) {
        const { invoke } = await import("@tauri-apps/api/core");
        const bytes = Array.from(new Uint8Array(await blob.arrayBuffer()));
        const result = await invoke<{ saved: boolean; cancelled: boolean; path?: string }>(
          "save_backup_dialog",
          { defaultName: filename, data: bytes }
        );
        if (result.cancelled) {
          return;
        }
        setExpPass("");
        setExpConfirm("");
        onNotice(`Respaldo guardado en: ${result.path || filename}`);
        return;
      }

      // Fallback para navegador web fuera de Tauri
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      setExpPass("");
      setExpConfirm("");
      onNotice(`Respaldo cifrado exportado: ${filename}`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error exportando respaldo.");
    } finally {
      setExpBusy(false);
    }
  };

  const handleImportLocal = async () => {
    if (!impFile || !impPass) {
      onNotice("Seleccioná un archivo .sitgesbackup e ingresá su contraseña.");
      return;
    }
    setImpBusy(true);
    try {
      const buf = await impFile.arrayBuffer();
      const bytes = new Uint8Array(buf);
      let bin = "";
      for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
      const b64 = btoa(bin);
      const res = await api.importBackup(impPass, b64, true);
      setImpPass("");
      setImpFile(null);
      if (importInputRef.current) importInputRef.current.value = "";
      await onRefreshGlobal();
      onNotice(
        `Respaldo restaurado (${res.restored_files.length} archivos). Conviene reiniciar Sitges Home.`
      );
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo restaurar el respaldo.");
    } finally {
      setImpBusy(false);
    }
  };

  const handleClientJsonSelected = async (file: File | null) => {
    if (!file) return;
    try {
      const text = await file.text();
      const st = await api.saveGoogleClientConfig(text);
      setGoogleStatus(st);
      onNotice("Archivo client_secret.json guardado localmente (fuera del repositorio).");
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "JSON de Google OAuth inválido.");
    } finally {
      if (clientJsonRef.current) clientJsonRef.current.value = "";
    }
  };

  const handleGoogleLogin = async () => {
    try {
      const res = await api.startGoogleLogin();
      if (!res.ok) {
        onNotice(res.error || "No se pudo iniciar sesión con Google.");
        return;
      }
      onNotice("Abrimos tu navegador para autorizar Google Drive. Volvé aquí al confirmar.");
      window.setTimeout(() => {
        void loadGoogle();
        void onRefreshGlobal();
      }, 4000);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error iniciando OAuth Google.");
    }
  };

  const handleUploadDrive = async () => {
    if (drivePass.length < 8) {
      onNotice("Ingresá una contraseña de al menos 8 caracteres para cifrar el respaldo antes de subirlo.");
      return;
    }
    setDriveBusy(true);
    try {
      await api.uploadBackupToDrive(drivePass, driveIncludeSecrets);
      setDrivePass("");
      await loadGoogle();
      await onRefreshGlobal();
      onNotice("Respaldo cifrado subido a Google Drive.");
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo subir a Google Drive.");
    } finally {
      setDriveBusy(false);
    }
  };

  const handleRestoreDrive = async (file: DriveBackupFile) => {
    const pwd = window.prompt(`Ingresá la contraseña para descifrar "${file.name}":`);
    if (!pwd) return;
    setDriveBusy(true);
    try {
      const res = await api.restoreBackupFromDrive(file.id, pwd);
      await onRefreshGlobal();
      onNotice(
        `Restaurado desde Drive (${res.restored_files.length} archivos). Conviene reiniciar Sitges Home.`
      );
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Contraseña incorrecta o error restaurando.");
    } finally {
      setDriveBusy(false);
    }
  };

  return (
    <div id="backup-account-section" className="space-y-5">
      {/* 1. Respaldo local cifrado (.sitgesbackup) */}
      <section className="rounded-2xl border border-border bg-surface p-6 space-y-5">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-semibold text-text-primary">
              <HardDrive className="h-5 w-5 text-accent" />
              <span>Respaldo local cifrado ({BRANDING.backupExtension})</span>
            </h2>
            <p className="mt-1 text-xs text-text-muted">
              Funciona 100% sin cuenta. Cifrado con Scrypt + AES-256-GCM. Incluye configuración, base SQLite (escenas, horarios, cronómetro), dispositivos, apps e íconos locales. No incluye modelos de voz ni certificados privados de la TV.
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
          {/* Exportar */}
          <div className="space-y-3 rounded-xl border border-border bg-canvas/60 p-4">
            <h3 className="flex items-center gap-1.5 text-sm font-semibold text-text-primary">
              <Download className="h-4 w-4 text-accent" />
              <span>Exportar respaldo</span>
            </h3>
            <input
              type="password"
              value={expPass}
              onChange={(e) => setExpPass(e.target.value)}
              placeholder="Contraseña de respaldo (mín. 8 caracteres)"
              className="w-full rounded-xl border border-border bg-surface px-3 py-2 text-xs text-text-primary"
            />
            <input
              type="password"
              value={expConfirm}
              onChange={(e) => setExpConfirm(e.target.value)}
              placeholder="Confirmar contraseña"
              className="w-full rounded-xl border border-border bg-surface px-3 py-2 text-xs text-text-primary"
            />
            <div
              onClick={() => setExpIncludeSecrets((prev) => !prev)}
              className="flex cursor-pointer items-start justify-between gap-3 text-xs text-text-secondary"
            >
              <span>
                Incluir claves y sesiones (API Keys IA, claves locales Tuya, token HA, sesión Smart Life y configuración OAuth Google). Se guardan cifradas dentro del archivo.
              </span>
              <ToggleSwitch
                checked={expIncludeSecrets}
                onChange={setExpIncludeSecrets}
                size="sm"
                ariaLabel="Incluir claves y sesiones en respaldo local"
              />
            </div>
            <button
              type="button"
              disabled={expBusy}
              onClick={handleExportLocal}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover disabled:opacity-50"
            >
              <Lock className="h-3.5 w-3.5" />
              <span>{expBusy ? "Cifrando..." : `Guardar respaldo (${BRANDING.backupExtension})...`}</span>
            </button>
            <p className="text-[11px] leading-relaxed text-text-muted">
              Archivo único cifrado: incluye <code>config.json</code>, <code>hub.db</code>, dispositivos, apps e íconos (excluye modelos de voz, perfiles de navegador y certificados de TV).
            </p>
          </div>

          {/* Importar */}
          <div className="space-y-3 rounded-xl border border-border bg-canvas/60 p-4">
            <h3 className="flex items-center gap-1.5 text-sm font-semibold text-text-primary">
              <Upload className="h-4 w-4 text-active" />
              <span>Restaurar respaldo</span>
            </h3>
            <input
              ref={importInputRef}
              type="file"
              accept=".sitgesbackup"
              onChange={(e) => setImpFile(e.target.files?.[0] ?? null)}
              className="block w-full text-xs text-text-secondary file:mr-3 file:rounded-lg file:border file:border-border file:bg-surface file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-text-primary"
            />
            <input
              type="password"
              value={impPass}
              onChange={(e) => setImpPass(e.target.value)}
              placeholder="Contraseña del archivo .sitgesbackup"
              className="w-full rounded-xl border border-border bg-surface px-3 py-2 text-xs text-text-primary"
            />
            <p className="text-[11px] text-text-muted">
              Antes de sobrescribir, Sitges Home guarda una copia preventiva automática en tu carpeta de datos local. Si cambiás de PC, puede hacer falta revincular tu Smart TV con PIN.
            </p>
            <button
              type="button"
              disabled={impBusy}
              onClick={handleImportLocal}
              className="flex w-full items-center justify-center gap-2 rounded-xl border border-active/40 bg-active/15 px-4 py-2 text-xs font-semibold text-active hover:bg-active/25 disabled:opacity-50"
            >
              <Upload className="h-3.5 w-3.5" />
              <span>{impBusy ? "Validando y restaurando..." : "Validar y restaurar"}</span>
            </button>
          </div>
        </div>

        <div className="flex items-start gap-2 rounded-xl border border-amber-500/25 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-200/90">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <span>
            Aviso importante: si olvidás la contraseña de un archivo <code>{BRANDING.backupExtension}</code>, el respaldo no se puede recuperar (no guardamos tu contraseña en ningún lado).
          </span>
        </div>
      </section>

      {/* 2. Cuenta Google y Drive (100% opcional) */}
      <section className="rounded-2xl border border-border bg-surface p-6 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-semibold text-text-primary">
              <Cloud className="h-5 w-5 text-accent" />
              <span>Cuenta Google y respaldo en Drive (opcional)</span>
            </h2>
            <p className="mt-1 text-xs text-text-muted">
              Podés usar {BRANDING.appName} siempre en Modo Invitado. Si conectás Google, los respaldos se cifran primero en tu PC y se guardan en la carpeta privada de la app en Drive (<code>drive.appdata</code>).
            </p>
          </div>

          <button
            type="button"
            onClick={loadGoogle}
            className="rounded-lg border border-border bg-canvas p-2 text-text-muted hover:text-text-primary"
            title="Refrescar estado de cuenta"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
        </div>

        {!googleStatus?.configured ? (
          <div className="space-y-3 rounded-xl border border-border bg-canvas/60 p-4 text-xs">
            <p className="font-semibold text-amber-300">Sincronización con Drive no configurada</p>
            <ol className="list-decimal space-y-1 pl-4 text-text-secondary">
              {(googleStatus?.setup_guide || []).map((step, i) => (
                <li key={i}>{step}</li>
              ))}
            </ol>
            <div className="pt-1">
              <input
                ref={clientJsonRef}
                type="file"
                accept=".json,application/json"
                className="hidden"
                onChange={(e) => handleClientJsonSelected(e.target.files?.[0] ?? null)}
              />
              <button
                type="button"
                onClick={() => clientJsonRef.current?.click()}
                className="rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
              >
                Cargar client_secret.json (Desktop OAuth)
              </button>
            </div>
          </div>
        ) : !googleStatus.authenticated ? (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-canvas/60 p-4">
            <div className="text-xs">
              <p className="font-semibold text-text-primary">
                Cliente OAuth listo ({googleStatus.client_id_masked})
              </p>
              <p className="text-text-muted">
                {googleStatus.last_error || "Iniciá sesión en el navegador para habilitar respaldos cifrados en Drive."}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleGoogleLogin}
                className="rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
              >
                Iniciar sesión con Google
              </button>
              <button
                type="button"
                onClick={async () => {
                  await api.deleteGoogleClientConfig();
                  await loadGoogle();
                  onNotice("Configuración OAuth eliminada.");
                }}
                className="rounded-xl border border-border bg-surface px-3 py-2 text-xs text-text-muted hover:text-rose-400"
              >
                Quitar JSON
              </button>
            </div>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-active/30 bg-active/10 px-4 py-3">
              <div>
                <p className="text-sm font-semibold text-text-primary">{googleStatus.display_name}</p>
                <p className="text-xs text-text-secondary">
                  {googleStatus.email} · Último respaldo: {formatLocalDateTime(googleStatus.last_backup_at)}
                </p>
              </div>
              <button
                type="button"
                onClick={async () => {
                  await api.logoutGoogle();
                  await loadGoogle();
                  await onRefreshGlobal();
                  onNotice("Sesión de Google cerrada (volviste a Modo Invitado).");
                }}
                className="flex items-center gap-1.5 rounded-xl border border-border bg-surface px-3 py-1.5 text-xs text-text-secondary hover:text-text-primary"
              >
                <LogOut className="h-3.5 w-3.5" />
                <span>Cerrar sesión</span>
              </button>
            </div>

            {/* Subir respaldo cifrado a Drive */}
            <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-canvas/60 p-4">
              <input
                type="password"
                value={drivePass}
                onChange={(e) => setDrivePass(e.target.value)}
                placeholder="Contraseña para cifrar antes de subir (mín. 8 car.)"
                className="min-w-[220px] flex-1 rounded-xl border border-border bg-surface px-3 py-2 text-xs text-text-primary"
              />
              <div
                onClick={() => setDriveIncludeSecrets((prev) => !prev)}
                className="flex cursor-pointer items-center gap-2 text-xs text-text-secondary"
              >
                <ToggleSwitch
                  checked={driveIncludeSecrets}
                  onChange={setDriveIncludeSecrets}
                  size="sm"
                  ariaLabel="Incluir claves en respaldo de Drive"
                />
                <span>Incluir claves</span>
              </div>
              <button
                type="button"
                disabled={driveBusy}
                onClick={handleUploadDrive}
                className="flex items-center gap-1.5 rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover disabled:opacity-50"
              >
                <CloudUpload className="h-4 w-4" />
                <span>{driveBusy ? "Subiendo..." : "Subir respaldo a Drive"}</span>
              </button>
            </div>

            {/* Lista de respaldos en Drive */}
            <div className="space-y-2">
              <p className="text-xs font-semibold text-text-secondary">
                Respaldos en Google Drive ({driveFiles.length})
              </p>
              {driveFiles.length === 0 ? (
                <p className="rounded-xl border border-dashed border-border p-4 text-center text-xs text-text-muted">
                  Todavía no subiste respaldos cifrados a Google Drive.
                </p>
              ) : (
                driveFiles.map((f) => (
                  <div
                    key={f.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-canvas/70 px-4 py-2.5 text-xs"
                  >
                    <div>
                      <p className="font-medium text-text-primary">{f.name}</p>
                      <p className="text-text-muted">
                        {formatLocalDateTime(f.modified_at || f.created_at)} · {formatBytes(f.size_bytes)}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={driveBusy}
                        onClick={() => handleRestoreDrive(f)}
                        className="rounded-lg border border-border bg-surface px-3 py-1 text-accent hover:border-accent"
                      >
                        Restaurar
                      </button>
                      <button
                        type="button"
                        disabled={driveBusy}
                        onClick={async () => {
                          await api.deleteDriveBackup(f.id);
                          await loadGoogle();
                          onNotice("Respaldo eliminado de Drive.");
                        }}
                        className="rounded-lg p-1.5 text-text-muted hover:text-rose-400"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
