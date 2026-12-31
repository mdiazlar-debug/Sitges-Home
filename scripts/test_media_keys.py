"""Quick diagnostic script for Windows media keys (SendInput).

Usage (from sitges-home/):
    .venv\\Scripts\\python.exe scripts\\test_media_keys.py
    .venv\\Scripts\\python.exe scripts\\test_media_keys.py --actions play_pause
"""

from __future__ import annotations

import argparse
import ctypes
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core.os_adapter import _INPUT, os_adapter  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Prueba de teclas multimedia Windows (SendInput)")
    parser.add_argument(
        "--actions",
        nargs="+",
        default=["play_pause", "next", "previous"],
        help="Acciones a probar (ej: play_pause next previous)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.25,
        help="Pausa en segundos entre cada acción",
    )
    args = parser.parse_args()

    print(f"Platform: {os_adapter.platform_name} | pointer_bytes={ctypes.sizeof(ctypes.c_void_p)}")
    print(f"sizeof(INPUT) = {ctypes.sizeof(_INPUT)} bytes (esperado en x64: 40)")
    print("-" * 60)

    for action in args.actions:
        res = os_adapter.send_media_key(action)
        print(
            f"action={action:<10} | ok={res.get('ok')} | "
            f"sizeof(INPUT)={res.get('sizeof_input')} | "
            f"inserted={res.get('inserted')}/{res.get('expected')} | "
            f"last_error={res.get('last_error')} | method={res.get('method')}"
        )
        time.sleep(args.delay)


if __name__ == "__main__":
    main()
