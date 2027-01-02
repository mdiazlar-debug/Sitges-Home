# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Sitges Home backend (--onedir, console=False)."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
BACKEND_DIR = ROOT / "backend"

datas = []
binaries = []
hiddenimports = [
    # Uvicorn / FastAPI / Starlette / WebSockets
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "websockets",
    "websockets.legacy",
    "websockets.legacy.server",
    # Keyring Windows backend
    "keyring.backends.Windows",
    "win32ctypes",
    "win32ctypes.pywin32",
    "win32ctypes.core",
    # Audio / COM / Windows
    "pycaw",
    "pycaw.pycaw",
    "comtypes",
    "comtypes.stream",
    "sounddevice",
    # Domótica / Cripto / Red
    "tinytuya",
    "tuya_sharing",
    "androidtvremote2",
    "cryptography",
    "cryptography.hazmat.primitives.ciphers.aead",
    "cryptography.hazmat.primitives.kdf.scrypt",
    "edge_tts",
    "httpx",
    "PIL",
    "qrcode",
    "qrcode.image.svg",
    # Fixtures dinámicos cargados por FixtureLoader via importlib.import_module
    "backend.fixtures.android_tv.fixture",
    "backend.fixtures.home_assistant.fixture",
    "backend.fixtures.launcher.fixture",
    "backend.fixtures.media_keys.fixture",
    "backend.fixtures.sonoff_lan.fixture",
    "backend.fixtures.system_pc.fixture",
    "backend.fixtures.tuya_lan.fixture",
    "backend.fixtures.wake_on_lan.fixture",
    "backend.core.advanced_devices",
]

# Incluir únicamente los manifest.json de cada fixture (nunca datos de usuario)
for manifest in sorted((BACKEND_DIR / "fixtures").glob("*/manifest.json")):
    rel_parent = manifest.parent.relative_to(ROOT)
    datas.append((str(manifest), str(rel_parent)))

# Incluir assets estáticos del Remoto móvil PWA (icon-192.png, icon-512.png)
static_remote = BACKEND_DIR / "static" / "remote"
if static_remote.is_dir():
    for asset in sorted(static_remote.glob("*")):
        if asset.is_file():
            datas.append((str(asset), str(Path("backend") / "static" / "remote")))

# Incluir cliente OAuth Desktop embebido si existe localmente durante el build (ignorado en Git)
embedded_oauth = BACKEND_DIR / "oauth_client_embedded.json"
if embedded_oauth.is_file():
    datas.append((str(embedded_oauth), "backend"))

# Recolectar librerías con binarios nativos / DLLs / datos internos
for pkg in (
    "vosk",
    "faster_whisper",
    "ctranslate2",
    "onnxruntime",
    "sounddevice",
    "_sounddevice_data",
    "tokenizers",
    "av",
    "certifi",
    "tuya_sharing",
    "androidtvremote2",
):
    try:
        p_datas, p_bins, p_hidden = collect_all(pkg)
        datas += p_datas
        binaries += p_bins
        hiddenimports += p_hidden
    except Exception:
        pass

# WinRT SMTC (opcional según entorno)
for pkg in ("winrt", "winrt.runtime", "winrt.windows.media.control", "winrt.windows.foundation"):
    try:
        hiddenimports += collect_submodules(pkg)
    except Exception:
        pass

a = Analysis(
    [str(BACKEND_DIR / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "scipy",
        "pytest",
        "IPython",
        "jupyter",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="sitges-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "src-tauri" / "icons" / "icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="sitges-backend",
)
