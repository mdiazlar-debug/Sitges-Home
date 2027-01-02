import { useEffect, useRef, useState } from "react";
import {
  CalendarClock,
  Cloud,
  HardDrive,
  Home,
  Lightbulb,
  LogOut,
  Menu,
  Mic,
  Puzzle,
  Radio,
  RefreshCw,
  Settings,
  Share2,
  Smartphone,
  User,
  Wifi,
  X,
} from "lucide-react";
import { BRANDING } from "../config/branding";
import { api } from "../services/api";
import type { AuthStatus, NavSection } from "../types/api";

interface SidebarProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  activeSection: NavSection;
  onSelect: (section: NavSection) => void;
  auth: AuthStatus;
  backendConnected: boolean;
  onNotice: (message: string) => void;
}

const NAV_ITEMS: Array<{
  id: NavSection;
  label: string;
  icon: typeof Home;
}> = [
  { id: "dashboard", label: "Inicio", icon: Home },
  { id: "domotica", label: "Domótica", icon: Lightbulb },
  { id: "scenes", label: "Escenas y Horarios", icon: CalendarClock },
  { id: "presence", label: "Presencia Wi-Fi", icon: Wifi },
  { id: "radio", label: "Radios y Ambiente", icon: Radio },
  { id: "voice_ai", label: "Voz e IAs", icon: Mic },
  { id: "fixtures", label: "Fixtures", icon: Puzzle },
  { id: "remote", label: "Remoto móvil", icon: Smartphone },
  { id: "share", label: "Compartir", icon: Share2 },
  { id: "settings", label: "Ajustes", icon: Settings },
];

function formatLastBackupLocal(iso?: string | null): string {
  if (!iso) return "Sin respaldos todavía";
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

export function Sidebar({
  open,
  onOpenChange,
  activeSection,
  onSelect,
  auth,
  backendConnected,
  onNotice,
}: SidebarProps) {
  const [profileOpen, setProfileOpen] = useState(false);
  const popoverRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onClickOutside = (event: MouseEvent) => {
      if (popoverRef.current && !popoverRef.current.contains(event.target as Node)) {
        setProfileOpen(false);
      }
    };
    if (profileOpen) {
      document.addEventListener("mousedown", onClickOutside);
    }
    return () => document.removeEventListener("mousedown", onClickOutside);
  }, [profileOpen]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        if (open) onOpenChange(false);
        if (profileOpen) setProfileOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, profileOpen, onOpenChange]);

  const initials = auth.display_name
    .split(" ")
    .map((part) => part[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

  const goToBackupAccount = () => {
    setProfileOpen(false);
    onOpenChange(false);
    onSelect("settings");
    window.setTimeout(() => {
      document.getElementById("backup-account-section")?.scrollIntoView({ behavior: "smooth" });
    }, 120);
  };

  const handleGoogleLogin = async () => {
    setProfileOpen(false);
    onOpenChange(false);
    try {
      const res = await api.startGoogleLogin();
      if (!res.ok) {
        onSelect("settings");
        window.setTimeout(() => {
          document.getElementById("backup-account-section")?.scrollIntoView({ behavior: "smooth" });
        }, 120);
        onNotice(res.error || "Configurá Google OAuth en Ajustes → Respaldo y Cuenta.");
      } else {
        onNotice("Abrimos el navegador para iniciar sesión con Google.");
      }
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error iniciando sesión con Google.");
    }
  };

  const handleLogout = async () => {
    setProfileOpen(false);
    await api.logoutGoogle();
    onNotice("Sesión de Google cerrada.");
  };

  return (
    <>
      {/* Barra superior minimalista (visible en modo colapsado: solo avatar + botón de 3 líneas) */}
      <div className="relative z-30 flex shrink-0 items-center justify-between border-b border-border/60 bg-surface/75 px-4 py-2 backdrop-blur-sm">
        <div className="relative flex items-center gap-2.5" ref={popoverRef}>
          {/* 1. Foto circular de perfil (sin nombre ni correo visibles) */}
          <button
            type="button"
            onClick={() => setProfileOpen((prev) => !prev)}
            title={auth.authenticated ? `${auth.display_name} (${auth.email || "Google"})` : "Invitado · Solo local"}
            className="flex h-9 w-9 items-center justify-center overflow-hidden rounded-full border border-border bg-canvas text-accent transition hover:border-accent"
          >
            {auth.authenticated ? (
              auth.avatar_url ? (
                <img
                  src={auth.avatar_url}
                  alt={auth.display_name}
                  className="h-full w-full object-cover"
                />
              ) : (
                <span className="text-xs font-semibold">{initials || "SH"}</span>
              )
            ) : (
              <User className="h-4 w-4 text-slate-300" />
            )}
          </button>

          {/* 2. Botón de 3 líneas justo al lado de la foto + puntito discreto de estado */}
          <button
            type="button"
            onClick={() => onOpenChange(!open)}
            title={
              open
                ? "Cerrar menú"
                : `Abrir menú · ${backendConnected ? "Motor local activo" : "Desconectado"}`
            }
            aria-label="Abrir menú"
            className="relative flex h-9 w-9 items-center justify-center rounded-xl border border-border bg-canvas text-text-secondary transition hover:border-accent hover:text-text-primary"
          >
            <Menu className="h-4 w-4" />
            <span
              className={`absolute right-1.5 top-1.5 h-2 w-2 rounded-full ${
                backendConnected ? "bg-active shadow-[0_0_6px_#10B981]" : "bg-rose-500"
              }`}
            />
          </button>

          {/* Menú desplegable de cuenta al hacer clic en el avatar */}
          {profileOpen && (
            <div className="absolute left-0 top-12 z-50 w-64 rounded-2xl border border-border bg-surface-elevated p-4 shadow-2xl">
              {!auth.authenticated ? (
                <div className="space-y-3">
                  <div>
                    <p className="text-xs font-semibold uppercase tracking-wider text-accent">
                      Modo Invitado
                    </p>
                    <p className="mt-1 text-xs leading-relaxed text-text-secondary">
                      Usás {BRANDING.appName} sin cuenta. Solo está habilitado el respaldo local (
                      <code className="text-slate-200">{BRANDING.backupExtension}</code>).
                    </p>
                  </div>
                  <div className="space-y-2 pt-1">
                    <button
                      type="button"
                      onClick={goToBackupAccount}
                      className="flex w-full items-center gap-2.5 rounded-xl border border-border bg-canvas/80 px-3 py-2 text-xs font-medium text-text-primary transition hover:border-accent/60"
                    >
                      <HardDrive className="h-4 w-4 text-accent" />
                      <span>Respaldo y Cuenta</span>
                    </button>
                    <button
                      type="button"
                      onClick={handleGoogleLogin}
                      className="flex w-full items-center gap-2.5 rounded-xl bg-accent/15 px-3 py-2 text-xs font-medium text-accent transition hover:bg-accent/25"
                    >
                      <Cloud className="h-4 w-4" />
                      <span>Iniciar sesión con Google</span>
                    </button>
                  </div>
                </div>
              ) : (
                <div className="space-y-3">
                  <div>
                    <p className="text-sm font-semibold text-text-primary">{auth.display_name}</p>
                    <p className="truncate text-xs text-text-muted">{auth.email}</p>
                    <p className="mt-1 whitespace-nowrap text-[11px] text-text-secondary">
                      Último respaldo: {formatLastBackupLocal(auth.last_backup_at)}
                    </p>
                  </div>
                  <div className="space-y-1.5 pt-1">
                    <button
                      type="button"
                      onClick={goToBackupAccount}
                      className="flex w-full items-center gap-2 rounded-xl bg-accent/15 px-3 py-2 text-xs font-medium text-accent hover:bg-accent/25"
                    >
                      <RefreshCw className="h-4 w-4" />
                      <span>Respaldo y Cuenta</span>
                    </button>
                    <button
                      type="button"
                      onClick={handleLogout}
                      className="flex w-full items-center gap-2 rounded-xl border border-border px-3 py-2 text-xs font-medium text-slate-300 hover:bg-canvas"
                    >
                      <LogOut className="h-4 w-4" />
                      <span>Cerrar sesión</span>
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Drawer lateral desplegable superpuesto */}
      <div
        className={`fixed inset-0 z-50 transition-opacity duration-200 ${
          open ? "pointer-events-auto opacity-100" : "pointer-events-none opacity-0"
        }`}
        aria-hidden={!open}
      >
        {/* Backdrop */}
        <div
          className="absolute inset-0 bg-black/60 backdrop-blur-[1px]"
          onClick={() => onOpenChange(false)}
        />

        {/* Panel lateral deslizante */}
        <aside
          className={`relative flex h-full w-72 max-w-[85vw] flex-col border-r border-border bg-surface shadow-2xl transition-transform duration-200 ease-out ${
            open ? "translate-x-0" : "-translate-x-full"
          }`}
        >
          {/* Cabecera del drawer */}
          <div className="flex items-center justify-between border-b border-border px-4 py-3.5">
            <div className="flex items-center gap-2.5">
              <img
                src="/logo.png"
                alt={BRANDING.appName}
                className="h-8 w-8 rounded-lg border border-border object-cover"
              />
              <div>
                <h1 className="text-sm font-bold tracking-tight text-text-primary">
                  {BRANDING.appName}
                </h1>
                <p className="text-[11px] text-text-muted">Centro de control TV</p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => onOpenChange(false)}
              title="Cerrar menú"
              aria-label="Cerrar menú"
              className="rounded-lg p-1.5 text-text-muted transition hover:bg-canvas hover:text-text-primary"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          {/* Perfil completo dentro del drawer */}
          <div className="border-b border-border px-4 py-3">
            <div className="flex items-center gap-3 rounded-xl border border-border/80 bg-canvas/70 px-3 py-2.5">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-full border border-border bg-surface-elevated text-accent">
                {auth.authenticated ? (
                  auth.avatar_url ? (
                    <img
                      src={auth.avatar_url}
                      alt={auth.display_name}
                      className="h-full w-full object-cover"
                    />
                  ) : (
                    <span className="text-xs font-semibold">{initials || "SH"}</span>
                  )
                ) : (
                  <User className="h-4 w-4 text-slate-300" />
                )}
              </div>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold text-text-primary">
                  {auth.authenticated ? auth.display_name : "Invitado"}
                </p>
                <p className="truncate text-xs text-text-muted">
                  {auth.authenticated ? auth.email || "Google Drive activo" : "Solo local"}
                </p>
              </div>
            </div>
          </div>

          {/* Navegación */}
          <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-3">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive =
                activeSection === item.id || (activeSection === "apps" && item.id === "dashboard");
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    onSelect(item.id);
                    onOpenChange(false);
                  }}
                  className={`flex w-full items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium transition ${
                    isActive
                      ? "bg-accent/15 text-accent ring-1 ring-accent/30"
                      : "text-text-secondary hover:bg-canvas/70 hover:text-text-primary"
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" />
                  <span className="truncate">{item.label}</span>
                </button>
              );
            })}
          </nav>

          {/* Pie de estado */}
          <div className="border-t border-border p-4">
            <div className="flex items-center justify-between rounded-xl bg-canvas/80 px-3 py-2 text-xs">
              <div className="flex items-center gap-2">
                <span
                  className={`h-2.5 w-2.5 rounded-full ${
                    backendConnected ? "bg-active shadow-[0_0_8px_#10B981]" : "bg-rose-500"
                  }`}
                />
                <span className="font-medium text-text-secondary">
                  {backendConnected ? "Motor local activo" : "Reconectando..."}
                </span>
              </div>
              <span className="text-[10px] text-text-muted">v{BRANDING.appVersion}</span>
            </div>
          </div>
        </aside>
      </div>
    </>
  );
}
