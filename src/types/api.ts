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

export interface DisplayConfig {
  control_monitor_id: string | null;
  tv_monitor_id: string | null;
  overlay_monitor_id: string | null;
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
