import { useCallback, useEffect, useState } from "react";
import { AppModal } from "./components/AppModal";
import { Sidebar } from "./components/Sidebar";
import { BRANDING } from "./config/branding";
import { AppsEditorPage } from "./pages/AppsEditorPage";
import { DashboardPage } from "./pages/DashboardPage";
import { FixturesPage } from "./pages/FixturesPage";
import { PlaceholderPage } from "./pages/PlaceholderPage";
import { SettingsPage } from "./pages/SettingsPage";
import { api, connectRealtimeSocket } from "./services/api";
import type {
  AuthStatus,
  DisplayConfig,
  FixtureInfo,
  LauncherApp,
  LauncherAppPayload,
  NavSection,
  SystemOverview,
} from "./types/api";

const DEFAULT_AUTH: AuthStatus = {
  authenticated: false,
  mode: "guest",
  provider: null,
  display_name: "Invitado",
  subtitle: "Solo local",
  email: null,
  avatar_url: null,
  last_backup_at: null,
  backup_extension: BRANDING.backupExtension,
  drive_backup_folder: BRANDING.driveBackupFolder,
};

export function App() {
  const [section, setSection] = useState<NavSection>("dashboard");
  const [overview, setOverview] = useState<SystemOverview | null>(null);
  const [apps, setApps] = useState<LauncherApp[]>([]);
  const [fixtures, setFixtures] = useState<FixtureInfo[]>([]);
  const [dataDir, setDataDir] = useState<string>("");
  const [backendConnected, setBackendConnected] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editingApp, setEditingApp] = useState<LauncherApp | null>(null);

  const showNotice = useCallback((message: string) => {
    setNotice(message);
    window.setTimeout(() => {
      setNotice((current) => (current === message ? null : current));
    }, 3500);
  }, []);

  const refreshAll = useCallback(async () => {
    try {
      const [ov, fixturesRes, cfgRes] = await Promise.all([
        api.getOverview(),
        api.listFixtures(),
        api.getConfig(),
      ]);
      setOverview(ov);
      setFixtures(fixturesRes.fixtures);
      setDataDir(cfgRes.data_dir);
      setBackendConnected(true);

      // Solo consultar el endpoint del lanzador si el fixture está activo (evita 503 cuando se desactiva)
      const launcherEnabled = fixturesRes.fixtures.some(
        (f) => f.id === "launcher" && f.enabled
      );
      if (launcherEnabled) {
        try {
          const appsRes = await api.listApps();
          setApps(appsRes.apps);
        } catch {
          // Si se desactivó entre ambas llamadas, no bloquear el resto de la UI
        }
      }
    } catch {
      setBackendConnected(false);
    }
  }, []);

  useEffect(() => {
    refreshAll();
    const disconnect = connectRealtimeSocket(
      (event, payload) => {
        if (event === "connected" && payload && typeof payload === "object") {
          setOverview(payload as SystemOverview);
        } else if (event === "fixture_updated" || event === "mic_state") {
          refreshAll();
        }
      },
      (connected) => {
        setBackendConnected(connected);
        if (connected) {
          refreshAll();
        }
      }
    );
    return disconnect;
  }, [refreshAll]);

  useEffect(() => {
    let unlistenMic: (() => void) | undefined;
    let unlistenKa: (() => void) | undefined;

    const bindTrayEvents = async () => {
      if (!("__TAURI_INTERNALS__" in window)) return;
      try {
        const { listen } = await import("@tauri-apps/api/event");
        unlistenMic = await listen("tray:toggle-mic", () => {
          setOverview((prev) => {
            const next = !(prev?.mic_muted ?? false);
            void api.setMicMute(next);
            return prev ? { ...prev, mic_muted: next } : prev;
          });
        });
        unlistenKa = await listen("tray:pause-keep-awake", () => {
          void api.setKeepAwake({ enabled: false }).then((status) => {
            setOverview((prev) => (prev ? { ...prev, keep_awake: status } : prev));
          });
        });
      } catch {
        // Ignorar fuera de Tauri
      }
    };
    bindTrayEvents();
    return () => {
      unlistenMic?.();
      unlistenKa?.();
    };
  }, []);

  const handleLaunchApp = async (app: LauncherApp) => {
    try {
      await api.launchApp(app.id);
      showNotice(`Abriendo ${app.name}...`);
    } catch (err) {
      showNotice(err instanceof Error ? err.message : "No se pudo abrir la aplicación.");
    }
  };

  const handleSaveApp = async (payload: LauncherAppPayload) => {
    if (editingApp) {
      await api.updateApp(editingApp.id, payload);
      showNotice(`"${payload.name}" actualizada.`);
    } else {
      await api.createApp(payload);
      showNotice(`"${payload.name}" agregada al lanzador.`);
    }
    const res = await api.listApps();
    setApps(res.apps);
  };

  const handleDeleteApp = async (app: LauncherApp) => {
    await api.deleteApp(app.id);
    const res = await api.listApps();
    setApps(res.apps);
    showNotice(`"${app.name}" eliminada.`);
  };

  const handleReorderApps = async (orderedIds: string[]) => {
    const res = await api.reorderApps(orderedIds);
    setApps(res.apps);
  };

  const handleMediaAction = async (
    action: "play_pause" | "next" | "previous" | "seek_backward" | "seek_forward" | "mute"
  ) => {
    try {
      await api.sendMediaAction(action);
    } catch (err) {
      showNotice(err instanceof Error ? err.message : "Error enviando comando multimedia.");
    }
  };

  const handleVolumeChange = async (level: number) => {
    try {
      const vol = await api.setVolume(level);
      setOverview((prev) => (prev ? { ...prev, volume: vol } : prev));
    } catch (err) {
      showNotice(err instanceof Error ? err.message : "Error cambiando volumen.");
    }
  };

  const handleToggleMute = async () => {
    if (!overview) return;
    const vol = await api.setMute(!overview.volume.muted);
    setOverview((prev) => (prev ? { ...prev, volume: vol } : prev));
  };

  const handleToggleKeepAwake = async () => {
    const nextEnabled = !overview?.keep_awake.enabled;
    const status = await api.setKeepAwake({
      enabled: nextEnabled,
      keep_display_on: overview?.keep_awake.keep_display_on ?? false,
      only_when_plugged_in: overview?.keep_awake.only_when_plugged_in ?? true,
    });
    setOverview((prev) => (prev ? { ...prev, keep_awake: status } : prev));
    showNotice(nextEnabled ? "Keep-Awake activado." : "Keep-Awake desactivado.");
  };

  const handleSaveKeepAwake = async (payload: {
    enabled: boolean;
    keep_display_on: boolean;
    only_when_plugged_in: boolean;
  }) => {
    const status = await api.setKeepAwake(payload);
    setOverview((prev) => (prev ? { ...prev, keep_awake: status } : prev));
    showNotice("Preferencias de Keep-Awake actualizadas.");
  };

  const handleToggleMicMute = async () => {
    const next = !(overview?.mic_muted ?? false);
    const res = await api.setMicMute(next);
    setOverview((prev) => (prev ? { ...prev, mic_muted: res.muted } : prev));
    showNotice(res.muted ? "Micrófono silenciado." : "Micrófono habilitado.");
  };

  const handleToggleFixture = async (fixtureId: string, enabled: boolean) => {
    await api.toggleFixture(fixtureId, enabled);
    const res = await api.listFixtures();
    setFixtures(res.fixtures);
    showNotice(`Fixture "${fixtureId}" ${enabled ? "activado" : "desactivado"}.`);
  };

  const handleRefreshMonitors = async () => {
    const res = await api.getMonitors();
    setOverview((prev) =>
      prev ? { ...prev, monitors: res.monitors, display_config: res.display_config } : prev
    );
    showNotice(`${res.monitors.length} pantalla(s) detectada(s).`);
  };

  const handleSaveDisplays = async (config: DisplayConfig) => {
    await api.updateDisplays(config);
    await refreshAll();
  };

  const handlePowerAction = async (action: "sleep" | "shutdown") => {
    await api.powerAction(action);
  };

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-canvas text-text-primary">
      <Sidebar
        activeSection={section}
        onSelect={setSection}
        auth={overview?.auth ?? DEFAULT_AUTH}
        backendConnected={backendConnected}
        onNotice={showNotice}
      />

      <main className="relative flex-1 overflow-y-auto p-6">
        {section === "dashboard" && (
          <DashboardPage
            overview={overview}
            apps={apps}
            onLaunchApp={handleLaunchApp}
            onOpenAppsEditor={() => setSection("apps")}
            onAddApp={() => {
              setEditingApp(null);
              setModalOpen(true);
            }}
            onMediaAction={handleMediaAction}
            onVolumeChange={handleVolumeChange}
            onToggleMute={handleToggleMute}
            onToggleKeepAwake={handleToggleKeepAwake}
            onToggleMicMute={handleToggleMicMute}
            onGoToSettings={() => setSection("settings")}
          />
        )}

        {section === "apps" && (
          <AppsEditorPage
            apps={apps}
            onBack={() => setSection("dashboard")}
            onAdd={() => {
              setEditingApp(null);
              setModalOpen(true);
            }}
            onEdit={(app) => {
              setEditingApp(app);
              setModalOpen(true);
            }}
            onDelete={handleDeleteApp}
            onReorder={handleReorderApps}
            onLaunch={handleLaunchApp}
          />
        )}

        {section === "fixtures" && (
          <FixturesPage fixtures={fixtures} onToggle={handleToggleFixture} />
        )}

        {section === "settings" && (
          <SettingsPage
            overview={overview}
            dataDir={dataDir}
            onRefreshMonitors={handleRefreshMonitors}
            onSaveDisplays={handleSaveDisplays}
            onSaveKeepAwake={handleSaveKeepAwake}
            onPowerAction={handlePowerAction}
            onNotice={showNotice}
          />
        )}

        {(section === "domotica" ||
          section === "scenes" ||
          section === "voice_ai" ||
          section === "remote") && <PlaceholderPage section={section} />}

        {/* Toast de estado */}
        {notice && (
          <div className="fixed bottom-5 right-5 z-50 rounded-xl border border-accent/40 bg-surface-elevated px-4 py-3 text-sm font-medium text-text-primary shadow-2xl">
            {notice}
          </div>
        )}
      </main>

      {modalOpen && (
        <AppModal
          initial={editingApp}
          onClose={() => setModalOpen(false)}
          onSave={handleSaveApp}
        />
      )}
    </div>
  );
}

export default App;
