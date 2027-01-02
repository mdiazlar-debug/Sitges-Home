import { useCallback, useEffect, useRef, useState } from "react";
import { AppModal } from "./components/AppModal";
import { OllamaGuideModal } from "./components/OllamaGuideModal";
import { PersistentHeader } from "./components/PersistentHeader";
import { Sidebar } from "./components/Sidebar";
import { BRANDING } from "./config/branding";
import { AppsEditorPage } from "./pages/AppsEditorPage";
import { DashboardPage } from "./pages/DashboardPage";
import { DomoticsPage } from "./pages/DomoticsPage";
import { FixturesPage } from "./pages/FixturesPage";
import { MobileRemotePage } from "./pages/MobileRemotePage";
import { PresencePage } from "./pages/PresencePage";
import { RadioAmbientPage } from "./pages/RadioAmbientPage";
import { ScenesSchedulesPage } from "./pages/ScenesSchedulesPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SharePage } from "./pages/SharePage";
import { VoiceAiPage } from "./pages/VoiceAiPage";
import { ambientAudioEngine } from "./services/ambientAudio";
import { api, connectRealtimeSocket } from "./services/api";
import type {
  AuthStatus,
  DisplayConfig,
  FixtureInfo,
  LauncherApp,
  LauncherAppPayload,
  NavSection,
  OllamaSuggestion,
  RadioPlaybackState,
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
  const [sidebarOpen, setSidebarOpen] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("sitges_sidebar_open") === "true";
    } catch {
      return false;
    }
  });
  const [overview, setOverview] = useState<SystemOverview | null>(null);
  const [apps, setApps] = useState<LauncherApp[]>([]);
  const [fixtures, setFixtures] = useState<FixtureInfo[]>([]);
  const [dataDir, setDataDir] = useState<string>("");
  const [backendConnected, setBackendConnected] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [shareVersion, setShareVersion] = useState(0);
  const [radioState, setRadioState] = useState<RadioPlaybackState | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editingApp, setEditingApp] = useState<LauncherApp | null>(null);
  const [ollamaModal, setOllamaModal] = useState<OllamaSuggestion | null>(null);
  const ollamaDismissedRef = useRef(false);
  const [modelProgress, setModelProgress] = useState<
    Record<string, { status: string; progress: number; error?: string | null }>
  >({});
  const overviewRef = useRef<SystemOverview | null>(null);
  const overlayHideTimerRef = useRef<number | null>(null);

  useEffect(() => {
    overviewRef.current = overview;
    if (!overview || !("__TAURI_INTERNALS__" in window)) return;
    const listening = Boolean(overview.voice?.running);
    const micMuted = Boolean(overview.mic_muted);
    const keepAwake = Boolean(overview.keep_awake?.enabled);
    const wake = overview.voice?.wake_word || "sitges";
    const tooltip = micMuted
      ? "Sitges Home · Mic silenciado"
      : listening
        ? `Sitges Home · Escuchando "${wake}"`
        : "Sitges Home · Voz en pausa";
    void import("@tauri-apps/api/core").then(({ invoke }) => {
      void invoke("update_tray_state", { listening, micMuted, keepAwake, tooltip });
    });
  }, [overview]);

  const resolveOverlayMonitor = useCallback((overrideMonitorId?: string | null) => {
    const ov = overviewRef.current;
    if (!ov || !ov.monitors.length) return null;
    if (overrideMonitorId) {
      const found = ov.monitors.find((m) => m.id === overrideMonitorId);
      if (found) return found;
    }
    const overlayId = ov.display_config?.overlay_monitor_id;
    const tvId = ov.display_config?.tv_monitor_id;
    if (overlayId) {
      const found = ov.monitors.find((m) => m.id === overlayId);
      if (found) return found;
    }
    if (tvId) {
      const found = ov.monitors.find((m) => m.id === tvId);
      if (found) return found;
    }
    return ov.tv_monitor || ov.monitors.find((m) => !m.is_primary) || ov.monitors[0];
  }, []);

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
      api
        .getRadioStatus()
        .then((r) => {
          setRadioState(r.state);
          ambientAudioEngine.syncFromServerState(r.state);
        })
        .catch(() => {});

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
        } else if (event === "radio_state" && payload && typeof payload === "object") {
          const rs = payload as RadioPlaybackState;
          setRadioState(rs);
          ambientAudioEngine.syncFromServerState(rs);
        } else if (event === "share_updated" && payload && typeof payload === "object") {
          setShareVersion((v) => v + 1);
          const sp = payload as { action?: string; item?: { sender_name?: string; target_name?: string; kind?: string; original_name?: string } };
          if (sp.action === "created" && sp.item) {
            const myName = (() => {
              try {
                return (window.localStorage.getItem("sitges_share_device_name") || "Sitges PC").trim().toLowerCase();
              } catch {
                return "sitges pc";
              }
            })();
            const sender = (sp.item.sender_name || "").trim();
            const target = (sp.item.target_name || "Todos").trim();
            if (sender.toLowerCase() !== myName && (target.toLowerCase() === myName || target.toLowerCase() === "todos")) {
              const label = sp.item.kind === "file" ? sp.item.original_name || "un archivo" : "una nota";
              showNotice(`${sender || "Otro equipo"} compartió ${label}`);
            }
          }
        } else if (event === "model_download" && payload && typeof payload === "object") {
          const p = payload as { model_id?: string; status?: string; progress?: number; error?: string | null };
          if (p.model_id) {
            setModelProgress((prev) => ({
              ...prev,
              [p.model_id!]: {
                status: p.status || "downloading",
                progress: p.progress ?? 0,
                error: p.error ?? null,
              },
            }));
          }
        } else if (event === "voice_state" && payload && typeof payload === "object") {
          const p = payload as {
            state?: string;
            speaking?: boolean;
            terminal?: boolean;
            auto_hide_seconds?: number;
            overlay_test?: boolean;
            preview_monitor_id?: string | null;
            preview_position?: string | null;
          };
          if ("__TAURI_INTERNALS__" in window && p.state) {
            const visibleStates = new Set([
              "wake_detected",
              "recording",
              "transcribing",
              "thinking",
              "speaking",
              "confirm_pending",
              "error",
              "response",
            ]);
            const hiddenStates = new Set(["idle", "model_missing", "listening", "muted"]);

            if (overlayHideTimerRef.current !== null) {
              window.clearTimeout(overlayHideTimerRef.current);
              overlayHideTimerRef.current = null;
            }

            if (visibleStates.has(p.state) || p.overlay_test) {
              const target = resolveOverlayMonitor(p.preview_monitor_id);
              const position =
                p.preview_position ||
                overviewRef.current?.display_config?.overlay_position ||
                "top_center";
              void import("@tauri-apps/api/core").then(({ invoke }) => {
                void invoke("set_voice_overlay", {
                  visible: true,
                  monitorX: target?.x,
                  monitorY: target?.y,
                  monitorWidth: target?.width,
                  monitorHeight: target?.height,
                  position,
                });
              });

              if ((p.state === "error" || p.state === "response" || p.terminal || p.overlay_test) && !p.speaking) {
                const secs = Math.max(
                  2,
                  Number(
                    p.auto_hide_seconds ??
                      overviewRef.current?.voice?.config?.overlay_auto_hide_seconds ??
                      6
                  )
                );
                overlayHideTimerRef.current = window.setTimeout(() => {
                  void import("@tauri-apps/api/core").then(({ invoke }) => {
                    void invoke("set_voice_overlay", { visible: false });
                  });
                }, secs * 1000);
              }
            } else if (hiddenStates.has(p.state)) {
              void import("@tauri-apps/api/core").then(({ invoke }) => {
                void invoke("set_voice_overlay", { visible: false });
              });
            }
          }
          // En vista previa del overlay no refrescar overview para no pisar borradores sin guardar en Ajustes
          if (!p.overlay_test) {
            refreshAll();
          }
        } else if (event === "ai_notice" && payload && typeof payload === "object") {
          const p = payload as {
            type?: string;
            message?: string;
            ollama_suggestion?: OllamaSuggestion;
          };
          if (p.message) {
            showNotice(p.message);
          }
          if (p.type === "ollama_suggestion" && p.ollama_suggestion && !ollamaDismissedRef.current) {
            setOllamaModal(p.ollama_suggestion);
          }
        } else if (
          event === "fixture_updated" ||
          event === "mic_state" ||
          event === "timers_updated" ||
          event === "scene_executed" ||
          event === "auth_updated"
        ) {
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
    let unlistenListen: (() => void) | undefined;
    let unlistenMic: (() => void) | undefined;
    let unlistenKa: (() => void) | undefined;

    const bindTrayEvents = async () => {
      if (!("__TAURI_INTERNALS__" in window)) return;
      try {
        const { listen } = await import("@tauri-apps/api/event");
        unlistenListen = await listen("tray:toggle-listen", () => {
          const isRunning = Boolean(overviewRef.current?.voice?.running);
          void (isRunning ? api.stopVoice() : api.startVoice()).then(() => refreshAll());
        });
        unlistenMic = await listen("tray:toggle-mic", () => {
          const next = !(overviewRef.current?.mic_muted ?? false);
          void api.setMicMute(next).then(() => refreshAll());
        });
        unlistenKa = await listen("tray:toggle-keep-awake", () => {
          const next = !(overviewRef.current?.keep_awake?.enabled ?? false);
          void api.setKeepAwake({ enabled: next }).then(() => refreshAll());
        });
      } catch {
        // Ignorar fuera de Tauri
      }
    };
    bindTrayEvents();
    return () => {
      unlistenListen?.();
      unlistenMic?.();
      unlistenKa?.();
    };
  }, [refreshAll]);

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
      const res = await api.sendMediaAction(action);
      if (!res.ok && res.error) {
        showNotice(res.error);
      }
      refreshAll();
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

  const handleToggleVoiceListening = async () => {
    if (overview?.voice?.running) {
      await api.stopVoice();
      showNotice("Escucha continua detenida.");
    } else {
      const res = await api.startVoice();
      showNotice(res.ok ? "Escucha continua activada." : res.error || "Descargá primero el modelo Vosk.");
    }
    await refreshAll();
  };

  const handlePushToTalkFromDashboard = async () => {
    if (overview?.voice?.state === "recording") {
      await api.pttStop();
    } else {
      try {
        await api.pttStart();
      } catch (err) {
        showNotice(err instanceof Error ? err.message : "Error abriendo micrófono.");
      }
    }
  };

  const handleRunQuickScene = async (sceneId: string) => {
    const res = await api.runScene(sceneId);
    showNotice(res.ok ? `Escena "${res.scene}" ejecutada.` : res.error || "Error ejecutando escena.");
    await refreshAll();
  };

  const handleQuickDomoticsToggle = async (provider: string, id: string, on: boolean) => {
    try {
      let res: { ok: boolean; error?: string } = { ok: true };
      if (provider === "tuya_lan") res = await api.tuyaPower(id, on);
      else if (provider === "sonoff_lan") res = await api.sonoffPower(id, on);
      else if (provider === "wake_on_lan" && on) res = await api.wolWake(id);
      else if (provider === "home_assistant") res = await api.haEntityAction(id, on ? "turn_on" : "turn_off");
      showNotice(res.ok ? (on ? "Encendido." : "Apagado.") : res.error || "No se pudo ejecutar la acción.");
      await refreshAll();
    } catch (err) {
      showNotice(err instanceof Error ? err.message : "Error controlando dispositivo.");
    }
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

  const handleSidebarOpenChange = useCallback((next: boolean) => {
    setSidebarOpen(next);
    try {
      window.localStorage.setItem("sitges_sidebar_open", String(next));
    } catch {
      // ignore
    }
  }, []);

  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-canvas text-text-primary">
      <Sidebar
        open={sidebarOpen}
        onOpenChange={handleSidebarOpenChange}
        activeSection={section}
        onSelect={setSection}
        auth={overview?.auth ?? DEFAULT_AUTH}
        backendConnected={backendConnected}
        onNotice={showNotice}
      />

      <main className="relative flex-1 overflow-y-auto px-5 py-4 xl:p-6">
        <div className="mx-auto mb-4 max-w-[1440px]">
          <PersistentHeader
            overview={overview}
            compact={section !== "dashboard"}
            onToggleVoiceListening={handleToggleVoiceListening}
            onPushToTalk={handlePushToTalkFromDashboard}
            onToggleMicMute={handleToggleMicMute}
            onGoToSettings={() => setSection("settings")}
            onGoToVoice={() => setSection("voice_ai")}
            onNotice={showNotice}
          />
        </div>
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
            onToggleVoiceListening={handleToggleVoiceListening}
            onPushToTalk={handlePushToTalkFromDashboard}
            onRunQuickScene={handleRunQuickScene}
            onQuickDomoticsToggle={handleQuickDomoticsToggle}
            onGoToSettings={() => setSection("settings")}
            onGoToVoice={() => setSection("voice_ai")}
            onGoToDomotica={() => setSection("domotica")}
            onGoToScenes={() => setSection("scenes")}
            onGoToRadio={() => setSection("radio")}
            radioState={radioState}
            onRadioStateChange={(st) => {
              setRadioState(st);
              ambientAudioEngine.syncFromServerState(st);
            }}
            onNotice={showNotice}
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

        {section === "domotica" && (
          <DomoticsPage onNotice={showNotice} onRefreshGlobal={refreshAll} />
        )}

        {section === "scenes" && (
          <ScenesSchedulesPage onNotice={showNotice} onRefreshGlobal={refreshAll} />
        )}

        {section === "presence" && <PresencePage onNotice={showNotice} />}

        {section === "radio" && (
          <RadioAmbientPage
            radioState={radioState}
            onRadioStateChange={(st) => {
              setRadioState(st);
              ambientAudioEngine.syncFromServerState(st);
            }}
            onNotice={showNotice}
          />
        )}

        {section === "voice_ai" && (
          <VoiceAiPage
            voiceStatus={overview?.voice ?? null}
            modelProgress={modelProgress}
            onRefreshGlobal={refreshAll}
            onNotice={showNotice}
          />
        )}

        {section === "remote" && <MobileRemotePage onNotice={showNotice} />}

        {section === "share" && <SharePage shareVersion={shareVersion} onNotice={showNotice} />}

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

      {ollamaModal && (
        <OllamaGuideModal
          suggestion={ollamaModal}
          onClose={() => setOllamaModal(null)}
          onDismissSession={() => {
            ollamaDismissedRef.current = true;
            setOllamaModal(null);
          }}
          onNotice={showNotice}
        />
      )}
    </div>
  );
}

export default App;
