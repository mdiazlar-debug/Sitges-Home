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
        "overlay_planned_phase": 2
    })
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
        .invoke_handler(tauri::generate_handler![get_shell_info])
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
