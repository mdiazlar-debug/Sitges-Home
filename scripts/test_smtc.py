"""Quick test script for Windows SMTC (GlobalSystemMediaTransportControls).

Usage (from sitges-home/):
    .venv\\Scripts\\python.exe scripts\\test_smtc.py
    .venv\\Scripts\\python.exe scripts\\test_smtc.py --try-actions
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core.os_adapter import os_adapter  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Diagnóstico Windows SMTC en Sitges Home")
    parser.add_argument(
        "--try-actions",
        action="store_true",
        help="Probar también play_pause y seek_relative(+10) sobre la sesión actual",
    )
    args = parser.parse_args()

    session = os_adapter.get_media_session()
    print("=== Sesión SMTC detectada ===")
    print(json.dumps(session, indent=2, ensure_ascii=False))

    if args.try_actions:
        print("\n=== Prueba play_pause ===")
        print(json.dumps(os_adapter.send_media_key("play_pause"), indent=2, ensure_ascii=False))
        print("\n=== Prueba seek_relative(+10) ===")
        print(json.dumps(os_adapter.seek_relative(10), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
