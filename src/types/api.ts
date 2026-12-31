export type NavSection =
  | "dashboard"
  | "apps"
  | "domotica"
  | "scenes"
  | "voice_ai"
  | "fixtures"
  | "remote"
  | "settings";

export interface AuthStatus {
  authenticated: boolean;
  mode: "guest" | "google";
  provider: string | null;
  display_name: string;
  subtitle: string;
  email: string | null;
  avatar_url: string | null;
  last_backup_at: string | null;
  backup_extension: string;
  drive_backup_folder: string;
}

export interface MonitorInfo {
  id: string;
  index: number;
  name: string;
  x: number;
  y: number;
  width: number;
  height: number;
  is_primary: boolean;
}

export type OverlayPosition = "top_center" | "bottom_center" | "top_right" | "bottom_right";

export interface DisplayConfig {
  control_monitor_id: string | null;
  tv_monitor_id: string | null;
  overlay_monitor_id: string | null;
  overlay_position?: OverlayPosition;
}

export interface KeepAwakeStatus {
  enabled: boolean;
  effective: boolean;
  keep_display_on: boolean;
  only_when_plugged_in: boolean;
  ac_plugged_in: boolean;
  battery_percent: number | null;
}

export interface VolumeStatus {
  level: number;
  muted: boolean;
  backend: string;
}

export interface PowerStatus {
  ac_plugged_in: boolean;
  has_battery: boolean;
  battery_percent: number | null;
}

export interface MediaSessionCapabilities {
  can_play_pause: boolean;
  can_next: boolean;
  can_previous: boolean;
  can_stop: boolean;
  can_seek: boolean;
}

export interface MediaSessionInfo {
  available: boolean;
  active: boolean;
  app_id: string | null;
  title: string | null;
  artist: string | null;
  album: string | null;
  status: string;
  position_seconds: number | null;
  duration_seconds: number | null;
  capabilities: MediaSessionCapabilities;
  sessions_count: number;
  error?: string;
}

export type VoiceEngineState =
  | "idle"
  | "model_missing"
  | "listening"
  | "wake_detected"
  | "recording"
  | "transcribing"
  | "thinking"
  | "speaking"
  | "confirm_pending"
  | "muted"
  | "error";

export interface VoiceConfig {
  enabled: boolean;
  wake_word: string;
  wake_word_aliases: string[];
  wake_debug_log: boolean;
  mic_device_index: number | null;
  whisper_size: "tiny" | "base" | "small";
  ducking_enabled: boolean;
  pause_media_on_wake: boolean;
  feedback_mode: "spoken" | "beep_only";
  tts_engine: "edge" | "piper";
  tts_preset: string;
  tts_voice: string;
  tts_rate: number;
  overlay_auto_hide_seconds: number;
  overlay_monitor_mode: "control" | "tv" | "both";
  global_mute_shortcut: string;
}

export interface VoiceStatus {
  state: VoiceEngineState;
  running: boolean;
  muted: boolean;
  wake_word: string;
  wake_word_aliases?: string[];
  vosk_ready: boolean;
  whisper_ready: boolean;
  whisper_size: string;
  test_mode_active: boolean;
  test_hits: number;
  test_target: number;
  test_last_heard?: string;
  test_heard_history?: string[];
  config: VoiceConfig;
}

export interface VoiceModelInfo {
  id: string;
  kind: "vosk" | "whisper" | "piper";
  name: string;
  description: string;
  size_mb: number;
  required: boolean;
  note: string;
  installed: boolean;
  downloading: boolean;
  progress: number;
  status: string;
  error: string | null;
}

export interface MicrophoneInfo {
  index: number;
  name: string;
  channels: number;
  sample_rate: number;
  is_default: boolean;
}

export interface WakeWordValidation {
  status: "green" | "yellow" | "red";
  word: string;
  normalized: string;
  message: string;
  details: string[];
  vocab_checked: boolean;
  in_vocab: boolean | null;
  suggestions: string[];
}

export interface TtsPreset {
  id: string;
  label: string;
  voice: string;
  locale: string;
  gender: string;
  description: string;
}

export interface TtsVoicesResponse {
  source: string;
  presets: TtsPreset[];
  current_preset: string;
  current_voice: string;
  current_rate: number;
  feedback_mode: "spoken" | "beep_only";
  tts_engine: "edge" | "piper";
  piper_installed: boolean;
}

export interface AIProviderInfo {
  id: string;
  name: string;
  enabled: boolean;
  model: string;
  base_url: string;
  aliases: string[];
  requires_key: boolean;
  key_url: string;
  has_key: boolean;
  ready: boolean;
}

export interface AIProvidersResponse {
  default_provider: string;
  explicit_prefixes: string[];
  providers: AIProviderInfo[];
}

export interface RouterTestResult {
  ok: boolean;
  layer: "layer1" | "explicit_ai" | "layer2" | "none";
  intent?: string;
  simulated?: boolean;
  requires_confirmation?: boolean;
  confirmation_action?: string;
  provider_id?: string;
  provider_name?: string;
  prefix_matched?: string;
  alias_matched?: string;
  question?: string;
  response: string;
  spoken_response?: string;
  latency_ms?: number;
}

export interface SystemOverview {
  branding: {
    app_name: string;
    app_slug: string;
    app_version: string;
    app_license: string;
    backup_extension: string;
    drive_backup_folder: string;
  };
  auth: AuthStatus;
  platform: string;
  volume: VolumeStatus;
  keep_awake: KeepAwakeStatus;
  power: PowerStatus;
  monitors: MonitorInfo[];
  display_config: DisplayConfig;
  tv_monitor: MonitorInfo | null;
  mic_muted: boolean;
  voice?: VoiceStatus;
  media_session?: MediaSessionInfo;
  fixtures_active: number;
  fixtures_total: number;
}

export type AppLaunchMode = "app" | "default" | "exec";
export type TargetDisplay = "tv" | "control" | "current";

export interface LauncherApp {
  id: string;
  name: string;
  subtitle: string;
  mode: AppLaunchMode;
  target: string;
  args: string[];
  fullscreen: boolean;
  target_display: TargetDisplay;
  icon: string;
  accent: string;
  order: number;
}

export interface LauncherAppPayload {
  name: string;
  subtitle: string;
  mode: AppLaunchMode;
  target: string;
  args: string[];
  fullscreen: boolean;
  target_display: TargetDisplay;
  icon: string;
  accent: string;
}

export interface FixtureInfo {
  id: string;
  name: string;
  version: string;
  description: string;
  category: string;
  enabled: boolean;
  enabled_by_default: boolean;
  permissions: string[];
  voice_triggers: string[];
  tools_count: number;
  has_router: boolean;
  error: string | null;
}
