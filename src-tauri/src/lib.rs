use std::fs;
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};
#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;
use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    Emitter, Manager, PhysicalPosition, PhysicalSize, Position, RunEvent, Size, WindowEvent, Wry,
};
use tauri_plugin_autostart::MacosLauncher;

#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

struct BackendProcessState {
    child: Mutex<Option<Child>>,
}

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone)]
struct MainWindowState {
    maximized: bool,
    width: Option<u32>,
    height: Option<u32>,
    x: Option<i32>,
    y: Option<i32>,
}

impl Default for MainWindowState {
    fn default() -> Self {
        Self {
            maximized: true,
            width: Some(1280),
            height: Some(800),
            x: None,
            y: None,
        }
    }
}

fn window_state_path(app: &tauri::AppHandle) -> Option<PathBuf> {
    app.path()
        .app_config_dir()
        .ok()
        .map(|dir| dir.join("main-window-state.json"))
}

fn load_main_window_state(app: &tauri::AppHandle) -> Option<MainWindowState> {
    let path = window_state_path(app)?;
    let raw = fs::read_to_string(path).ok()?;
    serde_json::from_str::<MainWindowState>(&raw).ok()
}

fn save_main_window_state(app: &tauri::AppHandle, window: &tauri::WebviewWindow) {
    if window.label() != "main" {
        return;
    }
    if window.is_minimized().unwrap_or(false) {
        return;
    }
    let Some(path) = window_state_path(app) else {
        return;
    };
    let mut state = load_main_window_state(app).unwrap_or_default();
    let is_max = window.is_maximized().unwrap_or(false);
    state.maximized = is_max;
    if !is_max {
        if let Ok(sz) = window.outer_size() {
            if sz.width >= 640 && sz.height >= 480 {
                state.width = Some(sz.width);
                state.height = Some(sz.height);
            }
        }
        if let Ok(pos) = window.outer_position() {
            if pos.x > -10000 && pos.y > -10000 {
                state.x = Some(pos.x);
                state.y = Some(pos.y);
            }
        }
    }
    if let Some(parent) = path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    if let Ok(json) = serde_json::to_string_pretty(&state) {
        let _ = fs::write(path, json);
    }
}

struct TrayItemsState {
    toggle_listen: Mutex<Option<MenuItem<Wry>>>,
    toggle_mic: Mutex<Option<MenuItem<Wry>>>,
    toggle_keep_awake: Mutex<Option<MenuItem<Wry>>>,
}

#[tauri::command]
async fn save_backup_dialog(default_name: String, data: Vec<u8>) -> Result<serde_json::Value, String> {
    let picked = tauri::async_runtime::spawn_blocking(move || {
        rfd::FileDialog::new()
            .set_title("Guardar respaldo cifrado de Sitges Home")
            .set_file_name(&default_name)
            .add_filter("Respaldo Sitges Home (*.sitgesbackup)", &["sitgesbackup"])
            .save_file()
    })
    .await
    .map_err(|e| format!("Error abriendo diálogo de guardado: {e}"))?;

    let Some(mut path) = picked else {
        return Ok(serde_json::json!({
            "saved": false,
            "cancelled": true
        }));
    };

    if path.extension().and_then(|s| s.to_str()).unwrap_or("").to_lowercase() != "sitgesbackup" {
        path.set_extension("sitgesbackup");
    }

    fs::write(&path, data).map_err(|e| format!("No se pudo escribir el archivo: {e}"))?;
    Ok(serde_json::json!({
        "saved": true,
        "cancelled": false,
        "path": path.to_string_lossy().to_string()
    }))
}

#[tauri::command]
async fn save_text_file_dialog(
    title: String,
    default_name: String,
    filter_label: String,
    extension: String,
    content: String,
) -> Result<serde_json::Value, String> {
    let ext_clean = extension.trim_start_matches('.').to_lowercase();
    let ext_for_filter = ext_clean.clone();
    let picked = tauri::async_runtime::spawn_blocking(move || {
        let mut dlg = rfd::FileDialog::new()
            .set_title(&title)
            .set_file_name(&default_name);
        if !ext_for_filter.is_empty() {
            dlg = dlg.add_filter(&filter_label, &[ext_for_filter.as_str()]);
        }
        dlg.save_file()
    })
    .await
    .map_err(|e| format!("Error abriendo diálogo de guardado: {e}"))?;

    let Some(mut path) = picked else {
        return Ok(serde_json::json!({
            "saved": false,
            "cancelled": true
        }));
    };

    if !ext_clean.is_empty()
        && path
            .extension()
            .and_then(|s| s.to_str())
            .unwrap_or("")
            .to_lowercase()
            != ext_clean
    {
        path.set_extension(&ext_clean);
    }

    fs::write(&path, content.as_bytes()).map_err(|e| format!("No se pudo escribir el archivo: {e}"))?;
    Ok(serde_json::json!({
        "saved": true,
        "cancelled": false,
        "path": path.to_string_lossy().to_string()
    }))
}

#[tauri::command]
fn get_shell_info() -> serde_json::Value {
    serde_json::json!({
        "app": "Sitges Home",
        "slug": "sitges-home",
        "license": "GPL-3.0-only",
        "overlay_window": "voice-overlay"
    })
}

fn build_tray_icon_with_badge(
    app: &tauri::AppHandle,
    dot_rgba: Option<[u8; 4]>,
) -> Option<tauri::image::Image<'static>> {
    let base = app.default_window_icon()?;
    let w = base.width();
    let h = base.height();
    let mut rgba = base.rgba().to_vec();

    if let Some(color) = dot_rgba {
        let radius = ((w.min(h) as f32) * 0.22).max(3.0);
        let border = radius + 1.5;
        let cx = (w as f32) - border - 1.0;
        let cy = (h as f32) - border - 1.0;
        for y in 0..h {
            for x in 0..w {
                let dx = (x as f32) - cx;
                let dy = (y as f32) - cy;
                let dist = (dx * dx + dy * dy).sqrt();
                if dist <= border {
                    let idx = ((y * w + x) * 4) as usize;
                    if idx + 3 < rgba.len() {
                        if dist <= radius {
                            rgba[idx] = color[0];
                            rgba[idx + 1] = color[1];
                            rgba[idx + 2] = color[2];
                            rgba[idx + 3] = color[3];
                        } else {
                            rgba[idx] = 11;
                            rgba[idx + 1] = 18;
                            rgba[idx + 2] = 32;
                            rgba[idx + 3] = 255;
                        }
                    }
                }
            }
        }
    }
    Some(tauri::image::Image::new_owned(rgba, w, h))
}

#[tauri::command]
fn update_tray_state(
    app: tauri::AppHandle,
    listening: bool,
    mic_muted: bool,
    keep_awake: bool,
    tooltip: String,
) -> Result<(), String> {
    if let Some(state) = app.try_state::<TrayItemsState>() {
        if let Ok(guard) = state.toggle_listen.lock() {
            if let Some(item) = guard.as_ref() {
                let label = if listening {
                    "Detener escucha"
                } else {
                    "Activar escucha"
                };
                let _ = item.set_text(label);
            }
        }
        if let Ok(guard) = state.toggle_mic.lock() {
            if let Some(item) = guard.as_ref() {
                let label = if mic_muted {
                    "Activar micrófono"
                } else {
                    "Silenciar micrófono"
                };
                let _ = item.set_text(label);
            }
        }
        if let Ok(guard) = state.toggle_keep_awake.lock() {
            if let Some(item) = guard.as_ref() {
                let label = if keep_awake {
                    "Desactivar mantener PC despierta"
                } else {
                    "Mantener PC despierta"
                };
                let _ = item.set_text(label);
            }
        }
    }
    if let Some(tray) = app.tray_by_id("main-tray") {
        let _ = tray.set_tooltip(Some(tooltip));
        let dot = if mic_muted {
            Some([244, 63, 94, 255]) // #F43F5E (mic silenciado)
        } else if listening {
            Some([16, 185, 129, 255]) // #10B981 (escuchando)
        } else {
            None // logo oficial limpio en pausa
        };
        if let Some(img) = build_tray_icon_with_badge(&app, dot) {
            let _ = tray.set_icon(Some(img));
        }
    }
    Ok(())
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
                let top_center_margin = (76.0 * scale) as i32;
                let pos_key = position.as_deref().unwrap_or("top_center");
                let (px, py) = match pos_key {
                    "bottom_center" => (mx + (mw - win_w) / 2, my + mh - win_h - margin),
                    "top_right" => (mx + mw - win_w - margin, my + margin),
                    "bottom_right" => (mx + mw - win_w - margin, my + mh - win_h - margin),
                    _ => (mx + (mw - win_w) / 2, my + top_center_margin),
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

fn resolve_packaged_backend_exe(app: &tauri::AppHandle) -> Option<PathBuf> {
    let res_dir = app.path().resource_dir().ok()?;
    let candidates = [
        res_dir.join("backend").join("sitges-backend.exe"),
        res_dir
            .join("resources")
            .join("backend")
            .join("sitges-backend.exe"),
    ];
    candidates.into_iter().find(|p| p.is_file())
}

fn wait_for_backend_port(timeout_ms: u64) {
    let addr: SocketAddr = "127.0.0.1:8765".parse().unwrap();
    let deadline = Instant::now() + Duration::from_millis(timeout_ms);
    while Instant::now() < deadline {
        if TcpStream::connect_timeout(&addr, Duration::from_millis(120)).is_ok() {
            return;
        }
        std::thread::sleep(Duration::from_millis(150));
    }
}

fn start_packaged_backend_if_release(app: &tauri::AppHandle) {
    // En desarrollo (`npm run dev:tauri`), el backend corre en .venv vía scripts/dev.mjs.
    #[cfg(not(debug_assertions))]
    {
        if let Some(exe_path) = resolve_packaged_backend_exe(app) {
            let mut cmd = Command::new(&exe_path);
            if let Some(parent) = exe_path.parent() {
                cmd.current_dir(parent);
            }
            cmd.stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null());
            #[cfg(target_os = "windows")]
            cmd.creation_flags(CREATE_NO_WINDOW);

            if let Ok(child) = cmd.spawn() {
                if let Some(state) = app.try_state::<BackendProcessState>() {
                    if let Ok(mut guard) = state.child.lock() {
                        *guard = Some(child);
                    }
                }
                wait_for_backend_port(3000);
            }
        }
    }
    #[cfg(debug_assertions)]
    {
        let _ = app;
    }
}

fn stop_sidecar_if_running(app: &tauri::AppHandle) {
    if let Some(state) = app.try_state::<BackendProcessState>() {
        if let Ok(mut guard) = state.child.lock() {
            if let Some(mut child) = guard.take() {
                let pid = child.id();
                #[cfg(target_os = "windows")]
                {
                    let mut tk = Command::new("taskkill");
                    tk.args(["/PID", &pid.to_string(), "/T", "/F"])
                        .stdin(Stdio::null())
                        .stdout(Stdio::null())
                        .stderr(Stdio::null())
                        .creation_flags(CREATE_NO_WINDOW);
                    let _ = tk.status();
                }
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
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

    let app = tauri::Builder::default()
        .manage(BackendProcessState {
            child: Mutex::new(None),
        })
        .manage(TrayItemsState {
            toggle_listen: Mutex::new(None),
            toggle_mic: Mutex::new(None),
            toggle_keep_awake: Mutex::new(None),
        })
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(win) = app.get_webview_window("main") {
                let _ = win.unminimize();
                let _ = win.show();
                let _ = win.set_focus();
            }
        }))
        .plugin(tauri_plugin_autostart::init(
            MacosLauncher::LaunchAgent,
            Some(vec!["--minimized"]),
        ))
        .invoke_handler(tauri::generate_handler![
            get_shell_info,
            save_backup_dialog,
            save_text_file_dialog,
            set_voice_overlay,
            update_tray_state
        ])
        .setup(|app| {
            start_packaged_backend_if_release(app.handle());

            let toggle_i = MenuItem::with_id(
                app,
                "toggle_window",
                "Abrir / Ocultar Sitges Home",
                true,
                None::<&str>,
            )?;
            let listen_i = MenuItem::with_id(
                app,
                "toggle_listen",
                "Activar escucha",
                true,
                None::<&str>,
            )?;
            let mute_mic_i = MenuItem::with_id(
                app,
                "toggle_mic",
                "Silenciar micrófono",
                true,
                None::<&str>,
            )?;
            let ka_i = MenuItem::with_id(
                app,
                "toggle_keep_awake",
                "Mantener PC despierta",
                true,
                None::<&str>,
            )?;
            let quit_i = MenuItem::with_id(app, "quit", "Salir", true, None::<&str>)?;

            if let Some(state) = app.try_state::<TrayItemsState>() {
                *state.toggle_listen.lock().unwrap() = Some(listen_i.clone());
                *state.toggle_mic.lock().unwrap() = Some(mute_mic_i.clone());
                *state.toggle_keep_awake.lock().unwrap() = Some(ka_i.clone());
            }

            let menu = Menu::with_items(
                app,
                &[&toggle_i, &listen_i, &mute_mic_i, &ka_i, &quit_i],
            )?;

            let mut tray_builder = TrayIconBuilder::with_id("main-tray")
                .menu(&menu)
                .tooltip("Sitges Home · Voz en pausa")
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "toggle_window" => toggle_main_window(app),
                    "toggle_listen" => {
                        let _ = app.emit("tray:toggle-listen", ());
                    }
                    "toggle_mic" => {
                        let _ = app.emit("tray:toggle-mic", ());
                    }
                    "toggle_keep_awake" => {
                        let _ = app.emit("tray:toggle-keep-awake", ());
                    }
                    "quit" => {
                        if let Some(main_win) = app.get_webview_window("main") {
                            save_main_window_state(app, &main_win);
                        }
                        stop_sidecar_if_running(app);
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

            // Restaurar estado de la ventana principal (maximizada por defecto la primera vez; no aplica al overlay)
            let start_minimized = std::env::args().any(|a| a == "--minimized");
            if let Some(main_win) = app.get_webview_window("main") {
                if start_minimized {
                    let _ = main_win.hide();
                } else {
                    match load_main_window_state(app.handle()) {
                        None => {
                            let _ = main_win.maximize();
                        }
                        Some(st) => {
                            if st.maximized {
                                let _ = main_win.maximize();
                            } else {
                                if let (Some(w), Some(h)) = (st.width, st.height) {
                                    if w >= 640 && h >= 480 {
                                        let _ = main_win.set_size(Size::Physical(PhysicalSize::new(w, h)));
                                    }
                                }
                                if let (Some(x), Some(y)) = (st.x, st.y) {
                                    let _ = main_win.set_position(Position::Physical(PhysicalPosition::new(x, y)));
                                }
                            }
                        }
                    }
                }
            }

            Ok(())
        })
        .on_window_event(|window, event| {
            if window.label() == "main" {
                match event {
                    WindowEvent::Resized(_) | WindowEvent::Moved(_) => {
                        if let Some(win) = window.app_handle().get_webview_window("main") {
                            save_main_window_state(window.app_handle(), &win);
                        }
                    }
                    WindowEvent::CloseRequested { api, .. } => {
                        if let Some(win) = window.app_handle().get_webview_window("main") {
                            save_main_window_state(window.app_handle(), &win);
                        }
                        let _ = window.hide();
                        api.prevent_close();
                    }
                    _ => {}
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("Error construyendo Sitges Home");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            stop_sidecar_if_running(app_handle);
        }
    });
}
