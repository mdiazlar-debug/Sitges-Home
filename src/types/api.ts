export type NavSection =
  | "dashboard"
  | "apps"
  | "domotica"
  | "scenes"
  | "presence"
  | "radio"
  | "voice_ai"
  | "fixtures"
  | "remote"
  | "share"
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
  header_weather_bg?: boolean;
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
  voice_auto_listen_on_start?: boolean;
  voice_follow_up_after_reply?: boolean;
  whisper_vocab_hints?: string[];
  wake_word: string;
  wake_word_aliases: string[];
  wake_debug_log: boolean;
  mic_device_index: number | null;
  mic_sensitivity_floor?: number;
  whisper_size: "tiny" | "base" | "small";
  stt_cloud_groq_enabled?: boolean;
  ducking_enabled: boolean;
  pause_media_on_wake: boolean;
  barge_in_enabled?: boolean;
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
  active_whisper_size?: string | null;
  active_whisper_path?: string | null;
  whisper_loaded_in_ram?: boolean;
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
  active?: boolean;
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

export interface AIModelOption {
  id: string;
  label: string;
  is_free?: boolean;
}

export interface OllamaSuggestion {
  running: boolean;
  has_models: boolean;
  models: string[];
  base_url: string;
  cpu_cores: number;
  ram_gb: number;
  recommended_model: string;
  recommended_reason: string;
  download_url: string;
  install_command: string;
}

export interface AIProviderInfo {
  id: string;
  name: string;
  enabled: boolean;
  model: string;
  base_url: string;
  default_base_url?: string;
  overlay_color?: string;
  default_overlay_color?: string;
  aliases: string[];
  requires_key: boolean;
  key_url: string;
  has_key: boolean;
  ready: boolean;
  priority?: number;
  runtime_status?: "active" | "cooldown" | "no_credit" | "invalid_key";
  cooldown_until?: number | null;
  cooldown_remaining_seconds?: number;
  last_error?: string;
  models?: AIModelOption[];
  models_source?: "live" | "cache" | "fallback";
  models_updated_at?: string | null;
}

export interface AIProvidersResponse {
  default_provider: string;
  overlay_color_layer1?: string;
  default_overlay_color_layer1?: string;
  auto_fallback?: boolean;
  fallback_tts_notice?: boolean;
  priority_order?: string[];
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
  source_layer?: "layer1" | "layer2";
  provider_label?: string;
  accent_color?: string;
  prefix_matched?: string;
  alias_matched?: string;
  question?: string;
  response: string;
  spoken_response?: string;
  fallback_notices?: string[];
  used_fallback?: boolean;
  ollama_suggestion?: OllamaSuggestion | null;
  latency_ms?: number;
}

export interface LocationConfig {
  latitude: number | null;
  longitude: number | null;
  timezone: string;
}

export interface WeatherDayInfo {
  date: string | null;
  temp_max: number | null;
  temp_min: number | null;
  precipitation_probability_max: number | null;
  weather_code: number | null;
  condition: string;
  icon: string;
}

export interface WeatherInfo {
  available: boolean;
  reason?: string;
  message?: string;
  city_name?: string | null;
  latitude?: number;
  longitude?: number;
  timezone?: string;
  current?: {
    temperature: number | null;
    apparent_temperature: number | null;
    humidity: number | null;
    wind_speed: number | null;
    weather_code: number | null;
    is_day: boolean;
    condition: string;
    icon: string;
  };
  today?: WeatherDayInfo | null;
  tomorrow?: WeatherDayInfo | null;
  fetched_at?: number;
}

export interface NetworkInfo {
  online: boolean;
  net_type: "wifi" | "ethernet" | "offline" | "unknown";
  ssid: string | null;
  ip?: string | null;
  remote_port?: number;
}

export interface SolarInfo {
  configured: boolean;
  date?: string;
  timezone?: string;
  sunrise_hhmm?: string;
  sunset_hhmm?: string;
  dawn_hhmm?: string;
  dusk_hhmm?: string;
}

export interface DomoticsFavoriteItem {
  id: string;
  name: string;
  provider: string;
  device_type?: string;
  ip?: string;
  control_mode?: string;
  category?: string;
  power_code?: string | null;
  supports_power?: boolean;
  is_vacuum?: boolean;
  online?: boolean | null;
  is_on?: boolean | null;
}

export interface VacuumCommandSpec {
  type: string;
  range?: string[];
  min?: number;
  max?: number;
  unit?: string;
}

export interface VacuumCapabilities {
  commands: Record<string, VacuumCommandSpec>;
  can_start: boolean;
  can_pause: boolean;
  pause_command: { code: string; value: unknown } | null;
  can_charge: boolean;
  charge_command: { code: string; value: unknown } | null;
  can_seek: boolean;
  modes: string[];
  suction_levels: string[];
  water_levels: string[];
  directions: string[];
}

export interface VacuumDevice {
  id: string;
  name: string;
  category: string;
  control_mode: string;
  online: boolean | null;
  status: Record<string, unknown>;
  status_code: string | null;
  status_label: string;
  battery: number | null;
  clean_time: number | null;
  clean_area: number | null;
  edge_brush: number | null;
  filter_life: number | null;
  aliases: string[];
  capabilities: VacuumCapabilities;
}

export type AdvancedActionKind = "button" | "select" | "dpad" | "metric";

export interface AdvancedDeviceAction {
  id: string;
  code: string;
  label: string;
  kind: AdvancedActionKind;
  enabled: boolean;
  value?: unknown;
  options?: string[];
  unit?: string;
}

export interface AdvancedDevice {
  id: string;
  name: string;
  display_name: string;
  category: string;
  category_label: string;
  control_mode: string;
  online: boolean | null;
  status_label: string;
  status: Record<string, unknown>;
  functions: Record<string, VacuumCommandSpec>;
  status_range: Record<string, VacuumCommandSpec>;
  suggested_actions: AdvancedDeviceAction[];
  actions: AdvancedDeviceAction[];
  show_on_dashboard: boolean;
  show_on_remote: boolean;
  configured: boolean;
}

export interface SceneItem {
  id: string;
  name: string;
  icon: string;
  accent: string;
  aliases: string[];
  steps: Array<{ type: string; params: Record<string, unknown>; delay_seconds?: number }>;
  announcement: string;
  enabled: boolean;
  is_template: boolean;
}

export interface ScheduleItem {
  id: string;
  name: string;
  trigger_type: "fixed" | "sunrise" | "sunset";
  time_hhmm: string | null;
  offset_minutes: number;
  days: string[];
  action_type: "scene" | "device";
  action_payload: Record<string, unknown>;
  enabled: boolean;
  retry_on_offline?: boolean;
  retry_window_minutes?: number;
  last_run_at: string | null;
  next_run_at: string | null;
}

export interface TimerItem {
  id: string;
  label: string;
  duration_seconds: number;
  ends_at_iso: string;
  remaining_seconds: number;
  action: Record<string, unknown>;
  status: string;
}

export interface StopwatchLogItem {
  id: string;
  label: string;
  started_at: string;
  ended_at: string;
  duration_seconds: number;
}

export interface StopwatchStatus {
  running: boolean;
  label: string;
  started_at: string | null;
  elapsed_seconds: number;
  logs: StopwatchLogItem[];
}

export interface BackupRestoreSummary {
  config_restored: boolean;
  location_configured: boolean;
  scenes_count: number;
  schedules_count: number;
  custom_devices_count: number;
  apps_count: number;
  icons_count: number;
  devices_count: number;
  secrets_included: boolean;
  secrets_restored: number;
  secrets_failed: number;
  missing_or_warnings: string[];
}

export interface BackupRestoreResponse {
  ok: boolean;
  restored_files: string[];
  restored_secrets: number;
  summary?: BackupRestoreSummary;
  pre_restore_backup?: string;
  restart_recommended?: boolean;
  tv_relink_note?: string;
}

export interface GoogleAuthStatus extends AuthStatus {
  configured: boolean;
  client_source?: "user" | "embedded" | "none";
  has_user_override?: boolean;
  has_embedded_client?: boolean;
  client_id_masked?: string | null;
  login_in_progress?: boolean;
  last_error?: string | null;
  scope_note?: string;
  setup_guide?: string[];
}

export interface DriveBackupFile {
  id: string;
  name: string;
  created_at?: string;
  modified_at?: string;
  size_bytes: number;
  includes_secrets?: boolean | null;
}

export interface TvAppShortcut {
  id: string;
  name: string;
  url: string;
  enabled: boolean;
}

export interface TvRemoteConfig {
  preset_id: string;
  enabled_buttons: string[];
  same_buttons_on_remote: boolean;
  remote_enabled_buttons: string[];
  app_shortcuts: TvAppShortcut[];
  show_numpad_drawer: boolean;
}

export interface TvButtonCatalogItem {
  key: string;
  label: string;
  group: string;
}

export interface TvPresetItem {
  id: string;
  name: string;
  description: string;
  enabled_buttons: string[];
  show_numpad_drawer: boolean;
  enable_default_apps: boolean;
}

export interface TvCatalogResponse {
  buttons: TvButtonCatalogItem[];
  numpad_keys: string[];
  color_keys: string[];
  presets: TvPresetItem[];
  default_app_shortcuts: TvAppShortcut[];
}

export interface ShareSettings {
  max_file_mb: number;
  retention_hours: number;
}

export interface ShareItem {
  id: string;
  kind: "text" | "file";
  text_content: string;
  detected_url: string | null;
  original_name: string;
  mime_type: string;
  size_bytes: number;
  preview_kind: "image" | "video" | null;
  force_attachment: boolean;
  can_open_tv: boolean;
  sender_name: string;
  target_name: string;
  created_at: string;
  expires_at: string | null;
}

export interface ShareListResponse {
  items: ShareItem[];
  peers: string[];
  settings: ShareSettings;
}

export interface LoggingStatus {
  verbose_logging: boolean;
  log_path: string;
  logs_dir: string;
  size_bytes: number;
  exists: boolean;
  max_bytes: number;
  backup_count: number;
}

export interface RemoteSessionItem {
  id: string;
  device_name: string;
  user_agent: string;
  client_ip: string;
  created_at: string;
  last_seen_at: string;
}

export interface RemoteStatus {
  enabled: boolean;
  port: number;
  available_ips: string[];
  selected_ip: string;
  remote_url: string;
  qr_svg: string | null;
  pin: string | null;
  pin_remaining_seconds: number;
  sessions: RemoteSessionItem[];
  firewall_note: string;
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
  location?: LocationConfig;
  solar?: SolarInfo;
  network?: NetworkInfo;
  domotics_favorites?: DomoticsFavoriteItem[];
  scenes_quick?: SceneItem[];
  active_timers?: TimerItem[];
  next_schedule?: ScheduleItem | null;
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
  custom_icon?: string | null;
  accent: string;
  aliases?: string[];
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
  custom_icon?: string | null;
  accent: string;
  aliases?: string[];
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

// --- Reglas condicionales locales ---
export type ConditionalRuleTriggerType = "solar" | "weather" | "duration";

export interface ConditionalRule {
  id: string;
  name: string;
  enabled: boolean;
  trigger_type: ConditionalRuleTriggerType;
  trigger_config: Record<string, unknown>;
  conditions: {
    window_enabled?: boolean;
    window_start?: string;
    window_end?: string;
    only_at_night?: boolean;
    only_when_home?: boolean;
  };
  action: {
    type?: "device" | "scene" | "tts";
    provider?: string;
    device_id?: string;
    on?: boolean;
    scene_id?: string;
    text?: string;
    tts_text?: string;
  };
  last_run_at: string | null;
  last_result: string | null;
  last_error: string | null;
  created_at: string;
}

// --- Presencia automática por Wi-Fi ---
export interface PresenceDevice {
  id: string;
  name: string;
  ip: string;
  mac: string;
  enabled: boolean;
  present: boolean;
  last_seen_at: string | null;
  consecutive_hits: number;
}

export interface PresenceConfig {
  enabled: boolean;
  poll_interval_seconds: number;
  away_after_minutes: number;
  present_hits_required: number;
  startup_grace_seconds: number;
  greeting_enabled: boolean;
  greeting_text: string;
  greeting_include_time: boolean;
  greeting_include_weather: boolean;
  greeting_check_devices: string[];
  quiet_hours_enabled: boolean;
  quiet_start_hhmm: string;
  quiet_end_hhmm: string;
  greeting_cooldown_minutes: number;
  arrive_action: {
    type: "none" | "scene" | "device";
    scene_id?: string;
    provider?: string;
    device_id?: string;
    on?: boolean;
    only_at_night?: boolean;
  };
  leave_action: {
    type: "none" | "scene" | "device";
    scene_id?: string;
    provider?: string;
    device_id?: string;
    on?: boolean;
  };
}

export interface PresenceStatus {
  state: "home" | "away" | "unknown";
  state_label: string;
  last_seen_at: string | null;
  last_transition_at: string | null;
  last_greeting_at: string | null;
  startup_stabilized: boolean;
  config: PresenceConfig;
  devices: PresenceDevice[];
}

// --- Radios en vivo y Sonidos ambiente ---
export interface AmbientSoundDef {
  id: string;
  name: string;
  description: string;
  category: string;
}

export interface RadioStation {
  id: string;
  name: string;
  url: string;
  favorite: boolean;
  created_at: string;
  source?: "manual" | "radio_browser" | "m3u_import";
  station_uuid?: string | null;
  country_code?: string;
  tags?: string;
  codec?: string;
  bitrate?: number;
  is_hls?: boolean;
  favicon_url?: string | null;
  volume_offset?: number;
}

export interface RadioBrowserStation {
  station_uuid: string;
  name: string;
  url: string;
  url_resolved: string;
  country: string;
  country_code: string;
  state: string;
  tags: string;
  codec: string;
  bitrate: number;
  is_hls: boolean;
  favicon_url: string | null;
  votes: number;
  clickcount: number;
  already_saved: boolean;
}

export interface RadioTagItem {
  name: string;
  stationcount: number;
}

export interface RadioPlaybackState {
  playing: boolean;
  source_type: "ambient" | "radio" | null;
  source_id: string | null;
  title: string;
  url: string | null;
  is_hls?: boolean;
  volume: number;
  volume_offset?: number;
  effective_volume: number;
  ducked: boolean;
  sleep_timer_active: boolean;
  sleep_remaining_seconds: number;
  sleep_total_seconds: number;
  fade_seconds: number;
  fading: boolean;
  pinned_on_dashboard: boolean;
  ambient_sounds: AmbientSoundDef[];
}

export interface RadioStatusResponse {
  state: RadioPlaybackState;
  stations: RadioStation[];
}

export type BackupRestoreMode = "merge" | "replace";

export interface BackupRestoreSections {
  radios: boolean;
  devices: boolean;
  apps: boolean;
  settings: boolean;
  legacy_scenes: boolean;
}

export interface BackupPreviewResponse {
  ok: boolean;
  meta: {
    app_name?: string;
    app_version?: string;
    schema_version?: number;
    created_at?: string;
    includes_secrets?: boolean;
  };
  backup_contents: {
    radios_count: number;
    devices_count: number;
    custom_devices_count: number;
    apps_count: number;
    icons_count: number;
    has_config: boolean;
    location_configured: boolean;
    has_secrets: boolean;
    secrets_count: number;
    legacy_scenes_count: number;
  };
  local_preserved: {
    scenes_count: number;
    schedules_count: number;
    timers_count: number;
    conditional_rules_count: number;
    presence_devices_count: number;
    radios_count: number;
  };
}
