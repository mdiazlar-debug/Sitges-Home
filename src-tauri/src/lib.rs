use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    Emitter, Manager, WindowEvent,
};
use tauri_plugin_autostart::MacosLauncher;

#[tauri::command]
fn get_shell_info() -> serde_json::Value {
    serde_json::json!({
        "app": "Sitges Home",
        "slug": "sitges-home",
        "license": "GPL-3.0-only",
        "overlay_window": "voice-overlay"
    })
}

#[tauri::command]
fn set_voice_overlay(
    app: tauri::AppHandle,
    visible: bool,
    monitor_x: Option<i32>,
    monitor_y: Option<i32>,
    monitor_width: Option<i32>,
    monitor_height: Option<i32>,
    position: Option<String>,
) -> Result<(), String> {
    if let Some(overlay) = app.get_webview_window("voice-overlay") {
        if visible {
            if let (Some(mx), Some(my), Some(mw), Some(mh)) =
                (monitor_x, monitor_y, monitor_width, monitor_height)
            {
                let scale = overlay.scale_factor().unwrap_or(1.0);
                let (win_w, win_h) = match overlay.outer_size() {
                    Ok(sz) if sz.width > 0 && sz.height > 0 => (sz.width as i32, sz.height as i32),
                    _ => ((520.0 * scale) as i32, (180.0 * scale) as i32),
                };
                let margin = (40.0 * scale) as i32;
                let pos_key = position.as_deref().unwrap_or("top_center");
                let (px, py) = match pos_key {
                    "bottom_center" => (mx + (mw - win_w) / 2, my + mh - win_h - margin),
                    "top_right" => (mx + mw - win_w - margin, my + margin),
                    "bottom_right" => (mx + mw - win_w - margin, my + mh - win_h - margin),
                    // "top_center" por defecto (evita tapar subtítulos en películas)
                    _ => (mx + (mw - win_w) / 2, my + margin),
                };
                let _ = overlay.set_position(tauri::Position::Physical(
                    tauri::PhysicalPosition::new(px, py),
                ));
            }
            overlay.show().map_err(|e| e.to_string())?;
        } else {
            overlay.hide().map_err(|e| e.to_string())?;
        }
    }
    Ok(())
}

fn stop_sidecar_if_running() {
    // Hook preparado para Fase 5: terminar limpiamente el proceso sidecar PyInstaller
    // antes de cerrar la aplicación para evitar procesos huérfanos en Windows.
}

fn toggle_main_window(app: &tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let visible = window.is_visible().unwrap_or(true);
        if visible {
            let _ = window.hide();
        } else {
            let _ = window.show();
            let _ = window.set_focus();
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    // Evita que WebView2/Chromium intercepte teclas multimedia globales (VK_MEDIA_PLAY_PAUSE, etc.)
    // cuando la ventana de Sitges Home tiene el foco en Windows.
    #[cfg(target_os = "windows")]
    {
        let flag = "--disable-features=HardwareMediaKeyHandling";
        let current = std::env::var("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS").unwrap_or_default();
        if !current.contains(flag) {
            let next = if current.is_empty() {
                flag.to_string()
            } else {
                format!("{current} {flag}")
            };
            std::env::set_var("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", next);
        }
    }

    tauri::Builder::default()
        .plugin(tauri_plugin_autostart::init(
            MacosLauncher::LaunchAgent,
            Some(vec!["--minimized"]),
        ))
        .invoke_handler(tauri::generate_handler![get_shell_info, set_voice_overlay])
        .setup(|app| {
            let toggle_i = MenuItem::with_id(
                app,
                "toggle_window",
                "Abrir / Ocultar Sitges Home",
                true,
                None::<&str>,
            )?;
            let mute_mic_i = MenuItem::with_id(
                app,
                "toggle_mic",
                "Mutear / Activar micrófono",
                true,
                None::<&str>,
            )?;
            let pause_ka_i = MenuItem::with_id(
                app,
                "pause_keep_awake",
                "Pausar Keep-Awake",
                true,
                None::<&str>,
            )?;
            let quit_i = MenuItem::with_id(app, "quit", "Salir", true, None::<&str>)?;

            let menu = Menu::with_items(app, &[&toggle_i, &mute_mic_i, &pause_ka_i, &quit_i])?;

            let mut tray_builder = TrayIconBuilder::new()
                .menu(&menu)
                .tooltip("Sitges Home")
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "toggle_window" => toggle_main_window(app),
                    "toggle_mic" => {
                        let _ = app.emit("tray:toggle-mic", ());
                    }
                    "pause_keep_awake" => {
                        let _ = app.emit("tray:pause-keep-awake", ());
                    }
                    "quit" => {
                        stop_sidecar_if_running();
                        app.exit(0);
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        toggle_main_window(tray.app_handle());
                    }
                });

            if let Some(icon) = app.default_window_icon() {
                tray_builder = tray_builder.icon(icon.clone());
            }
            tray_builder.build(app)?;

            Ok(())
        })
        .on_window_event(|window, event| {
            if window.label() == "main" {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    // Minimizar a la bandeja en lugar de cerrar abruptamente
                    let _ = window.hide();
                    api.prevent_close();
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("Error ejecutando Sitges Home");
}
