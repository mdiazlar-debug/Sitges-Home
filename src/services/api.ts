import type {
  AuthStatus,
  DisplayConfig,
  FixtureInfo,
  KeepAwakeStatus,
  LauncherApp,
  LauncherAppPayload,
  MonitorInfo,
  SystemOverview,
  VolumeStatus,
} from "../types/api";

const API_BASE = import.meta.env.VITE_API_URL || "http://127.0.0.1:8765";
const WS_URL = import.meta.env.VITE_WS_URL || "ws://127.0.0.1:8765/ws";

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: {
      "Content-Type": "application/json",
      ...(options?.headers || {}),
    },
    ...options,
  });

  if (!response.ok) {
    let message = `Error HTTP ${response.status}`;
    try {
      const data = await response.json();
      if (data?.detail) message = String(data.detail);
    } catch {
      // ignore
    }
    throw new Error(message);
  }
  return response.json() as Promise<T>;
}

export const api = {
  getHealth: () => request<{ status: string; app: string; version: string; platform: string }>("/health"),
  getAuthStatus: () => request<AuthStatus>("/api/auth/status"),
  getOverview: () => request<SystemOverview>("/api/system/overview"),
  getConfig: () => request<{ config: Record<string, unknown>; data_dir: string }>("/api/config"),

  // Micrófono (placeholder de estado en Fase 1)
  setMicMute: (muted: boolean) =>
    request<{ muted: boolean }>("/api/system/mic-mute", {
      method: "POST",
      body: JSON.stringify({ muted }),
    }),

  // Fixtures
  listFixtures: () => request<{ fixtures: FixtureInfo[] }>("/api/fixtures"),
  toggleFixture: (fixtureId: string, enabled: boolean) =>
    request<{ fixture: FixtureInfo }>(`/api/fixtures/${fixtureId}/toggle`, {
      method: "POST",
      body: JSON.stringify({ enabled }),
    }),

  // Launcher
  listApps: () => request<{ apps: LauncherApp[] }>("/api/fixtures/launcher/apps"),
  createApp: (payload: LauncherAppPayload) =>
    request<{ app: LauncherApp }>("/api/fixtures/launcher/apps", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateApp: (appId: string, payload: Partial<LauncherAppPayload>) =>
    request<{ app: LauncherApp }>(`/api/fixtures/launcher/apps/${appId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  deleteApp: (appId: string) =>
    request<{ deleted: string }>(`/api/fixtures/launcher/apps/${appId}`, {
      method: "DELETE",
    }),
  reorderApps: (ordered_ids: string[]) =>
    request<{ apps: LauncherApp[] }>("/api/fixtures/launcher/apps/reorder", {
      method: "POST",
      body: JSON.stringify({ ordered_ids }),
    }),
  launchApp: (appId: string) =>
    request<{ app: LauncherApp; result: Record<string, unknown> }>(
      `/api/fixtures/launcher/apps/${appId}/launch`,
      { method: "POST" }
    ),

  // Media keys
  sendMediaAction: (
    action: "play_pause" | "next" | "previous" | "stop" | "mute" | "seek_backward" | "seek_forward"
  ) =>
    request<{ ok: boolean; action: string }>("/api/fixtures/media_keys/action", {
      method: "POST",
      body: JSON.stringify({ action }),
    }),

  // System PC
  setVolume: (level: number) =>
    request<VolumeStatus>("/api/fixtures/system_pc/volume", {
      method: "POST",
      body: JSON.stringify({ level }),
    }),
  setMute: (muted: boolean) =>
    request<VolumeStatus>("/api/fixtures/system_pc/mute", {
      method: "POST",
      body: JSON.stringify({ muted }),
    }),
  setKeepAwake: (payload: {
    enabled: boolean;
    keep_display_on?: boolean;
    only_when_plugged_in?: boolean;
  }) =>
    request<KeepAwakeStatus>("/api/fixtures/system_pc/keep-awake", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getMonitors: () =>
    request<{ monitors: MonitorInfo[]; display_config: DisplayConfig }>("/api/fixtures/system_pc/monitors"),
  updateDisplays: (payload: DisplayConfig) =>
    request<{ display_config: DisplayConfig; monitors: MonitorInfo[] }>("/api/fixtures/system_pc/displays", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  powerAction: (action: "sleep" | "shutdown" | "cancel_shutdown") =>
    request<{ ok: boolean }>("/api/fixtures/system_pc/power", {
      method: "POST",
      body: JSON.stringify({ action }),
    }),
};

export function connectRealtimeSocket(
  onEvent: (event: string, payload: unknown) => void,
  onStatusChange: (connected: boolean) => void
): () => void {
  let ws: WebSocket | null = null;
  let closed = false;
  let retryTimer: number | null = null;

  const connect = () => {
    if (closed) return;
    try {
      ws = new WebSocket(WS_URL);
      ws.onopen = () => onStatusChange(true);
      ws.onclose = () => {
        onStatusChange(false);
        if (!closed) {
          retryTimer = window.setTimeout(connect, 2500);
        }
      };
      ws.onerror = () => {
        ws?.close();
      };
      ws.onmessage = (evt) => {
        try {
          const parsed = JSON.parse(evt.data);
          if (parsed?.event) {
            onEvent(parsed.event, parsed.payload);
          }
        } catch {
          // ignore malformed messages
        }
      };
    } catch {
      onStatusChange(false);
      retryTimer = window.setTimeout(connect, 2500);
    }
  };

  connect();

  return () => {
    closed = true;
    if (retryTimer !== null) window.clearTimeout(retryTimer);
    ws?.close();
  };
}
