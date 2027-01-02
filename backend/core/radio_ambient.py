"""Módulo de Radios en vivo (Manual + Radio Browser + M3U/PLS) y Sonidos ambiente con fade-out.

- Sonidos ambiente 100% offline generados en frontend con Web Audio API
  (ruido blanco, rosa, marrón, lluvia suave, viento suave, fogata).
- Radios en vivo configurables por el usuario en SQLite (`radio_stations`),
  con migración idempotente, directorio público radio-browser.info (descubrimiento DNS
  dinámico + rotación + caché 5 min), import/export .m3u/.pls y soporte HLS.
- Estado sincronizado entre escritorio, voz (Capa 1) y `/remote`.
- Temporizador de apagado progresivo (fade-out) + atenuación (ducking)
  suave mientras Sitges Home habla por TTS.
"""
from __future__ import annotations

import asyncio
import configparser
import io
import logging
import random
import re
import socket
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Coroutine
from urllib.parse import urlparse

import httpx

from .config import config_manager

logger = logging.getLogger("sitges_home.radio")

RADIO_USER_AGENT = "SitgesHome/1.0"
RADIO_BROWSER_DNS_HOST = "all.api.radio-browser.info"
RADIO_BROWSER_FALLBACK_HOSTS = [
    "de1.api.radio-browser.info",
    "de2.api.radio-browser.info",
    "fi1.api.radio-browser.info",
]
RADIO_CACHE_TTL_S = 300.0  # 5 minutos
MAX_PLAYLIST_BYTES = 512 * 1024  # 512 KB
MAX_PLAYLIST_ENTRIES = 200

POPULAR_DEFAULT_TAGS = [
    "noticias",
    "rock",
    "pop",
    "folklore",
    "jazz",
    "lofi",
    "ambient",
    "classical",
    "electronic",
    "cumbia",
    "tango",
    "sports",
]

AMBIENT_SOUNDS: list[dict[str, str]] = [
    {
        "id": "white",
        "name": "Ruido blanco",
        "description": "Espectro uniforme para enmascarar ruidos de fondo.",
        "category": "noise",
    },
    {
        "id": "pink",
        "name": "Ruido rosa",
        "description": "Frecuencias balanceadas, más cálido y suave al oído.",
        "category": "noise",
    },
    {
        "id": "brown",
        "name": "Ruido marrón",
        "description": "Tono grave y profundo, ideal para descansar o concentrarse.",
        "category": "noise",
    },
    {
        "id": "rain",
        "name": "Lluvia suave",
        "description": "Lluvia constante filtrada, 100% generada localmente.",
        "category": "nature",
    },
    {
        "id": "wind",
        "name": "Viento suave",
        "description": "Brisa modulada suavemente, sin necesidad de internet.",
        "category": "nature",
    },
    {
        "id": "fireplace",
        "name": "Fogata (leña crepitando)",
        "description": "Brasas cálidas con crepiteo suave y chispazos ocasionales, 100% offline.",
        "category": "nature",
    },
]

AMBIENT_BY_ID: dict[str, dict[str, str]] = {item["id"]: item for item in AMBIENT_SOUNDS}

ALLOWED_FADE_SECONDS = (15, 30, 60, 120)
ALLOWED_SOURCES = ("manual", "radio_browser", "m3u_import")


def clamp_volume_offset(val: float | int | None) -> float:
    try:
        f = float(1.0 if val is None else val)
    except Exception:
        f = 1.0
    return round(max(0.3, min(1.5, f)), 2)


def validate_stream_url(url: str) -> tuple[bool, str]:
    """Valida estrictamente que la URL sea http:// o https:// con host válido."""
    raw = (url or "").strip()
    if not raw:
        return False, "La URL del stream no puede estar vacía."
    if len(raw) > 2048:
        return False, "La URL es demasiado larga."
    if any(ord(ch) < 32 for ch in raw):
        return False, "La URL contiene caracteres inválidos."
    try:
        parsed = urlparse(raw)
    except Exception:
        return False, "La URL no tiene un formato válido."
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        return False, "Solo se permiten URLs con esquema http:// o https://."
    if not parsed.netloc or not parsed.hostname:
        return False, "La URL debe incluir un dominio o IP válido."
    return True, raw


def sanitize_optional_url(url: str | None) -> str | None:
    if not url:
        return None
    ok, clean = validate_stream_url(str(url))
    return clean if ok else None


def detect_is_hls(url: str, explicit_flag: Any = False) -> bool:
    if isinstance(explicit_flag, bool) and explicit_flag:
        return True
    if isinstance(explicit_flag, (int, float)) and int(explicit_flag) == 1:
        return True
    if isinstance(explicit_flag, str) and explicit_flag.strip().lower() in ("1", "true", "yes"):
        return True
    try:
        path = (urlparse(url).path or "").lower()
        if path.endswith(".m3u8") or ".m3u8" in path:
            return True
    except Exception:
        pass
    return False


def compute_fade_volume(
    base_volume: float,
    remaining_seconds: float | None,
    fade_seconds: int,
    *,
    ducked: bool = False,
    duck_factor: float = 0.18,
    volume_offset: float = 1.0,
) -> float:
    """Calcula el volumen efectivo (0.0–1.0) considerando offset individual, fade-out y ducking TTS."""
    vol = max(0.0, min(1.0, float(base_volume) * clamp_volume_offset(volume_offset)))
    if remaining_seconds is not None:
        if remaining_seconds <= 0:
            return 0.0
        fade = max(0, int(fade_seconds))
        if fade > 0 and remaining_seconds < fade:
            ratio = max(0.0, min(1.0, float(remaining_seconds) / float(fade)))
            vol *= ratio
    if ducked:
        vol *= max(0.0, min(1.0, float(duck_factor)))
    return round(max(0.0, min(1.0, vol)), 4)


def parse_playlist_text(text: str, max_entries: int = MAX_PLAYLIST_ENTRIES) -> dict[str, Any]:
    """Parsea texto .m3u / .m3u8 / .pls de forma segura (sin seguir URLs remotas).

    Retorna:
      {"entries": [{"name", "url", "is_hls"}], "skipped_invalid": int, "truncated": bool}
    """
    raw = text or ""
    if len(raw.encode("utf-8", errors="ignore")) > MAX_PLAYLIST_BYTES:
        raise ValueError("El archivo de lista supera el límite máximo de 512 KB.")

    entries: list[dict[str, Any]] = []
    skipped_invalid = 0
    truncated = False

    stripped = raw.lstrip("\ufeff \t\r\n")
    is_pls = stripped.lower().startswith("[playlist]") or bool(
        re.search(r"^\s*file\d+\s*=", stripped, flags=re.IGNORECASE | re.MULTILINE)
    )

    if is_pls:
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read_string(stripped)
        except Exception:
            # Fallback manual línea por línea si el .pls no tiene header [playlist]
            files: dict[str, str] = {}
            titles: dict[str, str] = {}
            for line in stripped.splitlines():
                m_f = re.match(r"^\s*file(\d+)\s*=\s*(.+)$", line, flags=re.IGNORECASE)
                if m_f:
                    files[m_f.group(1)] = m_f.group(2).strip()
                    continue
                m_t = re.match(r"^\s*title(\d+)\s*=\s*(.+)$", line, flags=re.IGNORECASE)
                if m_t:
                    titles[m_t.group(1)] = m_t.group(2).strip()
            for idx in sorted(files.keys(), key=lambda x: int(x)):
                if len(entries) >= max_entries:
                    truncated = True
                    break
                ok, clean_url = validate_stream_url(files[idx])
                if not ok:
                    skipped_invalid += 1
                    continue
                name = titles.get(idx) or urlparse(clean_url).hostname or f"Radio {idx}"
                entries.append(
                    {"name": name[:100], "url": clean_url, "is_hls": detect_is_hls(clean_url)}
                )
            return {"entries": entries, "skipped_invalid": skipped_invalid, "truncated": truncated}

        sec_name = next((s for s in parser.sections() if s.lower() == "playlist"), None)
        if sec_name:
            sec = parser[sec_name]
            file_keys = sorted(
                [k for k in sec.keys() if re.match(r"^file\d+$", k, flags=re.IGNORECASE)],
                key=lambda k: int(re.sub(r"\D", "", k) or "0"),
            )
            for fk in file_keys:
                if len(entries) >= max_entries:
                    truncated = True
                    break
                num = re.sub(r"\D", "", fk)
                raw_url = (sec.get(fk) or "").strip()
                ok, clean_url = validate_stream_url(raw_url)
                if not ok:
                    skipped_invalid += 1
                    continue
                title = (sec.get(f"title{num}") or "").strip() or urlparse(clean_url).hostname or f"Radio {num}"
                entries.append(
                    {"name": title[:100], "url": clean_url, "is_hls": detect_is_hls(clean_url)}
                )
        return {"entries": entries, "skipped_invalid": skipped_invalid, "truncated": truncated}

    # Formato M3U / M3U8 (o lista simple de URLs por línea)
    pending_name: str | None = None
    for raw_line in stripped.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF"):
            if "," in line:
                pending_name = line.split(",", 1)[1].strip() or None
            continue
        if line.startswith("#"):
            continue
        if len(entries) >= max_entries:
            truncated = True
            break
        ok, clean_url = validate_stream_url(line)
        if not ok:
            skipped_invalid += 1
            pending_name = None
            continue
        name = (pending_name or urlparse(clean_url).hostname or "Radio importada")[:100]
        entries.append(
            {"name": name, "url": clean_url, "is_hls": detect_is_hls(clean_url)}
        )
        pending_name = None

    return {"entries": entries, "skipped_invalid": skipped_invalid, "truncated": truncated}


class RadioBrowserClient:
    """Cliente liviano para el directorio público radio-browser.info con DNS dinámico y caché."""

    def __init__(self, cache_ttl_s: float = RADIO_CACHE_TTL_S) -> None:
        self._cache_ttl_s = cache_ttl_s
        self._hosts: list[str] = []
        self._hosts_expires_at: float = 0.0
        self._cache: dict[str, tuple[float, Any]] = {}

    def discover_hosts(self, force: bool = False) -> list[str]:
        now = time.monotonic()
        if not force and self._hosts and now < self._hosts_expires_at:
            return list(self._hosts)
        discovered: list[str] = []
        try:
            infos = socket.getaddrinfo(RADIO_BROWSER_DNS_HOST, 443, socket.AF_INET, socket.SOCK_STREAM)
            ips = list({info[4][0] for info in infos if info and info[4]})
            random.shuffle(ips)
            for ip in ips[:6]:
                try:
                    host, _, _ = socket.gethostbyaddr(ip)
                    if host and host not in discovered:
                        discovered.append(host.rstrip("."))
                except Exception:
                    continue
        except Exception as exc:
            logger.warning("[radio] DNS discovery falló para %s: %s", RADIO_BROWSER_DNS_HOST, exc)

        if not discovered:
            discovered = list(RADIO_BROWSER_FALLBACK_HOSTS)
            random.shuffle(discovered)

        self._hosts = discovered
        self._hosts_expires_at = now + 1800.0  # 30 min
        return list(self._hosts)

    def _cache_get(self, key: str) -> Any | None:
        item = self._cache.get(key)
        if not item:
            return None
        expires_at, val = item
        if time.monotonic() >= expires_at:
            self._cache.pop(key, None)
            return None
        return val

    def _cache_set(self, key: str, val: Any) -> None:
        if len(self._cache) > 120:
            # Limpieza simple
            now = time.monotonic()
            for k in [k for k, (exp, _) in self._cache.items() if exp <= now]:
                self._cache.pop(k, None)
        self._cache[key] = (time.monotonic() + self._cache_ttl_s, val)

    async def _request_json(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        method: str = "GET",
        timeout_s: float = 7.0,
    ) -> Any:
        hosts = self.discover_hosts()
        last_error: str = "No se pudo contactar a radio-browser.info."
        headers = {
            "User-Agent": RADIO_USER_AGENT,
            "Accept": "application/json",
        }
        timeout = httpx.Timeout(connect=4.0, read=timeout_s, write=4.0, pool=4.0)

        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            for host in hosts:
                url = f"https://{host}{path}"
                try:
                    resp = (
                        await client.post(url, params=params, headers=headers)
                        if method == "POST"
                        else await client.get(url, params=params, headers=headers)
                    )
                    if resp.status_code >= 500:
                        last_error = f"Espejo {host} devolvió HTTP {resp.status_code}"
                        logger.warning("[radio] %s; rotando espejo.", last_error)
                        continue
                    resp.raise_for_status()
                    return resp.json()
                except Exception as exc:
                    last_error = f"Espejo {host} falló ({type(exc).__name__})"
                    logger.warning("[radio] %s; rotando espejo.", last_error)
                    continue

        raise RuntimeError(last_error)

    @staticmethod
    def normalize_station(raw: dict[str, Any], saved_uuids: set[str] | None = None) -> dict[str, Any] | None:
        if not isinstance(raw, dict):
            return None
        raw_resolved = str(raw.get("url_resolved") or "").strip()
        raw_url = str(raw.get("url") or "").strip()
        ok_res, clean_res = validate_stream_url(raw_resolved) if raw_resolved else (False, "")
        ok_url, clean_url = validate_stream_url(raw_url) if raw_url else (False, "")
        primary_url = clean_res if ok_res else (clean_url if ok_url else "")
        if not primary_url:
            return None

        station_uuid = str(raw.get("stationuuid") or "").strip()
        name = str(raw.get("name") or "").strip()[:120]
        if not name:
            return None

        favicon = sanitize_optional_url(raw.get("favicon"))
        try:
            bitrate = max(0, int(raw.get("bitrate") or 0))
        except Exception:
            bitrate = 0
        try:
            votes = max(0, int(raw.get("votes") or 0))
        except Exception:
            votes = 0
        try:
            clickcount = max(0, int(raw.get("clickcount") or 0))
        except Exception:
            clickcount = 0

        is_hls = detect_is_hls(primary_url, raw.get("hls"))
        return {
            "station_uuid": station_uuid,
            "name": name,
            "url": clean_url if ok_url else primary_url,
            "url_resolved": primary_url,
            "country": str(raw.get("country") or "").strip()[:60],
            "country_code": str(raw.get("countrycode") or "").strip().upper()[:8],
            "state": str(raw.get("state") or "").strip()[:60],
            "tags": str(raw.get("tags") or "").strip()[:240],
            "codec": str(raw.get("codec") or "").strip().upper()[:24],
            "bitrate": bitrate,
            "is_hls": is_hls,
            "favicon_url": favicon,
            "votes": votes,
            "clickcount": clickcount,
            "already_saved": bool(station_uuid and saved_uuids and station_uuid in saved_uuids),
        }

    async def search(
        self,
        *,
        q: str = "",
        countrycode: str = "AR",
        tag: str = "",
        codec: str = "",
        bitrate_min: int = 0,
        hidebroken: bool = True,
        order: str = "clickcount",
        limit: int = 30,
        offset: int = 0,
        include_hls: bool = True,
        saved_uuids: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(50, int(limit)))
        safe_offset = max(0, int(offset))
        safe_order = order if order in ("clickcount", "votes", "name") else "clickcount"
        params: dict[str, Any] = {
            "hidebroken": "true" if hidebroken else "false",
            "order": safe_order,
            "reverse": "false" if safe_order == "name" else "true",
            "limit": safe_limit,
            "offset": safe_offset,
        }
        if q.strip():
            params["name"] = q.strip()
        if countrycode.strip():
            params["countrycode"] = countrycode.strip().upper()[:4]
        if tag.strip():
            params["tag"] = tag.strip().lower()
        if codec.strip():
            params["codec"] = codec.strip().upper()
        if int(bitrate_min) > 0:
            params["bitrateMin"] = int(bitrate_min)

        cache_key = "search:" + "&".join(f"{k}={params[k]}" for k in sorted(params.keys()))
        raw_list = self._cache_get(cache_key)
        if raw_list is None:
            logger.info("[radio] browser_search params=%s", params)
            raw_list = await self._request_json("/json/stations/search", params=params)
            if not isinstance(raw_list, list):
                raw_list = []
            self._cache_set(cache_key, raw_list)

        results: list[dict[str, Any]] = []
        for item in raw_list:
            norm = self.normalize_station(item, saved_uuids=saved_uuids)
            if not norm:
                continue
            if not include_hls and norm["is_hls"]:
                continue
            results.append(norm)
        return results

    async def get_tags(self, q: str = "", limit: int = 24) -> list[dict[str, Any]]:
        safe_limit = max(1, min(50, int(limit)))
        cache_key = f"tags:{q.strip().lower()}:{safe_limit}"
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached
        try:
            path = f"/json/tags/{q.strip().lower()}" if q.strip() else "/json/tags"
            raw_list = await self._request_json(
                path,
                params={"order": "stationcount", "reverse": "true", "hidebroken": "true", "limit": safe_limit},
                timeout_s=6.0,
            )
            tags = [
                {
                    "name": str(t.get("name") or "").strip(),
                    "stationcount": int(t.get("stationcount") or 0),
                }
                for t in (raw_list if isinstance(raw_list, list) else [])
                if str(t.get("name") or "").strip()
            ]
            if tags:
                self._cache_set(cache_key, tags)
                return tags
        except Exception as exc:
            logger.warning("[radio] browser_tags fallback por error: %s", exc)

        return [{"name": t, "stationcount": 0} for t in POPULAR_DEFAULT_TAGS]

    async def fetch_by_uuid(self, station_uuid: str) -> dict[str, Any] | None:
        uid = (station_uuid or "").strip()
        if not uid:
            return None
        raw_list = await self._request_json(f"/json/stations/byuuid/{uid}", timeout_s=7.0)
        if isinstance(raw_list, list) and raw_list:
            return self.normalize_station(raw_list[0])
        return None

    async def notify_click(self, station_uuid: str) -> bool:
        uid = (station_uuid or "").strip()
        if not uid:
            return False
        try:
            await self._request_json(f"/json/url/{uid}", method="GET", timeout_s=4.0)
            logger.info("[radio] browser_click ok uuid=%s", uid)
            return True
        except Exception as exc:
            logger.warning("[radio] browser_click ignorado uuid=%s: %s", uid, exc)
            return False


class RadioAmbientManager:
    """Gestiona emisoras guardadas, Radio Browser, M3U/PLS, reproducción sincronizada, fade-out y ducking."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._custom_db_path = db_path
        self._state_callback: Callable[[dict[str, Any]], Coroutine[Any, Any, None]] | None = None
        self.browser = RadioBrowserClient()
        self._playing: bool = False
        self._source_type: str | None = None  # "ambient" | "radio"
        self._source_id: str | None = None
        self._title: str = ""
        self._url: str | None = None
        self._is_hls: bool = False
        self._volume: float = 0.55
        self._volume_offset: float = 1.0
        self._ducked: bool = False
        self._sleep_end_ts: float | None = None
        self._sleep_total_seconds: int = 0
        self._fade_seconds: int = 60
        self._sleep_task: asyncio.Task[None] | None = None
        self._init_db()

    @property
    def db_path(self) -> Path:
        return self._custom_db_path or config_manager.db_path

    def set_state_callback(
        self, cb: Callable[[dict[str, Any]], Coroutine[Any, Any, None]] | None
    ) -> None:
        self._state_callback = cb

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS radio_stations (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    url TEXT NOT NULL,
                    favorite INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            # Migración idempotente de columnas extendidas (no rompe registros previos)
            existing_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(radio_stations)").fetchall()
            }
            migrations = [
                ("source", "ALTER TABLE radio_stations ADD COLUMN source TEXT NOT NULL DEFAULT 'manual'"),
                ("station_uuid", "ALTER TABLE radio_stations ADD COLUMN station_uuid TEXT"),
                ("country_code", "ALTER TABLE radio_stations ADD COLUMN country_code TEXT NOT NULL DEFAULT ''"),
                ("tags", "ALTER TABLE radio_stations ADD COLUMN tags TEXT NOT NULL DEFAULT ''"),
                ("codec", "ALTER TABLE radio_stations ADD COLUMN codec TEXT NOT NULL DEFAULT ''"),
                ("bitrate", "ALTER TABLE radio_stations ADD COLUMN bitrate INTEGER NOT NULL DEFAULT 0"),
                ("is_hls", "ALTER TABLE radio_stations ADD COLUMN is_hls INTEGER NOT NULL DEFAULT 0"),
                ("favicon_url", "ALTER TABLE radio_stations ADD COLUMN favicon_url TEXT"),
                ("volume_offset", "ALTER TABLE radio_stations ADD COLUMN volume_offset REAL NOT NULL DEFAULT 1.0"),
            ]
            for col_name, ddl in migrations:
                if col_name not in existing_cols:
                    conn.execute(ddl)
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_radio_stations_uuid
                ON radio_stations(station_uuid)
                WHERE station_uuid IS NOT NULL AND station_uuid != ''
                """
            )
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _row_to_station(r: sqlite3.Row) -> dict[str, Any]:
        keys = r.keys()
        url = str(r["url"])
        return {
            "id": str(r["id"]),
            "name": str(r["name"]),
            "url": url,
            "favorite": bool(r["favorite"]),
            "created_at": str(r["created_at"]),
            "source": str(r["source"]) if "source" in keys and r["source"] else "manual",
            "station_uuid": str(r["station_uuid"]) if "station_uuid" in keys and r["station_uuid"] else None,
            "country_code": str(r["country_code"]) if "country_code" in keys and r["country_code"] else "",
            "tags": str(r["tags"]) if "tags" in keys and r["tags"] else "",
            "codec": str(r["codec"]) if "codec" in keys and r["codec"] else "",
            "bitrate": int(r["bitrate"] or 0) if "bitrate" in keys else 0,
            "is_hls": bool(r["is_hls"]) if "is_hls" in keys else detect_is_hls(url),
            "favicon_url": str(r["favicon_url"]) if "favicon_url" in keys and r["favicon_url"] else None,
            "volume_offset": clamp_volume_offset(r["volume_offset"] if "volume_offset" in keys else 1.0),
        }

    # ------------------------------------------------------------------
    # CRUD de emisoras
    # ------------------------------------------------------------------

    def list_stations(self) -> list[dict[str, Any]]:
        self._init_db()
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM radio_stations ORDER BY favorite DESC, LOWER(name) ASC"
            ).fetchall()
            return [self._row_to_station(r) for r in rows]
        finally:
            conn.close()

    def get_saved_uuids(self) -> set[str]:
        self._init_db()
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT station_uuid FROM radio_stations WHERE station_uuid IS NOT NULL AND station_uuid != ''"
            ).fetchall()
            return {str(r["station_uuid"]) for r in rows}
        finally:
            conn.close()

    def get_station(self, station_id: str) -> dict[str, Any] | None:
        self._init_db()
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM radio_stations WHERE id = ?", (station_id,)).fetchone()
            return self._row_to_station(row) if row else None
        finally:
            conn.close()

    def get_station_by_uuid(self, station_uuid: str) -> dict[str, Any] | None:
        uid = (station_uuid or "").strip()
        if not uid:
            return None
        self._init_db()
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM radio_stations WHERE station_uuid = ?", (uid,)).fetchone()
            return self._row_to_station(row) if row else None
        finally:
            conn.close()

    def find_station_by_name(self, query: str) -> dict[str, Any] | None:
        """Busca una emisora guardada por coincidencia exacta o parcial insensible a acentos."""
        import unicodedata

        def _norm(text: str) -> str:
            nfkd = unicodedata.normalize("NFKD", (text or "").lower().strip())
            return "".join(ch for ch in nfkd if not unicodedata.combining(ch))

        q = _norm(query)
        if not q:
            return None
        stations = self.list_stations()
        for st in stations:
            if _norm(st["name"]) == q:
                return st
        for st in stations:
            nm = _norm(st["name"])
            if q in nm or nm in q:
                return st
        return None

    def create_station(
        self,
        name: str,
        url: str,
        favorite: bool = False,
        *,
        source: str = "manual",
        station_uuid: str | None = None,
        country_code: str = "",
        tags: str = "",
        codec: str = "",
        bitrate: int = 0,
        is_hls: bool | None = None,
        favicon_url: str | None = None,
        volume_offset: float = 1.0,
    ) -> dict[str, Any]:
        self._init_db()
        clean_name = (name or "").strip()[:120]
        if not clean_name:
            raise ValueError("El nombre de la emisora no puede estar vacío.")
        ok, clean_or_err = validate_stream_url(url)
        if not ok:
            raise ValueError(clean_or_err)

        clean_source = source if source in ALLOWED_SOURCES else "manual"
        clean_uuid = (station_uuid or "").strip() or None
        if clean_uuid:
            existing = self.get_station_by_uuid(clean_uuid)
            if existing is not None:
                return existing

        clean_favicon = sanitize_optional_url(favicon_url)
        hls_flag = detect_is_hls(clean_or_err, is_hls)
        vol_off = clamp_volume_offset(volume_offset)
        station_id = uuid.uuid4().hex[:10]
        now_iso = datetime.now(timezone.utc).isoformat()

        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO radio_stations (
                    id, name, url, favorite, created_at,
                    source, station_uuid, country_code, tags, codec, bitrate, is_hls, favicon_url, volume_offset
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    station_id,
                    clean_name,
                    clean_or_err,
                    1 if favorite else 0,
                    now_iso,
                    clean_source,
                    clean_uuid,
                    (country_code or "").strip().upper()[:8],
                    (tags or "").strip()[:240],
                    (codec or "").strip().upper()[:24],
                    max(0, int(bitrate or 0)),
                    1 if hls_flag else 0,
                    clean_favicon,
                    vol_off,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        logger.info("[radio] station_created name=%s id=%s source=%s", clean_name, station_id, clean_source)
        return self.get_station(station_id)  # type: ignore[return-value]

    def update_station(
        self,
        station_id: str,
        *,
        name: str | None = None,
        url: str | None = None,
        favorite: bool | None = None,
        tags: str | None = None,
        codec: str | None = None,
        bitrate: int | None = None,
        is_hls: bool | None = None,
        favicon_url: str | None = None,
        volume_offset: float | None = None,
    ) -> dict[str, Any] | None:
        existing = self.get_station(station_id)
        if not existing:
            return None
        new_name = existing["name"] if name is None else name.strip()[:120]
        if not new_name:
            raise ValueError("El nombre de la emisora no puede estar vacío.")
        new_url = existing["url"]
        if url is not None:
            ok, clean_or_err = validate_stream_url(url)
            if not ok:
                raise ValueError(clean_or_err)
            new_url = clean_or_err
        new_fav = existing["favorite"] if favorite is None else bool(favorite)
        new_tags = existing["tags"] if tags is None else tags.strip()[:240]
        new_codec = existing["codec"] if codec is None else codec.strip().upper()[:24]
        new_bitrate = existing["bitrate"] if bitrate is None else max(0, int(bitrate))
        new_hls = existing["is_hls"] if is_hls is None else detect_is_hls(new_url, is_hls)
        new_fav_url = existing["favicon_url"] if favicon_url is None else sanitize_optional_url(favicon_url)
        new_vol_off = existing["volume_offset"] if volume_offset is None else clamp_volume_offset(volume_offset)

        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE radio_stations
                SET name=?, url=?, favorite=?, tags=?, codec=?, bitrate=?, is_hls=?, favicon_url=?, volume_offset=?
                WHERE id=?
                """,
                (
                    new_name,
                    new_url,
                    1 if new_fav else 0,
                    new_tags,
                    new_codec,
                    new_bitrate,
                    1 if new_hls else 0,
                    new_fav_url,
                    new_vol_off,
                    station_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()

        # Si está sonando esta emisora, reflejar el nuevo volume_offset en vivo
        if self._playing and self._source_type == "radio" and self._source_id == station_id:
            self._volume_offset = new_vol_off
            self._title = new_name

        logger.info("[radio] station_updated name=%s id=%s", new_name, station_id)
        return self.get_station(station_id)

    def delete_station(self, station_id: str) -> bool:
        self._init_db()
        conn = self._connect()
        try:
            cur = conn.execute("DELETE FROM radio_stations WHERE id = ?", (station_id,))
            conn.commit()
            deleted = cur.rowcount > 0
        finally:
            conn.close()
        if deleted:
            logger.info("[radio] station_deleted id=%s", station_id)
            if self._playing and self._source_type == "radio" and self._source_id == station_id:
                self._stop_internal()
        return deleted

    async def refresh_station(self, station_id: str) -> dict[str, Any]:
        st = self.get_station(station_id)
        if not st:
            raise ValueError("Emisora no encontrada.")
        uid = st.get("station_uuid")
        if not uid:
            raise ValueError("Esta emisora es manual y no tiene station_uuid de Radio Browser.")
        fresh = await self.browser.fetch_by_uuid(uid)
        if not fresh:
            raise ValueError("No se encontró la emisora en Radio Browser o su URL ya no es válida.")
        updated = self.update_station(
            station_id,
            url=fresh["url_resolved"],
            codec=fresh["codec"],
            bitrate=fresh["bitrate"],
            is_hls=fresh["is_hls"],
            favicon_url=fresh["favicon_url"],
            tags=fresh["tags"] or st["tags"],
        )
        logger.info("[radio] station_refreshed id=%s uuid=%s", station_id, uid)
        return updated  # type: ignore[return-value]

    def import_playlist_text(self, text: str) -> dict[str, Any]:
        parsed = parse_playlist_text(text)
        existing_urls = {s["url"].strip().lower() for s in self.list_stations()}
        imported: list[dict[str, Any]] = []
        skipped_duplicates = 0

        for entry in parsed["entries"]:
            u_low = entry["url"].strip().lower()
            if u_low in existing_urls:
                skipped_duplicates += 1
                continue
            st = self.create_station(
                entry["name"],
                entry["url"],
                source="m3u_import",
                is_hls=entry["is_hls"],
            )
            existing_urls.add(u_low)
            imported.append(st)

        logger.info(
            "[radio] playlist_import imported=%d duplicates=%d invalid=%d truncated=%s",
            len(imported),
            skipped_duplicates,
            parsed["skipped_invalid"],
            parsed["truncated"],
        )
        return {
            "ok": True,
            "imported_count": len(imported),
            "skipped_duplicates": skipped_duplicates,
            "skipped_invalid": parsed["skipped_invalid"],
            "truncated": parsed["truncated"],
            "stations": self.list_stations(),
        }

    def export_m3u_text(self) -> str:
        lines = ["#EXTM3U"]
        for st in self.list_stations():
            safe_name = (st["name"] or "Radio").replace("\r", " ").replace("\n", " ")
            lines.append(f"#EXTINF:-1,{safe_name}")
            lines.append(st["url"])
        return "\n".join(lines) + "\n"

    async def test_stream_url(self, url: str) -> dict[str, Any]:
        """Verifica conectividad y cabeceras HTTP del stream con lectura acotada y timeout corto."""
        ok, clean_or_err = validate_stream_url(url)
        if not ok:
            return {"ok": False, "error": clean_or_err, "status_code": None, "content_type": ""}
        try:
            timeout = httpx.Timeout(connect=5.0, read=6.0, write=5.0, pool=5.0)
            headers = {
                "User-Agent": RADIO_USER_AGENT,
                "Icy-MetaData": "0",
            }
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                async with client.stream("GET", clean_or_err, headers=headers) as resp:
                    ctype = resp.headers.get("content-type", "")
                    status = resp.status_code
                    if 200 <= status < 400:
                        logger.info(
                            "[radio] stream_test ok=True status=%d content_type=%s",
                            status,
                            ctype[:60],
                        )
                        return {
                            "ok": True,
                            "status_code": status,
                            "content_type": ctype,
                            "is_hls": detect_is_hls(str(resp.url), "mpegurl" in ctype.lower()),
                            "final_url": str(resp.url),
                        }
                    logger.warning("[radio] stream_test ok=False status=%d", status)
                    return {
                        "ok": False,
                        "status_code": status,
                        "content_type": ctype,
                        "error": f"El servidor respondió HTTP {status}.",
                    }
        except Exception as exc:
            logger.warning("[radio] stream_test ok=False error=%s", type(exc).__name__)
            return {
                "ok": False,
                "status_code": None,
                "content_type": "",
                "error": f"No se pudo conectar al stream ({type(exc).__name__}).",
            }

    # ------------------------------------------------------------------
    # Estado de reproducción, fade-out y ducking
    # ------------------------------------------------------------------

    def is_pinned_on_dashboard(self) -> bool:
        try:
            return bool(config_manager.get_section("radio").get("pinned_on_dashboard", False))
        except Exception:
            return False

    def set_pinned_on_dashboard(self, pinned: bool) -> bool:
        config_manager.update_section("radio", {"pinned_on_dashboard": bool(pinned)})
        return bool(pinned)

    def get_state(self) -> dict[str, Any]:
        now = time.time()
        remaining_s: float | None = None
        fading = False
        if self._playing and self._sleep_end_ts is not None:
            remaining_s = max(0.0, self._sleep_end_ts - now)
            if remaining_s <= 0:
                self._stop_internal()
                remaining_s = None
            elif self._fade_seconds > 0 and remaining_s <= self._fade_seconds:
                fading = True

        effective_vol = (
            compute_fade_volume(
                self._volume,
                remaining_s,
                self._fade_seconds,
                ducked=self._ducked,
                volume_offset=self._volume_offset,
            )
            if self._playing
            else 0.0
        )

        return {
            "playing": self._playing,
            "source_type": self._source_type,
            "source_id": self._source_id,
            "title": self._title,
            "url": self._url,
            "is_hls": self._is_hls,
            "volume": round(self._volume, 3),
            "volume_offset": self._volume_offset,
            "effective_volume": effective_vol,
            "ducked": self._ducked,
            "sleep_timer_active": self._playing and self._sleep_end_ts is not None,
            "sleep_remaining_seconds": int(round(remaining_s)) if remaining_s is not None else 0,
            "sleep_total_seconds": self._sleep_total_seconds if self._sleep_end_ts is not None else 0,
            "fade_seconds": self._fade_seconds,
            "fading": fading,
            "pinned_on_dashboard": self.is_pinned_on_dashboard(),
            "ambient_sounds": AMBIENT_SOUNDS,
        }

    async def _emit_state(self) -> None:
        if self._state_callback is not None:
            try:
                await self._state_callback(self.get_state())
            except Exception as exc:
                logger.warning("[radio] error emitiendo estado: %s", exc)

    def _cancel_sleep_task(self) -> None:
        if self._sleep_task and not self._sleep_task.done():
            self._sleep_task.cancel()
        self._sleep_task = None

    def _stop_internal(self) -> None:
        self._playing = False
        self._source_type = None
        self._source_id = None
        self._title = ""
        self._url = None
        self._is_hls = False
        self._volume_offset = 1.0
        self._sleep_end_ts = None
        self._sleep_total_seconds = 0
        self._cancel_sleep_task()

    async def play_ambient(
        self,
        ambient_id: str,
        *,
        volume: float | None = None,
        sleep_minutes: int | None = None,
        fade_seconds: int | None = None,
    ) -> dict[str, Any]:
        amb = AMBIENT_BY_ID.get((ambient_id or "").strip().lower())
        if not amb:
            raise ValueError(f"Sonido ambiente desconocido: {ambient_id}")
        self._playing = True
        self._source_type = "ambient"
        self._source_id = amb["id"]
        self._title = amb["name"]
        self._url = None
        self._is_hls = False
        self._volume_offset = 1.0
        if volume is not None:
            self._volume = max(0.0, min(1.0, float(volume)))
        if fade_seconds is not None:
            self._fade_seconds = max(5, min(600, int(fade_seconds)))
        if sleep_minutes is not None:
            await self.set_sleep_timer(sleep_minutes, self._fade_seconds, emit=False)
        logger.info("[radio] play source=ambient id=%s vol=%.2f", amb["id"], self._volume)
        await self._emit_state()
        return self.get_state()

    async def play_station(
        self,
        station_id: str,
        *,
        volume: float | None = None,
        sleep_minutes: int | None = None,
        fade_seconds: int | None = None,
    ) -> dict[str, Any]:
        st = self.get_station(station_id)
        if not st:
            raise ValueError("Emisora no encontrada.")
        ok, err = validate_stream_url(st["url"])
        if not ok:
            raise ValueError(err)
        self._playing = True
        self._source_type = "radio"
        self._source_id = st["id"]
        self._title = st["name"]
        self._url = st["url"]
        self._is_hls = bool(st.get("is_hls"))
        self._volume_offset = clamp_volume_offset(st.get("volume_offset", 1.0))
        if volume is not None:
            self._volume = max(0.0, min(1.0, float(volume)))
        if fade_seconds is not None:
            self._fade_seconds = max(5, min(600, int(fade_seconds)))
        if sleep_minutes is not None:
            await self.set_sleep_timer(sleep_minutes, self._fade_seconds, emit=False)
        logger.info("[radio] play source=radio name=%s hls=%s vol=%.2f", st["name"], self._is_hls, self._volume)
        if st.get("station_uuid"):
            try:
                asyncio.get_running_loop().create_task(self.browser.notify_click(st["station_uuid"]))
            except RuntimeError:
                pass
        await self._emit_state()
        return self.get_state()

    async def play_preview(
        self,
        *,
        url: str,
        title: str,
        is_hls: bool = False,
        station_uuid: str | None = None,
    ) -> dict[str, Any]:
        """Reproduce una emisora del directorio al instante sin guardarla en la biblioteca."""
        ok, clean_or_err = validate_stream_url(url)
        if not ok:
            raise ValueError(clean_or_err)
        self._playing = True
        self._source_type = "radio"
        self._source_id = f"preview:{station_uuid or uuid.uuid4().hex[:8]}"
        self._title = (title or "Vista previa").strip()[:120]
        self._url = clean_or_err
        self._is_hls = detect_is_hls(clean_or_err, is_hls)
        self._volume_offset = 1.0
        logger.info("[radio] preview name=%s hls=%s", self._title, self._is_hls)
        if station_uuid:
            try:
                asyncio.get_running_loop().create_task(self.browser.notify_click(station_uuid))
            except RuntimeError:
                pass
        await self._emit_state()
        return self.get_state()

    async def stop(self, reason: str = "manual") -> dict[str, Any]:
        was_playing = self._playing
        self._stop_internal()
        if was_playing:
            logger.info("[radio] stop reason=%s", reason)
        await self._emit_state()
        return self.get_state()

    async def set_volume(self, volume: float) -> dict[str, Any]:
        self._volume = max(0.0, min(1.0, float(volume)))
        logger.info("[radio] volume=%.2f", self._volume)
        await self._emit_state()
        return self.get_state()

    async def set_ducked(self, ducked: bool) -> None:
        flag = bool(ducked)
        if self._ducked == flag:
            return
        self._ducked = flag
        if self._playing:
            await self._emit_state()

    def set_ducked_sync(self, ducked: bool, loop: asyncio.AbstractEventLoop | None = None) -> None:
        flag = bool(ducked)
        if self._ducked == flag:
            return
        self._ducked = flag
        if not self._playing:
            return
        if loop and loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(self._emit_state(), loop)
            except Exception:
                pass

    async def set_sleep_timer(
        self,
        minutes: int | float,
        fade_seconds: int = 60,
        *,
        emit: bool = True,
    ) -> dict[str, Any]:
        self._cancel_sleep_task()
        mins = float(minutes)
        if mins <= 0:
            self._sleep_end_ts = None
            self._sleep_total_seconds = 0
            if emit:
                await self._emit_state()
            return self.get_state()

        total_s = max(10, int(round(mins * 60)))
        fade_s = max(5, min(total_s, int(fade_seconds)))
        self._sleep_total_seconds = total_s
        self._fade_seconds = fade_s
        self._sleep_end_ts = time.time() + total_s
        logger.info("[radio] sleep_timer_set minutes=%.1f fade_s=%d", mins, fade_s)
        try:
            loop = asyncio.get_running_loop()
            self._sleep_task = loop.create_task(self._sleep_watcher())
        except RuntimeError:
            self._sleep_task = None
        if emit:
            await self._emit_state()
        return self.get_state()

    async def _sleep_watcher(self) -> None:
        try:
            while self._playing and self._sleep_end_ts is not None:
                rem = self._sleep_end_ts - time.time()
                if rem <= 0:
                    await self.stop(reason="sleep_timer_fade_done")
                    return
                if rem <= self._fade_seconds + 2:
                    await self._emit_state()
                    await asyncio.sleep(1.0)
                else:
                    await asyncio.sleep(min(5.0, rem - self._fade_seconds))
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.warning("[radio] error en sleep_watcher: %s", exc)


radio_ambient_manager = RadioAmbientManager()
