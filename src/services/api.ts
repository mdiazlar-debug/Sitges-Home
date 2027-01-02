import type {
  AdvancedDevice,
  AdvancedDeviceAction,
  AIModelOption,
  AIProviderInfo,
  AIProvidersResponse,
  AuthStatus,
  BackupPreviewResponse,
  BackupRestoreMode,
  BackupRestoreResponse,
  BackupRestoreSections,
  ConditionalRule,
  DisplayConfig,
  DriveBackupFile,
  FixtureInfo,
  GoogleAuthStatus,
  KeepAwakeStatus,
  LauncherApp,
  LauncherAppPayload,
  LocationConfig,
  LoggingStatus,
  MediaSessionInfo,
  MicrophoneInfo,
  MonitorInfo,
  OllamaSuggestion,
  PresenceConfig,
  PresenceDevice,
  PresenceStatus,
  RadioBrowserStation,
  RadioPlaybackState,
  RadioStation,
  RadioStatusResponse,
  RadioTagItem,
  RemoteStatus,
  RouterTestResult,
  SceneItem,
  ScheduleItem,
  ShareItem,
  ShareListResponse,
  ShareSettings,
  SolarInfo,
  StopwatchLogItem,
  StopwatchStatus,
  SystemOverview,
  TimerItem,
  TtsVoicesResponse,
  TvCatalogResponse,
  TvRemoteConfig,
  VacuumDevice,
  VoiceConfig,
  VoiceModelInfo,
  VoiceStatus,
  VolumeStatus,
  WakeWordValidation,
  WeatherInfo,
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
  getWeather: (refresh = false) =>
    request<WeatherInfo>(`/api/system/weather?refresh=${refresh}`),
  getConfig: () => request<{ config: Record<string, unknown>; data_dir: string }>("/api/config"),

  // Micrófono (placeholder de estado en Fase 1)
  setMicMute: (muted: boolean) =>
    request<{ muted: boolean }>("/api/system/mic-mute", {
      method: "POST",
      body: JSON.stringify({ muted }),
    }),
  openExternalUrl: (url: string) =>
    request<{ ok: boolean; url: string; error?: string }>("/api/system/open-url", {
      method: "POST",
      body: JSON.stringify({ url }),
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
  fetchAppIcon: (url: string) =>
    request<{ ok: boolean; filename: string; url: string }>("/api/fixtures/launcher/fetch-icon", {
      method: "POST",
      body: JSON.stringify({ url }),
    }),
  uploadAppIcon: async (file: File): Promise<{ ok: boolean; filename: string; url: string }> => {
    const resp = await fetch(`${API_BASE}/api/fixtures/launcher/upload-icon`, {
      method: "POST",
      headers: { "Content-Type": file.type || "application/octet-stream" },
      body: file,
    });
    if (!resp.ok) {
      let msg = `Error HTTP ${resp.status}`;
      try {
        const j = await resp.json();
        if (j?.detail) msg = String(j.detail);
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    return (await resp.json()) as { ok: boolean; filename: string; url: string };
  },
  getAppIconUrl: (filename: string) =>
    `${API_BASE}/api/fixtures/launcher/icons/${encodeURIComponent(filename)}`,

  // Media keys + Windows SMTC
  getMediaSession: () => request<MediaSessionInfo>("/api/fixtures/media_keys/session"),
  sendMediaAction: (
    action: "play_pause" | "next" | "previous" | "stop" | "mute" | "seek_backward" | "seek_forward"
  ) =>
    request<{ ok: boolean; action: string; method?: string; error?: string }>(
      "/api/fixtures/media_keys/action",
      {
        method: "POST",
        body: JSON.stringify({ action }),
      }
    ),
  sendMediaSeek: (seconds: number) =>
    request<{ ok: boolean; seconds: number; method?: string; error?: string }>(
      "/api/fixtures/media_keys/seek",
      {
        method: "POST",
        body: JSON.stringify({ seconds }),
      }
    ),

  // Phase 2: Models, Voice, TTS, Router & Multi-AI BYOK
  listVoiceModels: () => request<{ models: VoiceModelInfo[]; models_dir: string }>("/api/voice/models"),
  downloadVoiceModel: (modelId: string) =>
    request<Record<string, unknown>>(`/api/voice/models/${modelId}/download`, { method: "POST" }),
  cancelVoiceModel: (modelId: string) =>
    request<Record<string, unknown>>(`/api/voice/models/${modelId}/cancel`, { method: "POST" }),
  deleteVoiceModel: (modelId: string) =>
    request<Record<string, unknown>>(`/api/voice/models/${modelId}`, { method: "DELETE" }),

  getVoiceStatus: () => request<VoiceStatus>("/api/voice/status"),
  listMicrophones: () => request<{ microphones: MicrophoneInfo[] }>("/api/voice/microphones"),
  updateVoiceConfig: (updates: Partial<VoiceConfig>) =>
    request<{ config: VoiceConfig; status: VoiceStatus }>("/api/voice/config", {
      method: "PATCH",
      body: JSON.stringify(updates),
    }),
  validateWakeWord: (phrase: string) =>
    request<WakeWordValidation>("/api/voice/validate-wake-word", {
      method: "POST",
      body: JSON.stringify({ phrase }),
    }),
  startVoice: () => request<{ ok: boolean; state?: string; error?: string }>("/api/voice/start", { method: "POST" }),
  stopVoice: () => request<{ ok: boolean; state?: string }>("/api/voice/stop", { method: "POST" }),
  startWakeTest: () => request<{ active: boolean; hits: number; target: number }>("/api/voice/wake-test/start", { method: "POST" }),
  stopWakeTest: () => request<{ active: boolean; hits: number; target: number }>("/api/voice/wake-test/stop", { method: "POST" }),
  pttStart: () => request<{ ok: boolean; recording: boolean }>("/api/voice/push-to-talk/start", { method: "POST" }),
  pttStop: () =>
    request<{ ok: boolean; transcript?: string; result?: RouterTestResult; error?: string }>(
      "/api/voice/push-to-talk/stop",
      { method: "POST" }
    ),
  stopSpeaking: (reason = "button") =>
    request<{ ok: boolean; stopped: boolean }>("/api/voice/stop-speaking", {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),

  getTtsVoices: () => request<TtsVoicesResponse>("/api/voice/tts/voices"),
  testOverlayPosition: (payload?: { monitor_id?: string | null; overlay_position?: string | null }) =>
    request<{ ok: boolean; auto_hide_seconds: number }>("/api/voice/overlay/test", {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    }),
  testTts: (payload: { text?: string; preset?: string; rate?: number }) =>
    request<{ ok: boolean; voice?: string; rate?: string; error?: string }>("/api/voice/tts/test", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getRouterReference: () =>
    request<{ commands: Array<{ category: string; examples: string[]; action: string }> }>(
      "/api/router/reference"
    ),
  testRouter: (text: string, simulate = true) =>
    request<RouterTestResult>("/api/router/test", {
      method: "POST",
      body: JSON.stringify({ text, simulate }),
    }),
  confirmShutdown: (confirmed: boolean) =>
    request<RouterTestResult>("/api/router/confirm-shutdown", {
      method: "POST",
      body: JSON.stringify({ confirmed }),
    }),

  listAiProviders: () => request<AIProvidersResponse>("/api/ai/providers"),
  updateAiProvider: (providerId: string, updates: Partial<AIProviderInfo>) =>
    request<{ provider: AIProviderInfo }>(`/api/ai/providers/${providerId}`, {
      method: "PATCH",
      body: JSON.stringify(updates),
    }),
  setAiProviderKey: (providerId: string, api_key: string) =>
    request<{ ok: boolean; provider: AIProviderInfo }>(`/api/ai/providers/${providerId}/key`, {
      method: "PUT",
      body: JSON.stringify({ api_key }),
    }),
  deleteAiProviderKey: (providerId: string) =>
    request<{ ok: boolean; provider: AIProviderInfo }>(`/api/ai/providers/${providerId}/key`, {
      method: "DELETE",
    }),
  testAiProvider: (providerId: string) =>
    request<{ ok: boolean; text?: string; error?: string; latency_ms?: number }>(
      `/api/ai/providers/${providerId}/test`,
      { method: "POST" }
    ),
  setDefaultAiProvider: (provider_id: string) =>
    request<{ default_provider: string }>("/api/ai/default", {
      method: "PUT",
      body: JSON.stringify({ provider_id }),
    }),
  setAiPrefixes: (prefixes: string[]) =>
    request<{ explicit_prefixes: string[] }>("/api/ai/prefixes", {
      method: "PUT",
      body: JSON.stringify({ prefixes }),
    }),
  refreshAiModels: (providerId: string) =>
    request<{
      ok: boolean;
      provider_id: string;
      source: "live" | "cache" | "fallback";
      updated_at?: string | null;
      models: AIModelOption[];
      error?: string;
    }>(`/api/ai/providers/${providerId}/models/refresh`, { method: "POST" }),
  retryAiProvider: (providerId: string) =>
    request<{ ok: boolean; provider: AIProviderInfo }>(`/api/ai/providers/${providerId}/retry`, {
      method: "POST",
    }),
  setAiPriority: (order: string[]) =>
    request<{ priority_order: string[] }>("/api/ai/priority", {
      method: "PUT",
      body: JSON.stringify({ order }),
    }),
  setAiFallbackSettings: (payload: { auto_fallback?: boolean; fallback_tts_notice?: boolean }) =>
    request<{ auto_fallback: boolean; fallback_tts_notice: boolean }>("/api/ai/fallback", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  setLayer1OverlayColor: (color: string) =>
    request<{ overlay_color_layer1: string }>("/api/ai/overlay-color/layer1", {
      method: "PUT",
      body: JSON.stringify({ color }),
    }),
  getOllamaStatus: () => request<OllamaSuggestion>("/api/ai/ollama/status"),

  // Phase 3: Location, Domotics, Scenes, Schedules & Timers
  updateLocation: (loc: LocationConfig) =>
    request<{ section: string; value: LocationConfig }>("/api/config/location", {
      method: "PATCH",
      body: JSON.stringify(loc),
    }),

  // Tuya LAN
  listTuyaDevices: () => request<{ devices: Array<Record<string, unknown>> }>("/api/fixtures/tuya_lan/devices"),
  createTuyaDevice: (payload: Record<string, unknown>) =>
    request<{ device: Record<string, unknown> }>("/api/fixtures/tuya_lan/devices", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateTuyaDevice: (id: string, payload: Record<string, unknown>) =>
    request<{ device: Record<string, unknown> }>(`/api/fixtures/tuya_lan/devices/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  importTuyaJson: (devices: Array<Record<string, unknown>>) =>
    request<{ ok: boolean; imported: number }>("/api/fixtures/tuya_lan/import-json", {
      method: "POST",
      body: JSON.stringify({ devices }),
    }),
  smartlifeStatus: () =>
    request<{ linked: boolean; user_code: string | null; mode_note: string }>(
      "/api/fixtures/tuya_lan/smartlife/status"
    ),
  smartlifeQrStart: (user_code: string, client_id?: string) =>
    request<{ ok: boolean; token?: string; qr_svg?: string; message?: string; error?: string }>(
      "/api/fixtures/tuya_lan/smartlife/qr/start",
      { method: "POST", body: JSON.stringify({ user_code, client_id: client_id || null }) }
    ),
  smartlifeQrPoll: (token: string, user_code: string, client_id?: string) =>
    request<{ ok: boolean; linked: boolean; imported?: number; message?: string; error?: string }>(
      "/api/fixtures/tuya_lan/smartlife/qr/poll",
      { method: "POST", body: JSON.stringify({ token, user_code, client_id: client_id || null }) }
    ),
  smartlifeSync: () =>
    request<{ ok: boolean; imported?: number; devices?: Array<Record<string, unknown>>; error?: string }>(
      "/api/fixtures/tuya_lan/smartlife/sync",
      { method: "POST" }
    ),
  smartlifeRefresh: () =>
    request<{ ok: boolean; imported?: number; devices?: Array<Record<string, unknown>>; error?: string }>(
      "/api/fixtures/tuya_lan/smartlife/refresh",
      { method: "POST" }
    ),
  smartlifeUnlink: () =>
    request<{ ok: boolean; linked: boolean }>("/api/fixtures/tuya_lan/smartlife/unlink", {
      method: "DELETE",
    }),
  deleteTuyaDevice: (id: string) =>
    request<{ deleted: string }>(`/api/fixtures/tuya_lan/devices/${id}`, { method: "DELETE" }),
  tuyaPower: (id: string, on: boolean) =>
    request<{ ok: boolean; error?: string }>(`/api/fixtures/tuya_lan/devices/${id}/power`, {
      method: "POST",
      body: JSON.stringify({ on }),
    }),
  tuyaBrightness: (id: string, level: number) =>
    request<{ ok: boolean; error?: string }>(`/api/fixtures/tuya_lan/devices/${id}/brightness`, {
      method: "POST",
      body: JSON.stringify({ level }),
    }),
  tuyaScan: () =>
    request<{ ok: boolean; found: Array<Record<string, unknown>>; error?: string }>(
      "/api/fixtures/tuya_lan/scan",
      { method: "POST" }
    ),

  // Robot Vacuums (Tuya category `sd`)
  listVacuums: (refresh = false) =>
    request<{ vacuums: VacuumDevice[] }>(`/api/domotics/vacuums?refresh=${refresh ? "true" : "false"}`),
  sendVacuumCommand: (deviceId: string, code: string, value: unknown) =>
    request<{
      ok: boolean;
      id: string;
      name: string;
      code: string;
      value: unknown;
      vacuum?: VacuumDevice;
      error?: string | null;
    }>(`/api/domotics/vacuums/${encodeURIComponent(deviceId)}/command`, {
      method: "POST",
      body: JSON.stringify({ code, value }),
    }),

  // Generic Advanced Domotics Devices ("Otros dispositivos")
  listAdvancedDevices: (refresh = false, onlyDashboard = false) =>
    request<{ devices: AdvancedDevice[] }>(
      `/api/domotics/advanced-devices?refresh=${refresh ? "true" : "false"}&only_dashboard=${onlyDashboard ? "true" : "false"}`
    ),
  saveAdvancedDeviceConfig: (
    deviceId: string,
    payload: {
      display_name?: string;
      actions?: AdvancedDeviceAction[];
      show_on_dashboard?: boolean;
      show_on_remote?: boolean;
    }
  ) =>
    request<{ ok: boolean; device: AdvancedDevice }>(
      `/api/domotics/advanced-devices/${encodeURIComponent(deviceId)}/config`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      }
    ),
  executeAdvancedDeviceAction: (deviceId: string, code: string, value: unknown) =>
    request<{
      ok: boolean;
      id: string;
      name: string;
      code: string;
      value: unknown;
      device?: AdvancedDevice;
      error?: string | null;
    }>(`/api/domotics/advanced-devices/${encodeURIComponent(deviceId)}/action`, {
      method: "POST",
      body: JSON.stringify({ code, value }),
    }),

  // Sonoff LAN
  listSonoffDevices: () => request<{ devices: Array<Record<string, unknown>> }>("/api/fixtures/sonoff_lan/devices"),
  createSonoffDevice: (payload: Record<string, unknown>) =>
    request<{ device: Record<string, unknown> }>("/api/fixtures/sonoff_lan/devices", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteSonoffDevice: (id: string) =>
    request<{ deleted: string }>(`/api/fixtures/sonoff_lan/devices/${id}`, { method: "DELETE" }),
  sonoffPower: (id: string, on: boolean) =>
    request<{ ok: boolean; error?: string }>(`/api/fixtures/sonoff_lan/devices/${id}/power`, {
      method: "POST",
      body: JSON.stringify({ on }),
    }),

  // Android TV / TCL
  getAndroidTvCatalog: () => request<TvCatalogResponse>("/api/fixtures/android_tv/catalog"),
  listAndroidTvs: () => request<{ tvs: Array<Record<string, unknown>> }>("/api/fixtures/android_tv/tvs"),
  createAndroidTv: (payload: Record<string, unknown>) =>
    request<{ tv: Record<string, unknown> }>("/api/fixtures/android_tv/tvs", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateAndroidTvRemoteConfig: (id: string, payload: Partial<TvRemoteConfig>) =>
    request<{ ok: boolean; tv: Record<string, unknown> }>(`/api/fixtures/android_tv/tvs/${id}/remote-config`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  deleteAndroidTv: (id: string) =>
    request<{ deleted: string }>(`/api/fixtures/android_tv/tvs/${id}`, { method: "DELETE" }),
  androidTvPairStart: (id: string) =>
    request<{ ok: boolean; message?: string; error?: string }>(`/api/fixtures/android_tv/tvs/${id}/pair/start`, {
      method: "POST",
    }),
  androidTvPairFinish: (id: string, pin: string) =>
    request<{ ok: boolean; paired?: boolean; message?: string; error?: string }>(
      `/api/fixtures/android_tv/tvs/${id}/pair/finish`,
      { method: "POST", body: JSON.stringify({ pin }) }
    ),
  androidTvKey: (id: string, key: string) =>
    request<{ ok: boolean; error?: string }>(`/api/fixtures/android_tv/tvs/${id}/key`, {
      method: "POST",
      body: JSON.stringify({ key }),
    }),
  androidTvLaunch: (id: string, app_link: string) =>
    request<{ ok: boolean; error?: string }>(`/api/fixtures/android_tv/tvs/${id}/launch`, {
      method: "POST",
      body: JSON.stringify({ app_link }),
    }),

  // Wake-on-LAN
  listWolDevices: () => request<{ devices: Array<Record<string, unknown>> }>("/api/fixtures/wake_on_lan/devices"),
  createWolDevice: (payload: Record<string, unknown>) =>
    request<{ device: Record<string, unknown> }>("/api/fixtures/wake_on_lan/devices", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteWolDevice: (id: string) =>
    request<{ deleted: string }>(`/api/fixtures/wake_on_lan/devices/${id}`, { method: "DELETE" }),
  wolWake: (id: string) =>
    request<{ ok: boolean; error?: string }>(`/api/fixtures/wake_on_lan/devices/${id}/wake`, {
      method: "POST",
    }),

  // Home Assistant (optional)
  getHaConfig: () =>
    request<{ url: string; has_token: boolean; entities_count: number }>("/api/fixtures/home_assistant/config"),
  saveHaConfig: (url: string, token?: string) =>
    request<{ url: string; has_token: boolean; entities_count: number }>("/api/fixtures/home_assistant/config", {
      method: "PUT",
      body: JSON.stringify({ url, token }),
    }),
  testHa: () => request<{ ok: boolean; message?: string; error?: string }>("/api/fixtures/home_assistant/test", { method: "POST" }),
  syncHa: () =>
    request<{ ok: boolean; imported?: number; entities: Array<Record<string, unknown>>; error?: string }>(
      "/api/fixtures/home_assistant/sync",
      { method: "POST" }
    ),
  listHaEntities: () => request<{ entities: Array<Record<string, unknown>> }>("/api/fixtures/home_assistant/entities"),
  haEntityAction: (entityId: string, action: "turn_on" | "turn_off" | "toggle") =>
    request<{ ok: boolean; error?: string }>(`/api/fixtures/home_assistant/entities/${entityId}/action`, {
      method: "POST",
      body: JSON.stringify({ action }),
    }),

  // Scenes, Schedules, Solar & Timers
  listScenes: () => request<{ scenes: SceneItem[] }>("/api/scenes"),
  createScene: (payload: Partial<SceneItem>) =>
    request<{ scene: SceneItem }>("/api/scenes", { method: "POST", body: JSON.stringify(payload) }),
  updateScene: (id: string, payload: Partial<SceneItem>) =>
    request<{ scene: SceneItem }>(`/api/scenes/${id}`, { method: "PUT", body: JSON.stringify(payload) }),
  deleteScene: (id: string) => request<{ deleted: string }>(`/api/scenes/${id}`, { method: "DELETE" }),
  runScene: (id: string) => request<{ ok: boolean; scene?: string; error?: string }>(`/api/scenes/${id}/run`, { method: "POST" }),

  listSchedules: () => request<{ schedules: ScheduleItem[]; solar: SolarInfo }>("/api/schedules"),
  createSchedule: (payload: Partial<ScheduleItem>) =>
    request<{ schedule: ScheduleItem }>("/api/schedules", { method: "POST", body: JSON.stringify(payload) }),
  updateSchedule: (id: string, payload: Partial<ScheduleItem>) =>
    request<{ schedule: ScheduleItem }>(`/api/schedules/${id}`, { method: "PUT", body: JSON.stringify(payload) }),
  deleteSchedule: (id: string) => request<{ deleted: string }>(`/api/schedules/${id}`, { method: "DELETE" }),
  runSchedule: (id: string) => request<{ ok: boolean }>(`/api/schedules/${id}/run`, { method: "POST" }),

  listTimers: (onlyActive = false) => request<{ timers: TimerItem[] }>(`/api/timers?only_active=${onlyActive}`),
  createTimer: (duration_seconds: number, label = "", action: Record<string, unknown> = {}) =>
    request<{ timer: TimerItem }>("/api/timers", {
      method: "POST",
      body: JSON.stringify({ duration_seconds, label, action }),
    }),
  cancelTimer: (id: string) => request<{ ok: boolean }>(`/api/timers/${id}`, { method: "DELETE" }),

  // Stopwatch
  getStopwatch: () => request<StopwatchStatus>("/api/stopwatch"),
  startStopwatch: (label = "") =>
    request<StopwatchStatus>("/api/stopwatch/start", {
      method: "POST",
      body: JSON.stringify({ label }),
    }),
  stopStopwatch: () =>
    request<{ ok: boolean; entry?: StopwatchLogItem; status: StopwatchStatus; error?: string }>("/api/stopwatch/stop", {
      method: "POST",
    }),
  deleteStopwatchLog: (id: string) => request<{ deleted: string }>(`/api/stopwatch/logs/${id}`, { method: "DELETE" }),

  // Phase 4: Encrypted Backup (.sitgesbackup), Google OAuth/Drive & LAN Mobile Remote
  exportBackup: async (password: string, include_secrets: boolean): Promise<{ blob: Blob; filename: string }> => {
    const resp = await fetch(`${API_BASE}/api/backup/export`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password, include_secrets }),
    });
    if (!resp.ok) {
      let msg = `Error HTTP ${resp.status}`;
      try {
        const j = await resp.json();
        if (j?.detail) msg = String(j.detail);
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    const cd = resp.headers.get("content-disposition") || "";
    const match = cd.match(/filename="([^"]+)"/i);
    const filename = match ? match[1] : "sitges-home.sitgesbackup";
    return { blob: await resp.blob(), filename };
  },
  previewBackup: (password: string, data_base64: string) =>
    request<BackupPreviewResponse>("/api/backup/preview", {
      method: "POST",
      body: JSON.stringify({ password, data_base64 }),
    }),
  importBackup: (
    password: string,
    data_base64: string,
    restore_secrets = true,
    mode: BackupRestoreMode = "merge",
    sections?: Partial<BackupRestoreSections>
  ) =>
    request<BackupRestoreResponse>("/api/backup/import", {
      method: "POST",
      body: JSON.stringify({ password, data_base64, restore_secrets, mode, sections }),
    }),

  getGoogleAuthStatus: () => request<GoogleAuthStatus>("/api/auth/google/status"),
  saveGoogleClientConfig: (raw_json: string) =>
    request<GoogleAuthStatus>("/api/auth/google/client-config", {
      method: "POST",
      body: JSON.stringify({ raw_json }),
    }),
  deleteGoogleClientConfig: () =>
    request<GoogleAuthStatus>("/api/auth/google/client-config", { method: "DELETE" }),
  startGoogleLogin: () =>
    request<{ ok: boolean; auth_url?: string; error?: string }>("/api/auth/google/login", {
      method: "POST",
    }),
  logoutGoogle: () => request<GoogleAuthStatus>("/api/auth/google/logout", { method: "POST" }),
  listDriveBackups: () => request<{ ok: boolean; files: DriveBackupFile[] }>("/api/auth/google/drive/backups"),
  uploadBackupToDrive: (password: string, include_secrets: boolean) =>
    request<{ ok: boolean; file: DriveBackupFile }>("/api/auth/google/drive/upload", {
      method: "POST",
      body: JSON.stringify({ password, include_secrets }),
    }),
  previewDriveBackup: (file_id: string, password: string) =>
    request<BackupPreviewResponse>("/api/auth/google/drive/preview", {
      method: "POST",
      body: JSON.stringify({ file_id, password }),
    }),
  restoreBackupFromDrive: (
    file_id: string,
    password: string,
    mode: BackupRestoreMode = "merge",
    sections?: Partial<BackupRestoreSections>
  ) =>
    request<BackupRestoreResponse>("/api/auth/google/drive/restore", {
      method: "POST",
      body: JSON.stringify({ file_id, password, mode, sections }),
    }),
  deleteDriveBackup: (file_id: string) =>
    request<{ ok: boolean; deleted: string }>(`/api/auth/google/drive/backups/${encodeURIComponent(file_id)}`, {
      method: "DELETE",
    }),

  getRemoteStatus: () => request<RemoteStatus>("/api/remote/status"),
  startRemote: (port?: number, selected_ip?: string) =>
    request<RemoteStatus>("/api/remote/start", {
      method: "POST",
      body: JSON.stringify({ port, selected_ip }),
    }),
  stopRemote: () => request<RemoteStatus>("/api/remote/stop", { method: "POST" }),
  setRemoteIp: (ip: string) =>
    request<RemoteStatus>("/api/remote/ip", {
      method: "POST",
      body: JSON.stringify({ ip }),
    }),
  regenerateRemotePin: () => request<RemoteStatus>("/api/remote/pin/regenerate", { method: "POST" }),
  revokeRemoteSession: (sessionId: string) =>
    request<{ revoked: string; status: RemoteStatus }>(`/api/remote/sessions/${sessionId}`, {
      method: "DELETE",
    }),
  revokeAllRemoteSessions: () =>
    request<{ revoked_count: number; status: RemoteStatus }>("/api/remote/sessions", {
      method: "DELETE",
    }),

  // LAN Drop (Compartir)
  listShareItems: (peer?: string) =>
    request<ShareListResponse>(
      `/api/share/items${peer ? `?peer=${encodeURIComponent(peer)}` : ""}`
    ),
  createShareText: (text: string, sender_name: string, target_name: string) =>
    request<{ ok: boolean; item: ShareItem }>("/api/share/text", {
      method: "POST",
      body: JSON.stringify({ text, sender_name, target_name }),
    }),
  uploadShareFile: (
    file: File,
    senderName: string,
    targetName: string,
    onProgress?: (pct: number) => void
  ): Promise<{ ok: boolean; item: ShareItem }> =>
    new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `${API_BASE}/api/share/upload`);
      xhr.setRequestHeader("X-File-Name", encodeURIComponent(file.name));
      xhr.setRequestHeader("X-Sender-Name", encodeURIComponent(senderName));
      xhr.setRequestHeader("X-Target-Name", encodeURIComponent(targetName));
      xhr.setRequestHeader("Content-Type", file.type || "application/octet-stream");
      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable && onProgress) {
          onProgress(Math.round((ev.loaded / ev.total) * 100));
        }
      };
      xhr.onload = () => {
        try {
          const parsed = JSON.parse(xhr.responseText || "{}");
          if (xhr.status >= 200 && xhr.status < 300) {
            resolve(parsed);
          } else {
            reject(new Error(parsed.detail || `Error HTTP ${xhr.status}`));
          }
        } catch {
          reject(new Error(`Error HTTP ${xhr.status}`));
        }
      };
      xhr.onerror = () => reject(new Error("Error de red al subir el archivo."));
      xhr.send(file);
    }),
  getShareFileUrl: (itemId: string, inline = false) =>
    `${API_BASE}/api/share/files/${encodeURIComponent(itemId)}${inline ? "?inline=1" : ""}`,
  deleteShareItem: (itemId: string) =>
    request<{ ok: boolean; deleted: string }>(`/api/share/items/${encodeURIComponent(itemId)}`, {
      method: "DELETE",
    }),
  clearShareItems: () =>
    request<{ ok: boolean; deleted_count: number }>("/api/share/items", {
      method: "DELETE",
    }),
  updateShareSettings: (payload: Partial<ShareSettings>) =>
    request<{ ok: boolean; settings: ShareSettings }>("/api/share/settings", {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  openShareItemOnTv: (itemId: string) =>
    request<{ ok: boolean; url: string }>(`/api/share/items/${encodeURIComponent(itemId)}/open-tv`, {
      method: "POST",
    }),

  // Diagnostics / Logging (backend.log)
  getLoggingStatus: () => request<LoggingStatus>("/api/system/logging"),
  updateLoggingConfig: (verbose_logging: boolean) =>
    request<LoggingStatus>("/api/system/logging", {
      method: "PATCH",
      body: JSON.stringify({ verbose_logging }),
    }),
  clearLogFile: () => request<LoggingStatus>("/api/system/logging/clear", { method: "POST" }),
  openLogsFolder: () =>
    request<{ ok: boolean; logs_dir: string; error?: string }>("/api/system/logging/open-folder", {
      method: "POST",
    }),

  // Conditional Rules
  listRules: () => request<{ rules: ConditionalRule[] }>("/api/rules"),
  createRule: (
    payload: Omit<ConditionalRule, "id" | "last_run_at" | "last_result" | "last_error" | "created_at">
  ) =>
    request<{ ok: boolean; rule: ConditionalRule }>("/api/rules", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateRule: (ruleId: string, payload: Partial<ConditionalRule>) =>
    request<{ ok: boolean; rule: ConditionalRule }>(`/api/rules/${encodeURIComponent(ruleId)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  deleteRule: (ruleId: string) =>
    request<{ ok: boolean; deleted: string }>(`/api/rules/${encodeURIComponent(ruleId)}`, {
      method: "DELETE",
    }),
  testRule: (ruleId: string) =>
    request<{ ok: boolean; skipped?: boolean; reason?: string; error?: string; result?: unknown }>(
      `/api/rules/${encodeURIComponent(ruleId)}/test`,
      { method: "POST" }
    ),

  // Presence (Wi-Fi)
  getPresenceStatus: () => request<PresenceStatus>("/api/presence/status"),
  updatePresenceConfig: (payload: Partial<PresenceConfig>) =>
    request<{ ok: boolean; config: PresenceConfig; status: PresenceStatus }>("/api/presence/config", {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  addPresenceDevice: (payload: { name: string; ip: string; mac: string; enabled?: boolean }) =>
    request<{ ok: boolean; device: PresenceDevice; status: PresenceStatus }>("/api/presence/devices", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updatePresenceDevice: (deviceId: string, payload: Partial<PresenceDevice>) =>
    request<{ ok: boolean; device: PresenceDevice; status: PresenceStatus }>(
      `/api/presence/devices/${encodeURIComponent(deviceId)}`,
      { method: "PUT", body: JSON.stringify(payload) }
    ),
  deletePresenceDevice: (deviceId: string) =>
    request<{ ok: boolean; deleted: string; status: PresenceStatus }>(
      `/api/presence/devices/${encodeURIComponent(deviceId)}`,
      { method: "DELETE" }
    ),
  simulatePresenceArrival: () =>
    request<{ ok: boolean; greeting?: string; spoke?: boolean; error?: string }>(
      "/api/presence/simulate-arrival",
      { method: "POST" }
    ),
  pollPresenceNow: () =>
    request<{ ok: boolean; status: PresenceStatus }>("/api/presence/poll", { method: "POST" }),

  // Radio & Ambient Sounds
  getRadioStatus: () => request<RadioStatusResponse>("/api/radio/status"),
  createRadioStation: (payload: {
    name: string;
    url: string;
    favorite?: boolean;
    source?: "manual" | "radio_browser" | "m3u_import";
    station_uuid?: string | null;
    country_code?: string;
    tags?: string;
    codec?: string;
    bitrate?: number;
    is_hls?: boolean;
    favicon_url?: string | null;
    volume_offset?: number;
  }) =>
    request<{ ok: boolean; station: RadioStation; stations: RadioStation[] }>("/api/radio/stations", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateRadioStation: (stationId: string, payload: Partial<RadioStation>) =>
    request<{ ok: boolean; station: RadioStation; stations: RadioStation[] }>(
      `/api/radio/stations/${encodeURIComponent(stationId)}`,
      { method: "PUT", body: JSON.stringify(payload) }
    ),
  deleteRadioStation: (stationId: string) =>
    request<{ ok: boolean; deleted: string; stations: RadioStation[] }>(
      `/api/radio/stations/${encodeURIComponent(stationId)}`,
      { method: "DELETE" }
    ),
  refreshRadioStation: (stationId: string) =>
    request<{ ok: boolean; station: RadioStation; stations: RadioStation[] }>(
      `/api/radio/stations/${encodeURIComponent(stationId)}/refresh`,
      { method: "POST" }
    ),
  importRadioM3u: (text: string) =>
    request<{
      ok: boolean;
      imported_count: number;
      skipped_duplicates: number;
      skipped_invalid: number;
      truncated: boolean;
      stations: RadioStation[];
    }>("/api/radio/stations/import-m3u", {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  getRadioExportM3uUrl: () => `${API_BASE}/api/radio/stations/export-m3u`,
  exportRadioM3u: async (): Promise<{ text: string; filename: string }> => {
    const response = await fetch(`${API_BASE}/api/radio/stations/export-m3u`);
    if (!response.ok) {
      throw new Error(`No se pudo exportar la lista (HTTP ${response.status}).`);
    }
    const text = await response.text();
    const disp = response.headers.get("content-disposition") || "";
    const m = disp.match(/filename="?([^"]+)"?/i);
    return { text, filename: m?.[1] || "sitges-home-radios.m3u" };
  },
  searchRadioBrowser: (params: {
    q?: string;
    countrycode?: string;
    tag?: string;
    codec?: string;
    bitrate_min?: number;
    hidebroken?: boolean;
    order?: "clickcount" | "votes" | "name";
    limit?: number;
    offset?: number;
    include_hls?: boolean;
  }) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.countrycode !== undefined) qs.set("countrycode", params.countrycode);
    if (params.tag) qs.set("tag", params.tag);
    if (params.codec) qs.set("codec", params.codec);
    if (params.bitrate_min) qs.set("bitrate_min", String(params.bitrate_min));
    if (params.hidebroken !== undefined) qs.set("hidebroken", String(params.hidebroken));
    if (params.order) qs.set("order", params.order);
    if (params.limit) qs.set("limit", String(params.limit));
    if (params.offset) qs.set("offset", String(params.offset));
    if (params.include_hls !== undefined) qs.set("include_hls", String(params.include_hls));
    return request<{ ok: boolean; stations: RadioBrowserStation[]; count: number }>(
      `/api/radio/browser/search?${qs.toString()}`
    );
  },
  getRadioBrowserTags: (q = "", limit = 24) =>
    request<{ ok: boolean; tags: RadioTagItem[] }>(
      `/api/radio/browser/tags?q=${encodeURIComponent(q)}&limit=${limit}`
    ),
  previewRadioStream: (payload: {
    url: string;
    title: string;
    is_hls?: boolean;
    station_uuid?: string | null;
  }) =>
    request<{ ok: boolean; state: RadioPlaybackState }>("/api/radio/preview", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  testRadioStream: (url: string) =>
    request<{
      ok: boolean;
      status_code?: number | null;
      content_type?: string;
      is_hls?: boolean;
      error?: string;
    }>("/api/radio/stations/test", { method: "POST", body: JSON.stringify({ url }) }),
  playRadioOrAmbient: (payload: {
    source_type: "ambient" | "radio";
    source_id: string;
    volume?: number;
    sleep_minutes?: number;
    fade_seconds?: number;
  }) =>
    request<{ ok: boolean; state: RadioPlaybackState }>("/api/radio/play", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  stopRadioOrAmbient: () =>
    request<{ ok: boolean; state: RadioPlaybackState }>("/api/radio/stop", { method: "POST" }),
  setRadioVolume: (volume: number) =>
    request<{ ok: boolean; state: RadioPlaybackState }>("/api/radio/volume", {
      method: "POST",
      body: JSON.stringify({ volume }),
    }),
  setRadioSleepTimer: (minutes: number, fade_seconds = 60) =>
    request<{ ok: boolean; state: RadioPlaybackState }>("/api/radio/sleep-timer", {
      method: "POST",
      body: JSON.stringify({ minutes, fade_seconds }),
    }),
  setRadioPinned: (pinned: boolean) =>
    request<{ ok: boolean; state: RadioPlaybackState }>("/api/radio/pin", {
      method: "PATCH",
      body: JSON.stringify({ pinned }),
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
