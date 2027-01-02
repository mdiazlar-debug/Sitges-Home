"""Tests unitarios para Radio Browser, migración idempotente, M3U/PLS, 401 en /remote y backup."""

from __future__ import annotations

import asyncio
import os
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient


def run_tests() -> None:
    tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    tmp_path = Path(tmp_dir.name)
    os.environ["SITGES_HOME_DATA_DIR"] = str(tmp_path)

    from backend.core.backup import export_backup_bytes, import_backup_bytes
    from backend.core.config import config_manager
    from backend.core.mobile_remote import RemoteManager
    from backend.core.radio_ambient import (
        RadioAmbientManager,
        RadioBrowserClient,
        parse_playlist_text,
    )

    orig_data_dir = config_manager.data_dir
    orig_cfg_path = config_manager.config_path
    orig_db_path = config_manager.db_path
    config_manager.data_dir = tmp_path
    config_manager.config_path = tmp_path / "config.json"
    config_manager.db_path = tmp_path / "hub.db"
    config_manager._init_db()

    try:
        # =====================================================================
        # 1. Migración idempotente preservando emisoras previas
        # =====================================================================
        conn = sqlite3.connect(config_manager.db_path)
        try:
            conn.execute("DROP TABLE IF EXISTS radio_stations")
            conn.execute(
                """
                CREATE TABLE radio_stations (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    url TEXT NOT NULL,
                    favorite INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO radio_stations (id, name, url, favorite, created_at) VALUES (?, ?, ?, ?, ?)",
                ("old001", "Radio Vieja", "https://old.example.com/stream.mp3", 1, "2026-01-01T00:00:00Z"),
            )
            conn.commit()
        finally:
            conn.close()

        ram = RadioAmbientManager(db_path=config_manager.db_path)
        # Re-ejecutar _init_db() para confirmar idempotencia
        ram._init_db()
        st_old = ram.get_station("old001")
        assert st_old is not None and st_old["name"] == "Radio Vieja"
        assert st_old["source"] == "manual"
        assert st_old["volume_offset"] == 1.0
        assert st_old["is_hls"] is False
        print("[OK] 1. Migración idempotente de radio_stations preservando emisoras previas")

        # =====================================================================
        # 2. Mock Radio Browser: DNS fallback, hidebroken, normalización y rechazo no-http
        # =====================================================================
        client = RadioBrowserClient()

        class FakeResp:
            def __init__(self, status_code: int, payload: object):
                self.status_code = status_code
                self._payload = payload

            def raise_for_status(self) -> None:
                if self.status_code >= 400:
                    raise RuntimeError(f"HTTP {self.status_code}")

            def json(self) -> object:
                return self._payload

        call_hosts: list[str] = []
        raw_api_payload = [
            {
                "stationuuid": "uuid-ar-1",
                "name": "Urbana Play AR",
                "url": "https://stream.urbana.example/live.m3u8",
                "url_resolved": "https://cdn.urbana.example/live.m3u8",
                "country": "Argentina",
                "countrycode": "AR",
                "state": "Buenos Aires",
                "tags": "pop,noticias",
                "codec": "AAC",
                "bitrate": 128,
                "hls": 1,
                "favicon": "https://cdn.urbana.example/logo.png",
                "votes": 420,
                "clickcount": 1500,
            },
            {
                "stationuuid": "uuid-bad-1",
                "name": "Maliciosa JS",
                "url": "javascript:alert(1)",
                "url_resolved": "javascript:alert(1)",
                "favicon": "javascript:alert(2)",
            },
            {
                "stationuuid": "uuid-bad-2",
                "name": "Archivo local",
                "url": "file:///C:/Windows/win.ini",
                "url_resolved": "file:///C:/Windows/win.ini",
            },
            {
                "stationuuid": "uuid-ar-2",
                "name": "Radio Bad Favicon",
                "url": "http://radio2.example/stream.mp3",
                "url_resolved": "http://radio2.example/stream.mp3",
                "codec": "MP3",
                "bitrate": 96,
                "hls": 0,
                "favicon": "data:text/html,<script>alert(1)</script>",
            },
        ]

        async def fake_get(self_client, url: str, params=None, headers=None):
            call_hosts.append(url)
            assert headers.get("User-Agent") == "SitgesHome/1.0"
            assert params.get("hidebroken") == "true"
            # Primer espejo devuelve 503 -> debe rotar al segundo
            if "mirror1.example" in url:
                return FakeResp(503, {})
            return FakeResp(200, raw_api_payload)

        with patch.object(client, "discover_hosts", return_value=["mirror1.example", "mirror2.example"]), patch(
            "httpx.AsyncClient.get", new=fake_get
        ):
            found = asyncio.run(client.search(q="urbana", countrycode="AR", hidebroken=True))

        assert len(call_hosts) == 2 and "mirror1.example" in call_hosts[0] and "mirror2.example" in call_hosts[1]
        assert len(found) == 2, f"Debía filtrar las 2 URLs no-http: {found}"
        assert found[0]["station_uuid"] == "uuid-ar-1" and found[0]["is_hls"] is True
        assert found[0]["favicon_url"] == "https://cdn.urbana.example/logo.png"
        assert found[1]["station_uuid"] == "uuid-ar-2" and found[1]["favicon_url"] is None
        print("[OK] 2. Radio Browser (rotación de espejos 503, hidebroken, normalización y rechazo no-http)")

        # =====================================================================
        # 3. Duplicados por station_uuid + refresh de URL
        # =====================================================================
        s1 = ram.create_station(
            "Urbana Play AR",
            "https://cdn.urbana.example/live.m3u8",
            source="radio_browser",
            station_uuid="uuid-ar-1",
            country_code="AR",
            tags="pop,noticias",
            codec="AAC",
            bitrate=128,
            is_hls=True,
            favicon_url="https://cdn.urbana.example/logo.png",
            volume_offset=0.85,
        )
        s1_dup = ram.create_station(
            "Urbana Play Duplicada",
            "https://otro.example/live.mp3",
            source="radio_browser",
            station_uuid="uuid-ar-1",
        )
        assert s1["id"] == s1_dup["id"], "Debía evitar duplicado por station_uuid"

        with patch.object(
            ram.browser,
            "fetch_by_uuid",
            new=AsyncMock(
                return_value={
                    "url_resolved": "https://cdn2.urbana.example/new.m3u8",
                    "codec": "AAC+",
                    "bitrate": 192,
                    "is_hls": True,
                    "favicon_url": "https://cdn2.urbana.example/logo.png",
                    "tags": "pop,noticias,ar",
                }
            ),
        ):
            refreshed = asyncio.run(ram.refresh_station(s1["id"]))
        assert refreshed["url"] == "https://cdn2.urbana.example/new.m3u8"
        assert refreshed["bitrate"] == 192 and refreshed["codec"] == "AAC+"
        print("[OK] 3. Deduplicación por station_uuid y refresh de URL")

        # =====================================================================
        # 4. Import .m3u y .pls (rechaza inválidos, respeta tope, omite duplicados) + Export .m3u
        # =====================================================================
        m3u_sample = (
            "#EXTM3U\n"
            "#EXTINF:-1,Radio M3U Uno\n"
            "https://m3u.example/uno.mp3\n"
            "#EXTINF:-1,Mala JS\n"
            "javascript:evil()\n"
            "#EXTINF:-1,Duplicada\n"
            "https://m3u.example/uno.mp3\n"
        )
        imp_m3u = ram.import_playlist_text(m3u_sample)
        assert imp_m3u["imported_count"] == 1
        assert imp_m3u["skipped_invalid"] == 1
        assert imp_m3u["skipped_duplicates"] == 1

        pls_sample = (
            "[playlist]\n"
            "NumberOfEntries=2\n"
            "File1=https://pls.example/jazz.aac\n"
            "Title1=Jazz PLS\n"
            "File2=file:///etc/passwd\n"
            "Title2=Local Malo\n"
        )
        imp_pls = ram.import_playlist_text(pls_sample)
        assert imp_pls["imported_count"] == 1
        assert imp_pls["skipped_invalid"] == 1

        # Verificar tope de entradas
        big_m3u = "#EXTM3U\n" + "\n".join(f"https://bulk.example/{i}.mp3" for i in range(15))
        parsed_cap = parse_playlist_text(big_m3u, max_entries=5)
        assert len(parsed_cap["entries"]) == 5 and parsed_cap["truncated"] is True

        # Export M3U con nosniff desde FastAPI app
        from backend.main import app as main_app

        main_client = TestClient(main_app)
        exp_resp = main_client.get("/api/radio/stations/export-m3u")
        assert exp_resp.status_code == 200
        assert exp_resp.headers.get("x-content-type-options") == "nosniff"
        assert "attachment" in (exp_resp.headers.get("content-disposition") or "")
        assert "#EXTM3U" in exp_resp.text and "Jazz PLS" in exp_resp.text
        print("[OK] 4. Import .m3u/.pls (seguro, tope, deduplicación) y Export .m3u con nosniff")

        # =====================================================================
        # 5. Protección 401 en todos los nuevos endpoints /remote/api/radio/*
        # =====================================================================
        rm = RemoteManager()
        rclient = TestClient(rm.app)
        assert rclient.get("/remote/api/radio/browser/search?q=rock").status_code == 401
        assert rclient.get("/remote/api/radio/browser/tags").status_code == 401
        assert rclient.post("/remote/api/radio/browser/click/uuid-ar-1").status_code == 401
        assert rclient.post("/remote/api/radio/preview", json={"url": "https://a.b/c.mp3", "title": "X"}).status_code == 401
        assert rclient.post("/remote/api/radio/stations", json={"name": "X", "url": "https://a.b/c.mp3"}).status_code == 401
        assert rclient.post(f"/remote/api/radio/stations/{s1['id']}/refresh").status_code == 401
        assert rclient.post("/remote/api/radio/stations/import-m3u", json={"text": "#EXTM3U"}).status_code == 401
        assert rclient.get("/remote/api/radio/stations/export-m3u").status_code == 401
        print("[OK] 5. Protección 401 en todos los nuevos endpoints /remote/api/radio/*")

        # =====================================================================
        # 6. Backup/restore conserva nuevos metadatos de radios
        # =====================================================================
        blob, _meta = export_backup_bytes("ClaveRadioBackup99!", include_secrets=False)
        conn = sqlite3.connect(config_manager.db_path)
        try:
            conn.execute("DELETE FROM radio_stations")
            conn.commit()
        finally:
            conn.close()
        assert len(ram.list_stations()) == 0

        res_imp = import_backup_bytes(blob, "ClaveRadioBackup99!", restore_secrets=False)
        assert res_imp["ok"] is True
        restored = ram.get_station_by_uuid("uuid-ar-1")
        assert restored is not None
        assert restored["source"] == "radio_browser"
        assert restored["country_code"] == "AR"
        assert restored["codec"] == "AAC+"
        assert restored["bitrate"] == 192
        assert restored["is_hls"] is True
        assert restored["volume_offset"] == 0.85
        print("[OK] 6. Backup/restore conserva todos los nuevos metadatos de radio_stations")

    finally:
        config_manager.data_dir = orig_data_dir
        config_manager.config_path = orig_cfg_path
        config_manager.db_path = orig_db_path

    print("\nTODOS LOS TESTS DE RADIO BROWSER PASARON OK")


if __name__ == "__main__":
    run_tests()
