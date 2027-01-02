import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Cloud,
  CloudUpload,
  Download,
  Eye,
  EyeOff,
  HardDrive,
  Lock,
  LogOut,
  RefreshCw,
  Shield,
  ShieldAlert,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { BRANDING } from "../config/branding";
import { ToggleSwitch } from "./ToggleSwitch";
import { api } from "../services/api";
import type {
  BackupPreviewResponse,
  BackupRestoreMode,
  BackupRestoreResponse,
  BackupRestoreSections,
  DriveBackupFile,
  GoogleAuthStatus,
} from "../types/api";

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

function PasswordInput({
  value,
  onChange,
  placeholder,
  autoFocus = false,
  onKeyDown,
  className = "",
}: {
  value: string;
  onChange: (val: string) => void;
  placeholder: string;
  autoFocus?: boolean;
  onKeyDown?: (e: React.KeyboardEvent<HTMLInputElement>) => void;
  className?: string;
}) {
  const [visible, setVisible] = useState(false);
  return (
    <div className={`relative flex items-center ${className}`}>
      <input
        type={visible ? "text" : "password"}
        value={value}
        autoFocus={autoFocus}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={onKeyDown}
        placeholder={placeholder}
        className="w-full rounded-xl border border-border bg-surface py-2 pl-3 pr-9 text-xs text-text-primary outline-none focus:border-accent"
      />
      <button
        type="button"
        tabIndex={-1}
        onClick={() => setVisible((v) => !v)}
        title={visible ? "Ocultar contraseña" : "Mostrar contraseña"}
        className="absolute right-2.5 text-text-muted transition hover:text-text-primary"
      >
        {visible ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
      </button>
    </div>
  );
}

function getDriveSecretsBadge(file: DriveBackupFile): { label: string; cls: string } {
  const low = file.name.toLowerCase();
  const hasSecrets =
    file.includes_secrets !== undefined && file.includes_secrets !== null
      ? file.includes_secrets
      : low.includes("_con_claves.")
        ? true
        : low.includes("_sin_claves.")
          ? false
          : null;

  if (hasSecrets === true) {
    return { label: "Con claves", cls: "bg-active/20 text-active" };
  }
  if (hasSecrets === false) {
    return { label: "Sin claves", cls: "bg-amber-500/20 text-amber-300" };
  }
  return { label: "Desconocido (respaldo anterior)", cls: "bg-surface text-text-muted" };
}

export function BackupAccountSection({ onNotice, onRefreshGlobal }: BackupAccountSectionProps) {
  // Local .sitgesbackup export (Incluir claves ACTIVO por defecto)
  const [expPass, setExpPass] = useState("");
  const [expConfirm, setExpConfirm] = useState("");
  const [expIncludeSecrets, setExpIncludeSecrets] = useState(true);
  const [expBusy, setExpBusy] = useState(false);

  // Local .sitgesbackup import
  const [impPass, setImpPass] = useState("");
  const [impFile, setImpFile] = useState<File | null>(null);
  const [impBusy, setImpBusy] = useState(false);
  const importInputRef = useRef<HTMLInputElement | null>(null);

  // Google OAuth / Drive (Incluir claves ACTIVO por defecto)
  const [googleStatus, setGoogleStatus] = useState<GoogleAuthStatus | null>(null);
  const [driveFiles, setDriveFiles] = useState<DriveBackupFile[]>([]);
  const [drivePass, setDrivePass] = useState("");
  const [driveIncludeSecrets, setDriveIncludeSecrets] = useState(true);
  const [driveBusy, setDriveBusy] = useState(false);
  const [oauthAdvancedOpen, setOauthAdvancedOpen] = useState(false);
  const clientJsonRef = useRef<HTMLInputElement | null>(null);

  // Modal de contraseña oculta para restaurar desde Drive (reemplaza window.prompt)
  const [restoreModalFile, setRestoreModalFile] = useState<DriveBackupFile | null>(null);
  const [restoreModalPass, setRestoreModalPass] = useState("");
  const [restoreModalError, setRestoreModalError] = useState<string | null>(null);
  const [restoreModalBusy, setRestoreModalBusy] = useState(false);

  // Modal de resumen persistente al terminar una restauración
  const [restoreSummaryResult, setRestoreSummaryResult] = useState<BackupRestoreResponse | null>(null);

  // Modal de vista previa y selección antes de restaurar (tanto local como Drive)
  const [previewPending, setPreviewPending] = useState<{
    source: "local" | "drive";
    label: string;
    password: string;
    dataBase64?: string;
    driveFileId?: string;
    preview: BackupPreviewResponse;
  } | null>(null);
  const [restoreMode, setRestoreMode] = useState<BackupRestoreMode>("merge");
  const [restoreSections, setRestoreSections] = useState<BackupRestoreSections>({
    radios: true,
    devices: true,
    apps: true,
    settings: true,
    legacy_scenes: false,
  });
  const [applyingRestore, setApplyingRestore] = useState(false);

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
      const preview = await api.previewBackup(impPass, b64);
      setRestoreMode("merge");
      setRestoreSections({
        radios: preview.backup_contents.radios_count > 0,
        devices:
          preview.backup_contents.devices_count > 0 ||
          preview.backup_contents.custom_devices_count > 0,
        apps:
          preview.backup_contents.apps_count > 0 || preview.backup_contents.icons_count > 0,
        settings:
          preview.backup_contents.has_config || preview.backup_contents.has_secrets,
        legacy_scenes: false,
      });
      setPreviewPending({
        source: "local",
        label: impFile.name,
        password: impPass,
        dataBase64: b64,
        preview,
      });
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo inspeccionar el respaldo.");
    } finally {
      setImpBusy(false);
    }
  };

  const handleConfirmPreviewRestore = async () => {
    if (!previewPending) return;
    setApplyingRestore(true);
    try {
      let res: BackupRestoreResponse;
      if (previewPending.source === "local") {
        res = await api.importBackup(
          previewPending.password,
          previewPending.dataBase64 || "",
          restoreSections.settings,
          restoreMode,
          restoreSections
        );
        setImpPass("");
        setImpFile(null);
        if (importInputRef.current) importInputRef.current.value = "";
      } else {
        res = await api.restoreBackupFromDrive(
          previewPending.driveFileId || "",
          previewPending.password,
          restoreMode,
          restoreSections
        );
      }
      setPreviewPending(null);
      await onRefreshGlobal();
      await loadGoogle();
      setRestoreSummaryResult(res);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error aplicando la restauración.");
    } finally {
      setApplyingRestore(false);
    }
  };

  const handleClientJsonSelected = async (file: File | null) => {
    if (!file) return;
    try {
      const text = await file.text();
      const st = await api.saveGoogleClientConfig(text);
      setGoogleStatus(st);
      onNotice("Archivo client_secret.json propio guardado localmente (fuera del repositorio).");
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
      onNotice(
        driveIncludeSecrets
          ? "Respaldo cifrado (con claves) subido a Google Drive."
          : "Respaldo cifrado (sin claves) subido a Google Drive."
      );
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo subir a Google Drive.");
    } finally {
      setDriveBusy(false);
    }
  };

  const openDriveRestoreModal = (file: DriveBackupFile) => {
    setRestoreModalFile(file);
    setRestoreModalPass("");
    setRestoreModalError(null);
  };

  const confirmDriveRestore = async () => {
    if (!restoreModalFile) return;
    if (!restoreModalPass) {
      setRestoreModalError("Ingresá la contraseña del respaldo.");
      return;
    }
    setRestoreModalBusy(true);
    setRestoreModalError(null);
    try {
      const preview = await api.previewDriveBackup(restoreModalFile.id, restoreModalPass);
      const targetFile = restoreModalFile;
      const targetPass = restoreModalPass;
      setRestoreModalFile(null);
      setRestoreModalPass("");
      setRestoreMode("merge");
      setRestoreSections({
        radios: preview.backup_contents.radios_count > 0,
        devices:
          preview.backup_contents.devices_count > 0 ||
          preview.backup_contents.custom_devices_count > 0,
        apps:
          preview.backup_contents.apps_count > 0 || preview.backup_contents.icons_count > 0,
        settings:
          preview.backup_contents.has_config || preview.backup_contents.has_secrets,
        legacy_scenes: false,
      });
      setPreviewPending({
        source: "drive",
        label: targetFile.name,
        password: targetPass,
        driveFileId: targetFile.id,
        preview,
      });
    } catch (err) {
      setRestoreModalError(
        err instanceof Error ? err.message : "Contraseña incorrecta o error inspeccionando el respaldo."
      );
    } finally {
      setRestoreModalBusy(false);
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
              Funciona 100% sin cuenta. Cifrado con Scrypt + AES-256-GCM. Incluye configuración, apps e íconos locales, dispositivos avanzados (&ldquo;Otros dispositivos&rdquo;), presets/botones de TV y tus API Keys de IA. Por seguridad excluye sesión Smart Life, certificados de TV, sesiones de remoto móvil, escenas, horarios/temporizadores y modelos de voz.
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
            <PasswordInput
              value={expPass}
              onChange={setExpPass}
              placeholder="Contraseña de respaldo (mín. 8 caracteres)"
            />
            <PasswordInput
              value={expConfirm}
              onChange={setExpConfirm}
              placeholder="Confirmar contraseña"
            />
            <div
              onClick={() => setExpIncludeSecrets((prev) => !prev)}
              className="flex cursor-pointer items-start justify-between gap-3 text-xs text-text-secondary"
            >
              <span>
                Incluir claves y sesiones (API Keys IA, claves locales Tuya/Sonoff, token HA y sesión Smart Life). Se cifran con tu contraseña (Scrypt + AES-256-GCM).
              </span>
              <ToggleSwitch
                checked={expIncludeSecrets}
                onChange={setExpIncludeSecrets}
                size="sm"
                ariaLabel="Incluir claves y sesiones en respaldo local"
              />
            </div>
            {!expIncludeSecrets && (
              <p className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-300">
                Este respaldo NO incluirá API Keys ni sesiones de Smart Life / HA.
              </p>
            )}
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
              Archivo único cifrado: incluye <code>config.json</code>, <code>apps.json</code>, íconos, dispositivos avanzados y config de TV (excluye sesión Smart Life, certificados de TV, sesiones de remoto móvil, escenas, horarios/temporizadores, modelos de voz y perfiles de navegador).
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
            <PasswordInput
              value={impPass}
              onChange={setImpPass}
              placeholder="Contraseña del archivo .sitgesbackup"
            />
            <p className="text-[11px] text-text-muted">
              Restaura automáticamente todo lo que contenga el archivo (incluidas claves si fue creado con claves) y guarda una copia preventiva previa en tu carpeta de datos local.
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
              Podés usar {BRANDING.appName} siempre en Modo Invitado. Si conectás Google, los respaldos se cifran en tu PC y se guardan en la carpeta privada de la app en Drive (<code>drive.appdata</code>).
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

        {!googleStatus?.authenticated ? (
          <div className="space-y-3">
            {googleStatus?.configured ? (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-canvas/60 p-4">
                <div className="space-y-0.5 text-xs">
                  <p className="font-semibold text-text-primary">
                    {googleStatus.client_source === "user"
                      ? `Usando tu JSON propio de Google Cloud (${googleStatus.client_id_masked})`
                      : "Listo para conectar con tu cuenta de Google"}
                  </p>
                  <p className="text-text-muted">
                    {googleStatus.last_error ||
                      "Tus respaldos se cifran en esta PC antes de subirse a la carpeta privada de la app (drive.appdata)."}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={handleGoogleLogin}
                  className="rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
                >
                  Iniciar sesión con Google
                </button>
              </div>
            ) : (
              <div className="rounded-xl border border-border bg-canvas/60 p-4 text-xs text-text-secondary">
                <p className="font-semibold text-amber-300">
                  Esta compilación no trae cliente OAuth integrado.
                </p>
                <p className="mt-1 text-text-muted">
                  Podés seguir usando {BRANDING.appName} en Modo Invitado con respaldos locales, o cargar tu propio <code>client_secret.json</code> en <strong>Avanzado</strong> abajo.
                </p>
              </div>
            )}

            {/* Sección colapsable Avanzado para usar JSON propio de Google Cloud */}
            <div className="rounded-xl border border-border bg-canvas/40">
              <button
                type="button"
                onClick={() => setOauthAdvancedOpen((v) => !v)}
                className="flex w-full items-center justify-between px-4 py-2.5 text-left text-xs font-medium text-text-secondary hover:text-text-primary"
              >
                <span>
                  Avanzado (usar mi propio JSON de Google Cloud)
                  {googleStatus?.client_source === "embedded" && (
                    <span className="ml-2 rounded bg-surface px-1.5 py-0.5 text-[10px] text-text-muted">
                      Cliente integrado activo
                    </span>
                  )}
                  {googleStatus?.client_source === "user" && (
                    <span className="ml-2 rounded bg-accent/15 px-1.5 py-0.5 text-[10px] text-accent">
                      JSON propio activo
                    </span>
                  )}
                </span>
                {oauthAdvancedOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
              </button>

              {oauthAdvancedOpen && (
                <div className="space-y-3 border-t border-border px-4 py-3 text-xs">
                  <ol className="list-decimal space-y-1 pl-4 text-text-muted">
                    {(googleStatus?.setup_guide || []).map((step, i) => (
                      <li key={i}>{step}</li>
                    ))}
                  </ol>
                  <div className="flex flex-wrap items-center gap-2">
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
                      className="rounded-xl border border-border bg-surface px-3.5 py-2 text-xs font-medium text-text-primary hover:border-accent/60"
                    >
                      Cargar client_secret.json propio
                    </button>
                    {googleStatus?.has_user_override && (
                      <button
                        type="button"
                        onClick={async () => {
                          await api.deleteGoogleClientConfig();
                          await loadGoogle();
                          onNotice(
                            googleStatus.has_embedded_client
                              ? "JSON propio quitado. Volviste al cliente integrado."
                              : "Configuración OAuth eliminada."
                          );
                        }}
                        className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300 hover:bg-rose-500/20"
                      >
                        {googleStatus.has_embedded_client
                          ? "Quitar JSON propio (volver al integrado)"
                          : "Quitar JSON"}
                      </button>
                    )}
                  </div>
                </div>
              )}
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
            <div className="space-y-2.5 rounded-xl border border-border bg-canvas/60 p-4">
              <div className="flex flex-wrap items-center gap-2.5">
                <PasswordInput
                  value={drivePass}
                  onChange={setDrivePass}
                  placeholder="Contraseña para cifrar antes de subir (mín. 8 car.)"
                  className="min-w-[220px] flex-1"
                />
                <div
                  onClick={() => setDriveIncludeSecrets((prev) => !prev)}
                  className="flex cursor-pointer items-center gap-2 text-xs text-text-secondary"
                >
                  <ToggleSwitch
                    checked={driveIncludeSecrets}
                    onChange={setDriveIncludeSecrets}
                    size="sm"
                    ariaLabel="Incluir claves y sesiones en respaldo de Drive"
                  />
                  <span>Incluir claves y sesiones</span>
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
              {!driveIncludeSecrets && (
                <p className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-300">
                  Este respaldo NO incluirá API Keys ni sesiones de Smart Life / HA.
                </p>
              )}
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
                driveFiles.map((f) => {
                  const badge = getDriveSecretsBadge(f);
                  return (
                    <div
                      key={f.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-canvas/70 px-4 py-2.5 text-xs"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <p className="truncate font-medium text-text-primary">{f.name}</p>
                          <span className={`rounded-md px-2 py-0.5 text-[10px] font-semibold ${badge.cls}`}>
                            {badge.label}
                          </span>
                        </div>
                        <p className="mt-0.5 text-text-muted">
                          {formatLocalDateTime(f.modified_at || f.created_at)} · {formatBytes(f.size_bytes)}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          disabled={driveBusy}
                          onClick={() => openDriveRestoreModal(f)}
                          className="rounded-lg border border-border bg-surface px-3 py-1 font-medium text-accent hover:border-accent"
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
                  );
                })
              )}
            </div>
          </div>
        )}
      </section>

      {/* Modal propio de contraseña oculta para restaurar desde Drive (sin window.prompt) */}
      {restoreModalFile && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
          onKeyDown={(e) => {
            if (e.key === "Escape" && !restoreModalBusy) {
              setRestoreModalFile(null);
            }
          }}
        >
          <div className="w-full max-w-md rounded-2xl border border-border bg-surface p-6 shadow-2xl space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 className="flex items-center gap-2 text-base font-semibold text-text-primary">
                  <Lock className="h-4 w-4 text-accent" />
                  <span>Restaurar respaldo desde Drive</span>
                </h3>
                <p className="mt-1 break-all text-xs text-text-muted">{restoreModalFile.name}</p>
              </div>
              <button
                type="button"
                disabled={restoreModalBusy}
                onClick={() => setRestoreModalFile(null)}
                className="rounded-lg p-1 text-text-muted hover:bg-canvas hover:text-text-primary"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-2">
              <label className="block text-xs font-medium text-text-secondary">
                Contraseña del respaldo
              </label>
              <PasswordInput
                value={restoreModalPass}
                onChange={(v) => {
                  setRestoreModalPass(v);
                  if (restoreModalError) setRestoreModalError(null);
                }}
                placeholder="Ingresá la contraseña para descifrar"
                autoFocus
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !restoreModalBusy) {
                    void confirmDriveRestore();
                  } else if (e.key === "Escape" && !restoreModalBusy) {
                    setRestoreModalFile(null);
                  }
                }}
              />
              {restoreModalError && (
                <p className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
                  {restoreModalError}
                </p>
              )}
            </div>

            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                disabled={restoreModalBusy}
                onClick={() => setRestoreModalFile(null)}
                className="rounded-xl border border-border bg-canvas px-4 py-2 text-xs font-medium text-text-secondary hover:text-text-primary"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={restoreModalBusy}
                onClick={() => void confirmDriveRestore()}
                className="rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover disabled:opacity-50"
              >
                {restoreModalBusy ? "Descifrando y restaurando..." : "Restaurar ahora"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal de vista previa y selección ANTES de ejecutar el restore */}
      {previewPending && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-2xl border border-border bg-surface p-6 shadow-2xl space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 className="flex items-center gap-2 text-base font-semibold text-text-primary">
                  <Shield className="h-4 w-4 text-accent" />
                  <span>Vista previa antes de restaurar</span>
                </h3>
                <p className="mt-1 break-all text-xs text-text-muted">{previewPending.label}</p>
              </div>
              <button
                type="button"
                disabled={applyingRestore}
                onClick={() => setPreviewPending(null)}
                className="rounded-lg p-1 text-text-muted hover:bg-canvas hover:text-text-primary"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Bloque verde: qué se conserva intacto en esta PC */}
            <div className="rounded-xl border border-active/35 bg-active/10 p-3.5 text-xs text-emerald-200 space-y-1">
              <div className="font-semibold text-active">
                Se conserva intacto en esta PC (nunca se borra):
              </div>
              <p>
                Escenas locales ({previewPending.preview.local_preserved.scenes_count}), horarios (
                {previewPending.preview.local_preserved.schedules_count}), temporizadores (
                {previewPending.preview.local_preserved.timers_count}), reglas condicionales (
                {previewPending.preview.local_preserved.conditional_rules_count}), presencia Wi-Fi (
                {previewPending.preview.local_preserved.presence_devices_count}), archivos compartidos, sesión Smart Life y certificados de TV.
              </p>
              <p className="text-[11px] text-emerald-300/90">
                Además, se guardará automáticamente una copia preventiva completa (<code>pre_restore_*.zip</code>) antes de aplicar cualquier cambio.
              </p>
            </div>

            {/* Selección de secciones */}
            <div className="space-y-2">
              <div className="text-xs font-semibold text-text-primary">
                Elegí qué secciones restaurar del respaldo:
              </div>
              <div className="divide-y divide-border/60 rounded-xl border border-border bg-canvas/60 text-xs">
                <div className="flex items-center justify-between px-3.5 py-2.5">
                  <div>
                    <div className="font-medium text-text-primary">
                      Radios guardadas ({previewPending.preview.backup_contents.radios_count})
                    </div>
                    <div className="text-[11px] text-text-muted">
                      En modo Integrar suma las faltantes por UUID/URL sin duplicar ni borrar tus {previewPending.preview.local_preserved.radios_count} radios locales.
                    </div>
                  </div>
                  <ToggleSwitch
                    checked={restoreSections.radios}
                    ariaLabel="Restaurar radios"
                    onChange={(v) => setRestoreSections((s) => ({ ...s, radios: v }))}
                  />
                </div>

                <div className="flex items-center justify-between px-3.5 py-2.5">
                  <div>
                    <div className="font-medium text-text-primary">
                      Dispositivos domóticos ({previewPending.preview.backup_contents.devices_count})
                    </div>
                    <div className="text-[11px] text-text-muted">
                      Tuya, Sonoff, WoL, Android TV y controles avanzados ({previewPending.preview.backup_contents.custom_devices_count}).
                    </div>
                  </div>
                  <ToggleSwitch
                    checked={restoreSections.devices}
                    ariaLabel="Restaurar dispositivos domóticos"
                    onChange={(v) => setRestoreSections((s) => ({ ...s, devices: v }))}
                  />
                </div>

                <div className="flex items-center justify-between px-3.5 py-2.5">
                  <div>
                    <div className="font-medium text-text-primary">
                      Apps e íconos ({previewPending.preview.backup_contents.apps_count} apps · {previewPending.preview.backup_contents.icons_count} íconos)
                    </div>
                    <div className="text-[11px] text-text-muted">
                      Lanzador de apps/webs e íconos locales personalizados.
                    </div>
                  </div>
                  <ToggleSwitch
                    checked={restoreSections.apps}
                    ariaLabel="Restaurar apps e íconos"
                    onChange={(v) => setRestoreSections((s) => ({ ...s, apps: v }))}
                  />
                </div>

                <div className="flex items-center justify-between px-3.5 py-2.5">
                  <div>
                    <div className="font-medium text-text-primary">
                      Ajustes generales y claves{" "}
                      {previewPending.preview.backup_contents.has_secrets
                        ? `(${previewPending.preview.backup_contents.secrets_count} claves)`
                        : "(sin claves)"}
                    </div>
                    <div className="text-[11px] text-text-muted">
                      Preferencias de config.json, ubicación solar y API Keys portables.
                    </div>
                  </div>
                  <ToggleSwitch
                    checked={restoreSections.settings}
                    ariaLabel="Restaurar ajustes generales"
                    onChange={(v) => setRestoreSections((s) => ({ ...s, settings: v }))}
                  />
                </div>

                {previewPending.preview.backup_contents.legacy_scenes_count > 0 && (
                  <div className="flex items-center justify-between px-3.5 py-2.5">
                    <div>
                      <div className="font-medium text-amber-300">
                        Escenas de respaldo anterior ({previewPending.preview.backup_contents.legacy_scenes_count})
                      </div>
                      <div className="text-[11px] text-text-muted">
                        Este respaldo viejo incluye escenas. Desactivado por defecto para no mezclar equipos.
                      </div>
                    </div>
                    <ToggleSwitch
                      checked={restoreSections.legacy_scenes}
                      ariaLabel="Restaurar escenas legadas"
                      onChange={(v) => setRestoreSections((s) => ({ ...s, legacy_scenes: v }))}
                    />
                  </div>
                )}
              </div>
            </div>

            {/* Modo: Integrar vs Reemplazar */}
            <div className="space-y-2">
              <div className="text-xs font-semibold text-text-primary">Modo de aplicación:</div>
              <div className="grid grid-cols-2 gap-2 text-xs">
                <button
                  type="button"
                  onClick={() => setRestoreMode("merge")}
                  className={`rounded-xl border p-3 text-left transition ${
                    restoreMode === "merge"
                      ? "border-accent bg-accent/15 text-text-primary"
                      : "border-border bg-canvas text-text-secondary hover:border-accent/50"
                  }`}
                >
                  <div className="font-semibold">Integrar (recomendado)</div>
                  <div className="mt-0.5 text-[11px] text-text-muted">
                    Suma lo que falta sin borrar lo que ya existe en esta PC.
                  </div>
                </button>
                <button
                  type="button"
                  onClick={() => setRestoreMode("replace")}
                  className={`rounded-xl border p-3 text-left transition ${
                    restoreMode === "replace"
                      ? "border-rose-500 bg-rose-500/15 text-rose-200"
                      : "border-border bg-canvas text-text-secondary hover:border-rose-500/50"
                  }`}
                >
                  <div className="font-semibold">Reemplazar secciones</div>
                  <div className="mt-0.5 text-[11px] text-text-muted">
                    Sobrescribe únicamente las secciones marcadas arriba.
                  </div>
                </button>
              </div>

              {restoreMode === "replace" && (
                <div className="flex items-start gap-2 rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                  <span>
                    <strong>Advertencia:</strong> en modo Reemplazar se sobrescribirán las secciones que dejaste tildadas (tus escenas, horarios, reglas y presencia locales seguirán intactos salvo que tildes Escenas legadas).
                  </span>
                </div>
              )}
            </div>

            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                disabled={applyingRestore}
                onClick={() => setPreviewPending(null)}
                className="rounded-xl border border-border bg-canvas px-4 py-2 text-xs font-medium text-text-secondary hover:text-text-primary"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={
                  applyingRestore ||
                  (!restoreSections.radios &&
                    !restoreSections.devices &&
                    !restoreSections.apps &&
                    !restoreSections.settings &&
                    !restoreSections.legacy_scenes)
                }
                onClick={() => void handleConfirmPreviewRestore()}
                className={`rounded-xl px-4 py-2 text-xs font-semibold transition disabled:opacity-50 ${
                  restoreMode === "replace"
                    ? "bg-rose-500 text-white hover:bg-rose-400"
                    : "bg-accent text-slate-950 hover:bg-sky-400"
                }`}
              >
                {applyingRestore ? "Aplicando restauración..." : "Confirmar restauración"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal persistente de resumen tras restauración */}
      {restoreSummaryResult && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <div className="w-full max-w-lg rounded-2xl border border-border bg-surface p-6 shadow-2xl space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <CheckCircle2 className="h-5 w-5 text-active" />
                <h3 className="text-base font-semibold text-text-primary">
                  Respaldo restaurado correctamente
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setRestoreSummaryResult(null)}
                className="rounded-lg p-1 text-text-muted hover:bg-canvas hover:text-text-primary"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {restoreSummaryResult.summary && (
              <div className="grid grid-cols-2 gap-2 rounded-xl border border-border bg-canvas/70 p-4 text-xs">
                <div className="text-text-secondary">
                  Configuración y ubicación:{" "}
                  <strong className="text-text-primary">
                    {restoreSummaryResult.summary.config_restored
                      ? restoreSummaryResult.summary.location_configured
                        ? "Restaurada (con ubicación)"
                        : "Restaurada"
                      : "No incluida"}
                  </strong>
                </div>
                <div className="text-text-secondary">
                  Escenas / Horarios:{" "}
                  <strong className="text-amber-300">Excluidas por seguridad</strong>
                </div>
                <div className="text-text-secondary">
                  Apps / Íconos:{" "}
                  <strong className="text-text-primary">
                    {restoreSummaryResult.summary.apps_count} / {restoreSummaryResult.summary.icons_count}
                  </strong>
                </div>
                <div className="text-text-secondary">
                  Dispositivos domóticos:{" "}
                  <strong className="text-text-primary">
                    {restoreSummaryResult.summary.devices_count}
                  </strong>
                </div>
                <div className="col-span-2 text-text-secondary">
                  Claves y sesiones (IA / Smart Life / HA):{" "}
                  {restoreSummaryResult.summary.secrets_included ? (
                    <strong className="text-active">
                      {restoreSummaryResult.summary.secrets_restored} restaurada(s)
                      {restoreSummaryResult.summary.secrets_failed > 0
                        ? ` (${restoreSummaryResult.summary.secrets_failed} con error)`
                        : ""}
                    </strong>
                  ) : (
                    <strong className="text-amber-300">No incluidas en este archivo</strong>
                  )}
                </div>
              </div>
            )}

            {restoreSummaryResult.summary &&
              restoreSummaryResult.summary.missing_or_warnings.length > 0 && (
                <div className="space-y-1 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
                  <div className="flex items-center gap-1.5 font-semibold text-amber-300">
                    <AlertTriangle className="h-3.5 w-3.5" />
                    <span>Avisos</span>
                  </div>
                  {restoreSummaryResult.summary.missing_or_warnings.map((w, i) => (
                    <p key={i}>• {w}</p>
                  ))}
                </div>
              )}

            {restoreSummaryResult.pre_restore_backup && (
              <div className="rounded-xl border border-border bg-canvas/70 px-3 py-2 text-[11px] text-text-secondary">
                Respaldo automático previo guardado en:{" "}
                <code className="break-all text-accent">{restoreSummaryResult.pre_restore_backup}</code>
              </div>
            )}

            {restoreSummaryResult.tv_relink_note && (
              <p className="text-[11px] text-text-muted">{restoreSummaryResult.tv_relink_note}</p>
            )}

            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setRestoreSummaryResult(null)}
                className="rounded-xl border border-border bg-canvas px-4 py-2 text-xs font-medium text-text-secondary hover:text-text-primary"
              >
                Cerrar
              </button>
              <button
                type="button"
                onClick={async () => {
                  await onRefreshGlobal();
                  window.location.reload();
                }}
                className="rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
              >
                Reiniciar / recargar ahora
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
