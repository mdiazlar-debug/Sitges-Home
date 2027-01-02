"""Tests unitarios para Fogata, IP LAN del host, CSS dark inputs y mapeo climático."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from unittest.mock import patch


def run_tests() -> None:
    root = Path(__file__).resolve().parent.parent
    tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    os.environ["SITGES_HOME_DATA_DIR"] = tmp_dir.name

    # 1. Fogata en sonidos ambiente y voz Capa 1
    from backend.core.radio_ambient import AMBIENT_BY_ID, AMBIENT_SOUNDS
    from backend.core.router import hybrid_router

    assert "fireplace" in AMBIENT_BY_ID, "Falta 'fireplace' en AMBIENT_SOUNDS"
    assert any(a["id"] == "fireplace" and "Fogata" in a["name"] for a in AMBIENT_SOUNDS)

    for phrase in ("poné fogata", "poné sonido de fuego", "poné leña", "poné chimenea"):
        res = hybrid_router.route(phrase, simulate=True)
        assert res["layer"] == "layer1", f"Falló capa para {phrase!r}: {res}"
        assert res["intent"] == "ambient_play", f"Falló intent para {phrase!r}: {res}"
        assert res["params"]["ambient_id"] == "fireplace", f"Falló ambient_id para {phrase!r}: {res}"

    stop_res = hybrid_router.route("detené la fogata", simulate=True)
    assert stop_res["layer"] == "layer1" and stop_res["intent"] == "radio_stop"
    print("[OK] 1. Fogata en AMBIENT_SOUNDS y comandos de voz (fogata/fuego/leña/chimenea)")

    # 2. Detección de IP LAN (descartando 127.0.0.1 y 169.254.x.x)
    from backend.core.weather import detect_primary_lan_ip, network_info_service

    with patch("backend.core.mobile_remote.detect_lan_ips", return_value=["127.0.0.1", "169.254.10.2", "192.168.1.50"]):
        ip = detect_primary_lan_ip()
        assert ip == "192.168.1.50", f"Esperaba 192.168.1.50, obtuvo {ip}"

    # Verificar que get_network_info incluya ip y remote_port
    with patch("backend.core.weather.detect_primary_lan_ip", return_value="192.168.1.50"), patch.object(
        network_info_service, "_probe_windows_network", return_value={"online": True, "net_type": "wifi", "ssid": "MiWiFi"}
    ):
        info = network_info_service.get_network_info(force_refresh=True)
        assert info["ip"] == "192.168.1.50"
        assert info["ssid"] == "MiWiFi"
        assert isinstance(info["remote_port"], int)
    print("[OK] 2. Detección de IP LAN real (descarta loopback/APIPA y devuelve SSID + IP)")

    # 3. Revisión CSS: color-scheme: dark presente y SIN filter: invert(1)
    index_css = (root / "src" / "index.css").read_text(encoding="utf-8")
    mobile_py = (root / "backend" / "core" / "mobile_remote.py").read_text(encoding="utf-8")
    assert "color-scheme: dark;" in index_css
    assert "::-webkit-calendar-picker-indicator" in index_css
    assert "filter: invert(1)" not in index_css, "No debe usar filter: invert(1) sobre color-scheme: dark"
    assert "color-scheme: dark;" in mobile_py
    assert "filter: invert(1)" not in mobile_py, "No debe usar filter: invert(1) en /remote"
    print("[OK] 3. CSS dark inputs verificado (color-scheme: dark sin filter: invert(1))")

    # 4. Revisión de weatherTheme.ts (reglas de mapeo presentes)
    wt_ts = (root / "src" / "utils" / "weatherTheme.ts").read_text(encoding="utf-8")
    for token in ("sunny_hot", "clear_night", "partly_cloudy", "cloudy", "fog", "drizzle", "rain", "storm", "snow", "hasWindGusts", "isCold"):
        assert token in wt_ts, f"Falta estado climático {token} en weatherTheme.ts"
    print("[OK] 4. Estados climáticos presentes en weatherTheme.ts")

    print("\nTODOS LOS TESTS DE MEJORAS PASARON OK")


if __name__ == "__main__":
    run_tests()
