# Sitges Home

Aplicación de escritorio todo-en-uno de código abierto (`GPL-3.0-only`) para controlar una PC o notebook conectada a una TV, con lanzador visual multi-monitor, control multimedia, prevención de suspensión (Keep-Awake) y arquitectura modular de fixtures.

## Arquitectura (Fase 1)

- **Shell de escritorio**: Tauri v2 + bandeja del sistema (System Tray) + plugin de autoarranque en Windows.
- **Interfaz**: React + TypeScript + Vite + Tailwind CSS + Lucide React (`Inter`, paleta oscura `#0B1220` / `#0F172A` / `#0EA5E9` / `#10B981`).
- **Backend local**: Python + FastAPI + Uvicorn + WebSockets + SQLite (`hub.db`) + `keyring`.
- **Capa multiplataforma**: `backend/core/os_adapter.py` aísla las llamadas al sistema operativo (implementación Windows completa en Fase 1 y stubs preparados para Linux/macOS).
- **Fixtures modulares (Opción C)**: `backend/fixtures/<id>/manifest.json` + `fixture.py`. En Fase 1 se incluyen `launcher`, `media_keys` y `system_pc`.
- **Modo Invitado (sin cuenta obligatoria)**: Sitges Home funciona al 100% sin iniciar sesión en Google. El respaldo en Google Drive será opcional en Fase 4.

## Requisitos de desarrollo

- **Node.js** 20+ y **npm**
- **Rust / Cargo** (para compilar Tauri v2 en Windows)
- **Python** 3.11+ (probado en Fase 1 con Python 3.14)

> **Nota para Fase 2 (Voz, SMTC y PyInstaller):** si en tu máquina usás Python 3.14, verificá al iniciar la Fase 2 la disponibilidad de wheels precompilados para `vosk`, `webrtcvad`, `faster-whisper` y Windows SMTC (`GlobalSystemMediaTransportControls` para controlar reproducción y salto `±10s` sin depender de foco ni WebView2), o creá un entorno virtual `.venv` con Python 3.11/3.12.
>
> **Nota sobre permisos (UIPI en Windows):** ejecutá Sitges Home como usuario estándar (sin elevar a Administrador) para evitar bloqueos de UIPI al enviar eventos multimedia hacia reproductores que corren en nivel normal.

## Cómo ejecutar en desarrollo

1. Instalar dependencias de Python (recomendado dentro de `.venv`):
   ```powershell
   python -m pip install -r backend/requirements.txt
   ```
2. Instalar dependencias de Node:
   ```powershell
   npm install
   ```
3. Iniciar backend + interfaz web:
   ```powershell
   npm run dev
   ```
4. Iniciar backend + aplicación de escritorio Tauri v2:
   ```powershell
   npm run dev:tauri
   ```

> `scripts/dev.mjs` agrega automáticamente `C:\Program Files\nodejs` y `%USERPROFILE%\.cargo\bin` al `PATH` en Windows si no estuvieran cargados en tu terminal actual.

## Licencia

Distribuido bajo licencia `GPL-3.0-only`.
