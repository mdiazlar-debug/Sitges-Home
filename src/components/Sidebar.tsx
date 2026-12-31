import { useEffect, useRef, useState } from "react";
import {
  CalendarClock,
  ChevronDown,
  Cloud,
  HardDrive,
  Home,
  Lightbulb,
  LogOut,
  Mic,
  Puzzle,
  RefreshCw,
  Settings,
  Smartphone,
  Tv,
  User,
} from "lucide-react";
import { BRANDING } from "../config/branding";
import type { AuthStatus, NavSection } from "../types/api";

interface SidebarProps {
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
  badge?: string;
}> = [
  { id: "dashboard", label: "Inicio", icon: Home },
  { id: "domotica", label: "Domótica", icon: Lightbulb, badge: "F3" },
  { id: "scenes", label: "Escenas y Horarios", icon: CalendarClock, badge: "F3" },
  { id: "voice_ai", label: "Voz e IAs", icon: Mic, badge: "F2" },
  { id: "fixtures", label: "Fixtures", icon: Puzzle },
  { id: "remote", label: "Remoto móvil", icon: Smartphone, badge: "F4" },
  { id: "settings", label: "Ajustes", icon: Settings },
];

export function Sidebar({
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

  const initials = auth.display_name
    .split(" ")
    .map((part) => part[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

  return (
    <aside className="flex h-full w-64 shrink-0 flex-col border-r border-border bg-surface">
      {/* Perfil de usuario / Modo Invitado arriba a la izquierda */}
      <div className="relative border-b border-border p-4" ref={popoverRef}>
        <button
          type="button"
          onClick={() => setProfileOpen((prev) => !prev)}
          className="flex w-full items-center gap-3 rounded-xl border border-border/80 bg-canvas/70 px-3 py-2.5 text-left transition hover:border-accent/60 hover:bg-canvas"
        >
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-border bg-surface-elevated text-accent">
            {auth.authenticated ? (
              auth.avatar_url ? (
                <img
                  src={auth.avatar_url}
                  alt={auth.display_name}
                  className="h-full w-full rounded-full object-cover"
                />
              ) : (
                <span className="text-sm font-semibold">{initials || "SH"}</span>
              )
            ) : (
              <User className="h-5 w-5 text-slate-300" />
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
          <ChevronDown
            className={`h-4 w-4 shrink-0 text-text-muted transition-transform ${
              profileOpen ? "rotate-180" : ""
            }`}
          />
        </button>

        {profileOpen && (
          <div className="absolute left-4 right-4 top-[4.75rem] z-40 rounded-2xl border border-border bg-surface-elevated p-4 shadow-2xl">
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
                    onClick={() => {
                      setProfileOpen(false);
                      onNotice(
                        `Respaldo local (${BRANDING.backupExtension}) estará disponible en Fase 4.`
                      );
                    }}
                    className="flex w-full items-center gap-2.5 rounded-xl border border-border bg-canvas/80 px-3 py-2 text-xs font-medium text-text-primary transition hover:border-accent/60"
                  >
                    <HardDrive className="h-4 w-4 text-accent" />
                    <span>Respaldo local</span>
                    <span className="ml-auto rounded bg-surface px-1.5 py-0.5 text-[10px] text-text-muted">
                      Fase 4
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setProfileOpen(false);
                      onNotice(
                        `Conexión opcional con Google Drive (${BRANDING.driveBackupFolder}) se habilitará en Fase 4.`
                      );
                    }}
                    className="flex w-full items-center gap-2.5 rounded-xl bg-accent/15 px-3 py-2 text-xs font-medium text-accent transition hover:bg-accent/25"
                  >
                    <Cloud className="h-4 w-4" />
                    <span>Conectar con Google Drive</span>
                    <span className="ml-auto rounded bg-canvas/60 px-1.5 py-0.5 text-[10px]">
                      Fase 4
                    </span>
                  </button>
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                <div>
                  <p className="text-sm font-semibold text-text-primary">{auth.display_name}</p>
                  <p className="truncate text-xs text-text-muted">{auth.email}</p>
                  <p className="mt-1 text-[11px] text-text-secondary">
                    Último respaldo: {auth.last_backup_at || "Sin respaldos todavía"}
                  </p>
                </div>
                <div className="space-y-1.5 pt-1">
                  <button
                    type="button"
                    onClick={() => {
                      setProfileOpen(false);
                      onNotice("Respaldo en Drive disponible en Fase 4.");
                    }}
                    className="flex w-full items-center gap-2 rounded-xl bg-accent/15 px-3 py-2 text-xs font-medium text-accent hover:bg-accent/25"
                  >
                    <RefreshCw className="h-4 w-4" />
                    <span>Respaldar ahora</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setProfileOpen(false);
                      onNotice("Cerrar sesión disponible en Fase 4.");
                    }}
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

      {/* Marca */}
      <div className="flex items-center gap-2.5 px-5 pb-2 pt-4">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent/15 text-accent">
          <Tv className="h-4 w-4" />
        </div>
        <div>
          <h1 className="text-sm font-bold tracking-tight text-text-primary">{BRANDING.appName}</h1>
          <p className="text-[11px] text-text-muted">Centro de control TV</p>
        </div>
      </div>

      {/* Navegación principal */}
      <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-3">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive =
            activeSection === item.id || (activeSection === "apps" && item.id === "dashboard");
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onSelect(item.id)}
              className={`flex w-full items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium transition ${
                isActive
                  ? "bg-accent/15 text-accent ring-1 ring-accent/30"
                  : "text-text-secondary hover:bg-canvas/70 hover:text-text-primary"
              }`}
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span className="truncate">{item.label}</span>
              {item.badge && (
                <span className="ml-auto rounded-md border border-border bg-canvas/80 px-1.5 py-0.5 text-[10px] font-medium text-text-muted">
                  {item.badge}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      {/* Estado del sidecar local */}
      <div className="border-t border-border p-4">
        <div className="flex items-center justify-between rounded-xl bg-canvas/80 px-3 py-2 text-xs">
          <div className="flex items-center gap-2">
            <span
              className={`h-2.5 w-2.5 rounded-full ${
                backendConnected ? "bg-active shadow-[0_0_8px_#10B981]" : "bg-amber-400"
              }`}
            />
            <span className="font-medium text-text-secondary">
              {backendConnected ? "Motor local activo" : "Reconectando..."}
            </span>
          </div>
          <span className="text-[11px] text-text-muted">v{BRANDING.appVersion}</span>
        </div>
      </div>
    </aside>
  );
}
