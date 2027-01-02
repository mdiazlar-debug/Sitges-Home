"""LAN Mobile Remote (dedicated isolated HTTP server on 0.0.0.0:<port>, QR + 6-digit PIN + SHA-256 sessions).

Security guarantees:
- Disabled by default. Main backend stays bound to 127.0.0.1.
- Separate FastAPI app exposing ONLY /remote, /remote/manifest.webmanifest, /remote/api/pair, and
  token-authenticated control endpoints (/remote/api/*).
- Never exposes config.json, API keys, local_key, keyring, backups, or system logs.
- PIN expires every 5 minutes; 5 failed attempts lock out the client IP for 5 minutes (HTTP 429).
- Session tokens are stored exclusively as SHA-256 hashes in SQLite (remote_sessions).
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import ipaddress
import logging
import secrets
import socket
import sqlite3
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import qrcode
import qrcode.image.svg
import uvicorn
from fastapi import Cookie, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from backend.core.branding import BRANDING
from backend.core.config import config_manager
from backend.core.os_adapter import os_adapter
from backend.core.scheduler import automation_manager

logger = logging.getLogger("sitges_home.mobile_remote")

PIN_TTL_SECONDS = 300  # 5 minutos
MAX_PIN_FAILURES = 5
LOCKOUT_SECONDS = 300  # 5 minutos
REMOTE_COOKIE_NAME = "sitges_remote_session"


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


VIRTUAL_ADAPTER_KEYWORDS = (
    "warp",
    "cloudflare",
    "wsl",
    "hyper-v",
    "vethernet",
    "docker",
    "virtualbox",
    "vbox",
    "vmware",
    "tap",
    "tun",
    "wireguard",
    "tailscale",
    "zerotier",
    "vpn",
    "loopback",
    "bluetooth",
)


def _is_virtual_or_vpn_ip(ip: str, adapter_name: str = "") -> bool:
    low_name = adapter_name.lower()
    if low_name and any(kw in low_name for kw in VIRTUAL_ADAPTER_KEYWORDS):
        return True
    # Cloudflare WARP (172.16.0.2), VirtualBox Host-Only (192.168.56.*), Windows ICS (192.168.137.*), CGNAT/Tailscale (100.64/10)
    if ip == "172.16.0.2" or ip.startswith("192.168.56.") or ip.startswith("192.168.137."):
        return True
    try:
        addr = ipaddress.IPv4Address(ip)
        if addr in ipaddress.IPv4Network("100.64.0.0/10"):
            return True
    except ValueError:
        pass
    return False


def rank_lan_ips(
    ips: list[str],
    primary_ip: str | None = None,
    adapter_names: dict[str, str] | None = None,
) -> list[str]:
    """Ordena IPs LAN priorizando interfaces físicas (192.168.* -> 10.*) sobre VPN/WARP/virtuales (172.16.*)."""
    names = adapter_names or {}
    unique = list(dict.fromkeys(ip for ip in ips if ip and not ip.startswith(("127.", "169.254."))))

    def _key(ip: str) -> tuple[int, int, str]:
        is_virt = _is_virtual_or_vpn_ip(ip, names.get(ip, ""))
        is_primary = 0 if (primary_ip and ip == primary_ip) else 1
        if is_virt:
            return (3, is_primary, ip)
        if ip.startswith("192.168."):
            return (0, is_primary, ip)
        if ip.startswith("10."):
            return (1, is_primary, ip)
        # 172.16.0.0/12 (frecuente en WSL/Hyper-V/Docker/WARP) siempre debajo de 192.168.* y 10.*
        return (2, is_primary, ip)

    return sorted(unique, key=_key)


def _get_windows_adapter_names_by_ip() -> dict[str, str]:
    """Obtiene mapa {ip: nombre_adaptador} en Windows sin abrir ventana de consola."""
    if sys.platform != "win32":
        return {}
    try:
        import subprocess

        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["ipconfig"],
            capture_output=True,
            text=True,
            timeout=2.5,
            creationflags=flags,
            errors="replace",
        )
        mapping: dict[str, str] = {}
        current_adapter = ""
        for line in proc.stdout.splitlines():
            stripped = line.strip()
            if line and not line[0].isspace() and stripped.endswith(":"):
                current_adapter = stripped.rstrip(":")
            elif "IPv4" in stripped and ":" in stripped:
                ip_part = stripped.split(":", 1)[1].strip().split("(")[0].strip()
                if ip_part:
                    mapping[ip_part] = current_adapter
        return mapping
    except Exception:
        return {}


def detect_lan_ips() -> list[str]:
    """Detecta IPs IPv4 locales priorizando LAN física (192.168.*, 10.*) sobre VPN/WARP/virtuales."""
    found: list[str] = []
    primary_ip: str | None = None

    # 1. IP de salida por defecto (solo como desempate dentro del mismo nivel; no gana a 192.168.* si es WARP)
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("8.8.8.8", 80))
            primary = sock.getsockname()[0]
            if primary and not primary.startswith(("127.", "169.254.")):
                primary_ip = primary
                found.append(primary)
        finally:
            sock.close()
    except Exception:
        pass

    # 2. Resto de interfaces IPv4 locales
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip or ip in found or ip.startswith(("127.", "169.254.")):
                continue
            try:
                addr = ipaddress.ip_address(ip)
                if addr.is_private:
                    found.append(ip)
            except ValueError:
                pass
    except Exception:
        pass

    # 3. En Windows, complementar con ipconfig para conocer nombres de adaptadores (WARP, WSL, Hyper-V, Wi-Fi)
    adapter_names = _get_windows_adapter_names_by_ip()
    for ip in adapter_names.keys():
        if ip not in found and not ip.startswith(("127.", "169.254.")):
            try:
                if ipaddress.ip_address(ip).is_private:
                    found.append(ip)
            except ValueError:
                pass

    return rank_lan_ips(found, primary_ip=primary_ip, adapter_names=adapter_names)


def generate_qr_svg(url: str) -> str:
    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode("utf-8")


def _remote_static_dir() -> Path:
    """Resuelve backend/static/remote tanto en desarrollo como empaquetado con PyInstaller (Fase 5)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / "backend" / "static" / "remote"
        if cand.is_dir():
            return cand
    return Path(__file__).resolve().parent.parent / "static" / "remote"


REMOTE_SW_JS = """// Sitges Home Remote Service Worker (pass-through, nunca cachea /remote/api/*)
self.addEventListener('install', () => { self.skipWaiting(); });
self.addEventListener('activate', (event) => { event.waitUntil(self.clients.claim()); });
self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (url.pathname.startsWith('/remote/api/')) {
    return;
  }
  event.respondWith(fetch(event.request));
});
"""


MOBILE_REMOTE_HTML = """<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no" />
  <meta name="theme-color" content="#0B1220" />
  <meta name="mobile-web-app-capable" content="yes" />
  <link rel="manifest" href="/remote/manifest.webmanifest" />
  <link rel="icon" type="image/png" sizes="192x192" href="/remote/icon-192.png" />
  <link rel="apple-touch-icon" href="/remote/icon-192.png" />
  <title>Sitges Home · Remoto</title>
  <style>
    :root {
      color-scheme: dark;
      --bg: #0B1220; --surface: #0F172A; --border: #1E293B;
      --accent: #0EA5E9; --active: #10B981; --danger: #F43F5E;
      --text: #F8FAFC; --muted: #94A3B8;
    }
    input[type="time"], input[type="date"], input[type="datetime-local"] {
      color-scheme: dark;
    }
    input[type="time"]::-webkit-calendar-picker-indicator,
    input[type="date"]::-webkit-calendar-picker-indicator,
    input[type="datetime-local"]::-webkit-calendar-picker-indicator {
      cursor: pointer;
      opacity: 0.85;
    }
    input[type="time"]::-webkit-calendar-picker-indicator:hover,
    input[type="date"]::-webkit-calendar-picker-indicator:hover,
    input[type="datetime-local"]::-webkit-calendar-picker-indicator:hover {
      opacity: 1;
    }
    * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
    body { margin: 0; background: var(--bg); color: var(--text); font-family: Inter, system-ui, -apple-system, sans-serif; padding: 14px; }
    .wrap { max-width: 480px; margin: 0 auto; padding-bottom: 32px; }
    .card { background: var(--surface); border: 1px solid var(--border); border-radius: 16px; padding: 16px; margin-bottom: 14px; }
    h1 { font-size: 18px; margin: 0; }
    h2 { font-size: 13px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); margin: 0 0 12px; }
    .row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
    .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
    .btn { border: 1px solid var(--border); background: var(--bg); color: var(--text); border-radius: 12px; padding: 12px; font-size: 13px; font-weight: 600; cursor: pointer; text-align: center; }
    .btn:active { transform: scale(.97); }
    .btn-accent { background: var(--accent); color: #020617; border-color: var(--accent); }
    .btn-on { background: rgba(16,185,129,.22); border-color: rgba(16,185,129,.6); color: #34D399; }
    .btn-off { background: rgba(244,63,94,.16); border-color: rgba(244,63,94,.5); color: #FDA4AF; }
    .input { width: 100%; background: var(--bg); border: 1px solid var(--border); color: var(--text); border-radius: 12px; padding: 12px; font-size: 15px; outline: none; }
    .input:focus { border-color: var(--accent); }
    .pin-input { font-size: 26px; letter-spacing: .3em; text-align: center; font-family: monospace; }
    .dpad { display: grid; grid-template-columns: repeat(3, 64px); grid-template-rows: repeat(3, 56px); gap: 8px; justify-content: center; margin: 8px 0 14px; }
    .dpad .btn { padding: 0; display: flex; align-items: center; justify-content: center; font-size: 18px; }
    .ok-btn { background: rgba(14,165,233,.2); border-color: var(--accent); color: var(--accent); font-size: 14px !important; }
    .tabs { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-bottom: 14px; }
    .tab { padding: 10px 4px; border-radius: 12px; background: var(--surface); border: 1px solid var(--border); color: var(--muted); font-size: 12px; font-weight: 600; text-align: center; cursor: pointer; }
    .tab.active { background: rgba(14,165,233,.18); border-color: var(--accent); color: var(--accent); }
    .dev-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 10px 0; border-top: 1px solid var(--border); }
    .dev-row:first-of-type { border-top: 0; padding-top: 0; }
    .badge { font-size: 11px; padding: 2px 7px; border-radius: 6px; background: var(--bg); color: var(--muted); }
    .badge.on { background: rgba(16,185,129,.18); color: #34D399; }
    .toast { position: fixed; bottom: 16px; left: 50%; transform: translateX(-50%); background: #1E293B; border: 1px solid var(--accent); color: var(--text); padding: 10px 16px; border-radius: 12px; font-size: 13px; display: none; z-index: 99; max-width: 92vw; text-align: center; }
    .muted { color: var(--muted); font-size: 12px; }
    .hidden { display: none !important; }
  </style>
</head>
<body>
  <div class="wrap">
    <!-- Pantalla 1: Emparejamiento -->
    <div id="pairView" class="card">
      <h1 style="margin-bottom:6px">Sitges Home · Remoto</h1>
      <p class="muted" style="margin:0 0 14px">Ingresá el PIN de 6 dígitos que aparece en tu PC para vincular este dispositivo.</p>
      <div style="display:flex;flex-direction:column;gap:10px">
        <input id="pinInput" class="input pin-input" type="tel" maxlength="6" placeholder="000000" autocomplete="one-time-code" />
        <input id="deviceName" class="input" type="text" maxlength="40" placeholder="Nombre del celular (ej. Celular Maxi)" />
        <button class="btn btn-accent" onclick="submitPair()">Vincular</button>
        <p id="pairErr" class="muted" style="color:#FDA4AF;margin:0"></p>
      </div>
    </div>

    <!-- Pantalla 2: Control -->
    <div id="appView" class="hidden">
      <div class="card row" style="padding:12px 16px">
        <div>
          <h1>Sitges Home</h1>
          <div class="muted" id="subStatus">Conectado por red local</div>
        </div>
        <div class="row">
          <button class="btn" style="padding:8px 10px;font-size:12px" onclick="refreshStatus()">↻</button>
          <button class="btn" style="padding:8px 10px;font-size:12px" onclick="logoutRemote()">Salir</button>
        </div>
      </div>

      <!-- Comando rápido -->
      <div class="card">
        <h2>Comando rápido</h2>
        <div class="row">
          <input id="cmdInput" class="input" placeholder="Ej. abrí Vidbox, bajá volumen..." onkeydown="if(event.key==='Enter')sendCommand()" />
          <button class="btn btn-accent" style="padding:12px 16px;flex-shrink:0" onclick="sendCommand()">Enviar</button>
        </div>
        <p class="muted" style="margin:8px 0 0">Tip: en HTTP local usá el dictado por voz del teclado de tu celular.</p>
        <div id="cmdResp" style="margin-top:8px;font-size:13px;color:#38BDF8"></div>
        <div id="shutdownConfirm" class="hidden" style="margin-top:10px;padding:10px;border:1px solid #F59E0B;border-radius:10px;background:rgba(245,158,11,.1)">
          <div style="font-size:12px;margin-bottom:8px" id="shutdownText"></div>
          <div class="grid2">
            <button class="btn btn-off" onclick="confirmShutdown(true)">Sí, apagar PC</button>
            <button class="btn" onclick="confirmShutdown(false)">Cancelar</button>
          </div>
        </div>
      </div>

      <div class="tabs" id="mainTabs">
        <div class="tab active" data-t="tv" onclick="switchTab('tv')">TV</div>
        <div class="tab" data-t="domotics" onclick="switchTab('domotics')">Domótica</div>
        <div class="tab" data-t="scenes" onclick="switchTab('scenes')">Escenas</div>
        <div class="tab" data-t="radio" onclick="switchTab('radio')">Radios</div>
        <div class="tab" data-t="share" onclick="switchTab('share')">Compartir</div>
        <div class="tab" data-t="pc" onclick="switchTab('pc')">Apps / PC</div>
      </div>

      <div id="tab-tv" class="card"></div>
      <div id="tab-advanced" class="card hidden"></div>
      <div id="tab-domotics" class="card hidden"></div>
      <div id="tab-scenes" class="card hidden"></div>
      <div id="tab-radio" class="card hidden"></div>
      <div id="tab-share" class="card hidden"></div>
      <div id="tab-pc" class="card hidden"></div>
    </div>
  </div>
  <div id="toast" class="toast"></div>

  <script>
    const TOKEN_KEY = 'sitges_remote_token';
    const SHARE_NAME_KEY = 'sitges_share_device_name';
    let state = null;
    let shareState = { items: [], peers: ['Todos'], settings: { max_file_mb: 500, retention_hours: 24 } };
    let lastShareIds = new Set();
    let shareTarget = 'Todos';
    let selectedTvId = null;
    let activeTab = 'tv';
    let activeAdvancedId = null;

    function toast(msg) {
      const el = document.getElementById('toast');
      el.textContent = msg;
      el.style.display = 'block';
      clearTimeout(window._tt);
      window._tt = setTimeout(() => el.style.display = 'none', 3000);
    }

    async function apiFetch(path, opts = {}) {
      const token = localStorage.getItem(TOKEN_KEY) || '';
      const headers = Object.assign({ 'Content-Type': 'application/json' }, opts.headers || {});
      if (token) headers['Authorization'] = 'Bearer ' + token;
      const r = await fetch(path, Object.assign({}, opts, { headers }));
      if (r.status === 401) {
        localStorage.removeItem(TOKEN_KEY);
        showPair();
        throw new Error('Sesión expirada o revocada.');
      }
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.detail || data.error || ('Error HTTP ' + r.status));
      return data;
    }

    function showPair() {
      document.getElementById('pairView').classList.remove('hidden');
      document.getElementById('appView').classList.add('hidden');
    }

    function showApp() {
      document.getElementById('pairView').classList.add('hidden');
      document.getElementById('appView').classList.remove('hidden');
    }

    function switchTab(t, advId = null) {
      activeTab = t;
      activeAdvancedId = advId;
      document.querySelectorAll('.tab').forEach(el => {
        const match = t === 'advanced'
          ? (el.dataset.t === 'advanced' && el.dataset.adv === advId)
          : (el.dataset.t === t);
        el.classList.toggle('active', match);
      });
      ['tv','advanced','domotics','scenes','radio','share','pc'].forEach(k => {
        const el = document.getElementById('tab-' + k);
        if (el) el.classList.toggle('hidden', k !== t);
      });
      if (t === 'advanced') renderAdvancedPanel();
      if (t === 'radio') refreshRadio();
      if (t === 'share') refreshShare(false);
    }

    async function submitPair() {
      const pin = document.getElementById('pinInput').value.trim();
      const device_name = document.getElementById('deviceName').value.trim();
      document.getElementById('pairErr').textContent = '';
      try {
        const r = await fetch('/remote/api/pair', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ pin, device_name })
        });
        const data = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(data.detail || data.error || 'PIN inválido');
        localStorage.setItem(TOKEN_KEY, data.token);
        showApp();
        await refreshStatus();
        toast('Dispositivo vinculado');
      } catch (e) {
        document.getElementById('pairErr').textContent = e.message;
      }
    }

    async function logoutRemote() {
      try { await apiFetch('/remote/api/logout', { method: 'POST' }); } catch {}
      localStorage.removeItem(TOKEN_KEY);
      showPair();
    }

    async function refreshStatus() {
      try {
        state = await apiFetch('/remote/api/status');
        renderAll();
      } catch (e) {
        toast(e.message);
      }
    }

    function renderAll() {
      if (!state) return;
      renderDynamicTabs();
      renderTv();
      renderAdvancedPanel();
      renderDomotics();
      renderScenes();
      renderPc();
    }

    const ADV_VALUE_LABELS = {
      standby: 'En espera',
      random: 'Aleatorio',
      smart: 'Automático',
      wall_follow: 'Bordes',
      spiral: 'Espiral',
      chargego: 'Volver a base',
      mop: 'Trapeo',
    };

    function renderDynamicTabs() {
      const bar = document.getElementById('mainTabs');
      if (!bar) return;
      const advs = (state && state.advanced_devices) || [];
      const advTabsHtml = advs.map(d =>
        `<div class="tab ${activeTab==='advanced' && activeAdvancedId===d.id ? 'active' : ''}" data-t="advanced" data-adv="${d.id}" onclick="switchTab('advanced','${d.id}')">${d.display_name || d.name}</div>`
      ).join('');
      bar.innerHTML = `
        <div class="tab ${activeTab==='tv'?'active':''}" data-t="tv" onclick="switchTab('tv')">TV</div>
        ${advTabsHtml}
        <div class="tab ${activeTab==='domotics'?'active':''}" data-t="domotics" onclick="switchTab('domotics')">Domótica</div>
        <div class="tab ${activeTab==='scenes'?'active':''}" data-t="scenes" onclick="switchTab('scenes')">Escenas</div>
        <div class="tab ${activeTab==='radio'?'active':''}" data-t="radio" onclick="switchTab('radio')">Radios</div>
        <div class="tab ${activeTab==='share'?'active':''}" data-t="share" onclick="switchTab('share')">Compartir</div>
        <div class="tab ${activeTab==='pc'?'active':''}" data-t="pc" onclick="switchTab('pc')">Apps / PC</div>
      `;
      if (activeTab === 'advanced' && !advs.some(d => d.id === activeAdvancedId)) {
        switchTab('tv');
      }
    }

    function renderAdvancedPanel() {
      const box = document.getElementById('tab-advanced');
      if (!box) return;
      const advs = (state && state.advanced_devices) || [];
      const dev = advs.find(d => d.id === activeAdvancedId) || advs[0];
      if (!dev) {
        box.innerHTML = '';
        return;
      }
      const actions = (dev.actions || []).filter(a => a.enabled);
      const st = dev.status || {};
      const metrics = actions.filter(a => a.kind === 'metric');
      const buttons = actions.filter(a => a.kind === 'button');
      const selects = actions.filter(a => a.kind === 'select');
      const dpads = actions.filter(a => a.kind === 'dpad');

      const metricsHtml = metrics.length
        ? `<div class="muted" style="margin-bottom:10px">${metrics.map(m => {
            const rawVal = m.code === 'status' && st.status_es ? st.status_es : st[m.code];
            const valStr = rawVal === undefined || rawVal === null ? '—' : `${rawVal}${m.unit ? ' ' + m.unit : ''}`;
            return `${m.label}: <strong style="color:#E2E8F0">${valStr}</strong>`;
          }).join(' · ')}</div>`
        : '';

      const btnsHtml = buttons.length
        ? `<div class="grid2" style="margin-bottom:10px">${buttons.map((b, idx) =>
            `<button class="btn ${idx===0?'btn-on':''}" style="padding:14px 12px" onclick='advAction(${JSON.stringify(dev.id)}, ${JSON.stringify(b.code)}, ${JSON.stringify(b.value !== undefined ? b.value : true)})'>${b.label}</button>`
          ).join('')}</div>`
        : '';

      const selectsHtml = selects.map(s => {
        const cur = st[s.code] ?? '';
        const opts = (s.options || []).map(o => `<option value="${o}" ${String(o)===String(cur)?'selected':''}>${ADV_VALUE_LABELS[o] || o}</option>`).join('');
        return `<div style="margin-top:10px"><label class="muted">${s.label}</label><select class="input" style="margin-top:4px" onchange='advAction(${JSON.stringify(dev.id)}, ${JSON.stringify(s.code)}, this.value)'>${opts}</select></div>`;
      }).join('');

      const dpadHtml = dpads.map(dp => {
        const dirs = dp.options || [];
        const has = k => dirs.includes(k);
        return `
          <div style="margin-top:14px">
            <div class="muted" style="margin-bottom:6px">${dp.label}</div>
            <div class="dpad">
              <div></div>${has('forward') ? `<button class="btn" onclick='advAction(${JSON.stringify(dev.id)}, ${JSON.stringify(dp.code)}, "forward")'>↑</button>` : '<div></div>'}<div></div>
              ${has('turn_left') ? `<button class="btn" onclick='advAction(${JSON.stringify(dev.id)}, ${JSON.stringify(dp.code)}, "turn_left")'>←</button>` : '<div></div>'}
              ${has('stop') ? `<button class="btn ok-btn" onclick='advAction(${JSON.stringify(dev.id)}, ${JSON.stringify(dp.code)}, "stop")'>■</button>` : '<div></div>'}
              ${has('turn_right') ? `<button class="btn" onclick='advAction(${JSON.stringify(dev.id)}, ${JSON.stringify(dp.code)}, "turn_right")'>→</button>` : '<div></div>'}
              <div></div>${has('backward') ? `<button class="btn" onclick='advAction(${JSON.stringify(dev.id)}, ${JSON.stringify(dp.code)}, "backward")'>↓</button>` : '<div></div>'}<div></div>
            </div>
          </div>`;
      }).join('');

      box.innerHTML = `
        <div class="row" style="margin-bottom:10px">
          <div>
            <h2 style="margin:0">${dev.display_name || dev.name}</h2>
            <div class="muted">${dev.status_label || 'Disponible'}</div>
          </div>
          <button class="btn" style="padding:8px 10px;font-size:12px" onclick="refreshAdvanced()">Actualizar estado</button>
        </div>
        ${metricsHtml}
        ${btnsHtml}
        ${selectsHtml}
        ${dpadHtml}
      `;
    }

    async function advAction(deviceId, code, value) {
      try {
        const res = await apiFetch('/remote/api/advanced-devices/' + encodeURIComponent(deviceId) + '/action', {
          method: 'POST',
          body: JSON.stringify({ code, value })
        });
        if (res.ok === false) throw new Error(res.error || 'No se pudo ejecutar la acción');
        if (res.device && state && Array.isArray(state.advanced_devices)) {
          state.advanced_devices = state.advanced_devices.map(x => x.id === res.device.id ? res.device : x);
          renderAdvancedPanel();
        }
        toast('Acción enviada');
      } catch (e) {
        toast(e.message);
      }
    }

    async function refreshAdvanced() {
      try {
        const res = await apiFetch('/remote/api/advanced-devices?refresh=true');
        if (state) state.advanced_devices = res.devices || [];
        renderDynamicTabs();
        renderAdvancedPanel();
        toast('Estado actualizado');
      } catch (e) {
        toast(e.message);
      }
    }

    let numpadOpen = false;

    function renderTv() {
      const box = document.getElementById('tab-tv');
      const tvs = state.tvs || [];
      if (!tvs.length) {
        box.innerHTML = '<h2>Smart TV</h2><p class="muted">No hay Smart TVs vinculadas en Sitges Home.</p>';
        return;
      }
      if (!selectedTvId || !tvs.some(t => t.id === selectedTvId)) selectedTvId = tvs[0].id;
      const tv = tvs.find(t => t.id === selectedTvId) || tvs[0];
      const opts = tvs.map(t => `<option value="${t.id}" ${t.id===selectedTvId?'selected':''}>${t.name}</option>`).join('');
      const extraBtns = tv.remote_buttons || ['VOLUME_MUTE'];
      const labels = state.tv_button_labels || {};
      const shortcuts = tv.app_shortcuts || [];

      const extraHtml = extraBtns.length
        ? `<div class="grid2" style="margin-top:8px">${extraBtns.map(k =>
            `<button class="btn" onclick="tvKey('${k}')">${labels[k] || k}</button>`
          ).join('')}</div>`
        : '';

      const numpadToggle = tv.show_numpad_drawer
        ? `<button class="btn" style="width:100%;margin-top:8px" onclick="numpadOpen=!numpadOpen;renderTv()">${numpadOpen ? 'Ocultar 123 y Colores' : '123 · Colores'}</button>`
        : '';

      const numpadPanel = (tv.show_numpad_drawer && numpadOpen)
        ? `<div style="margin-top:8px;padding:10px;border:1px solid #1E293B;border-radius:12px;background:#0B1220">
            <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-bottom:8px">
              ${['1','2','3','4','5','6','7','8','9'].map(n => `<button class="btn" onclick="tvKey('${n}')">${n}</button>`).join('')}
              <div></div><button class="btn" onclick="tvKey('0')">0</button><div></div>
            </div>
            <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:6px">
              <button class="btn" style="background:#991B1B;border-color:#EF4444" onclick="tvKey('PROG_RED')">●</button>
              <button class="btn" style="background:#166534;border-color:#22C55E" onclick="tvKey('PROG_GREEN')">●</button>
              <button class="btn" style="background:#854D0E;border-color:#EAB308" onclick="tvKey('PROG_YELLOW')">●</button>
              <button class="btn" style="background:#1E40AF;border-color:#3B82F6" onclick="tvKey('PROG_BLUE')">●</button>
            </div>
          </div>`
        : '';

      const appsHtml = shortcuts.length
        ? `<div style="margin-top:12px"><div class="muted" style="margin-bottom:6px">Atajos de apps</div><div class="grid2">${shortcuts.map(a =>
            `<button class="btn btn-accent" style="background:#0F172A;color:#38BDF8;border-color:#0EA5E9" onclick='tvLaunch(${JSON.stringify(a.url)}, ${JSON.stringify(a.name)})'>${a.name}</button>`
          ).join('')}</div></div>`
        : '';

      box.innerHTML = `
        <div class="row" style="margin-bottom:12px">
          <h2 style="margin:0">Smart TV</h2>
          <select class="input" style="width:auto;padding:6px 10px;font-size:12px" onchange="selectedTvId=this.value;renderTv()">${opts}</select>
        </div>
        <div class="dpad">
          <div></div><button class="btn" onclick="tvKey('DPAD_UP')">↑</button><div></div>
          <button class="btn" onclick="tvKey('DPAD_LEFT')">←</button>
          <button class="btn ok-btn" onclick="tvKey('DPAD_CENTER')">OK</button>
          <button class="btn" onclick="tvKey('DPAD_RIGHT')">→</button>
          <div></div><button class="btn" onclick="tvKey('DPAD_DOWN')">↓</button><div></div>
        </div>
        <div class="grid2" style="margin-bottom:8px">
          <button class="btn btn-off" onclick="tvKey('POWER')">Encender / Apagar</button>
          <button class="btn" onclick="tvKey('BACK')">Atrás</button>
          <button class="btn" onclick="tvKey('VOLUME_DOWN')">Vol −</button>
          <button class="btn" onclick="tvKey('VOLUME_UP')">Vol +</button>
          <button class="btn" style="grid-column:span 2" onclick="tvKey('HOME')">Inicio (Home)</button>
        </div>
        ${extraHtml}
        ${numpadToggle}
        ${numpadPanel}
        ${appsHtml}
      `;
    }

    async function tvLaunch(url, name) {
      if (!selectedTvId) return;
      try {
        const res = await apiFetch('/remote/api/tv/' + encodeURIComponent(selectedTvId) + '/launch', {
          method: 'POST',
          body: JSON.stringify({ app_link: url })
        });
        if (res.ok === false) throw new Error(res.error || 'No se pudo abrir la app');
        toast('Abriendo ' + name + ' en TV');
      } catch (e) { toast(e.message); }
    }

    function renderDomotics() {
      const box = document.getElementById('tab-domotics');
      const devs = state.domotics || [];
      if (!devs.length) {
        box.innerHTML = '<h2>Domótica</h2><p class="muted">No hay dispositivos domóticos configurados.</p>';
        return;
      }
      box.innerHTML = '<h2>Domótica</h2>' + devs.map(d => {
        if (d.supports_power === false) {
          return `<div class="dev-row"><div><div style="font-weight:600;font-size:14px">${d.name}</div><span class="badge">IR / Sensor</span></div><span class="muted">Sin ON/OFF</span></div>`;
        }
        const stLabel = d.online === false ? 'Offline' : (d.is_on === true ? 'Encendido' : d.is_on === false ? 'Apagado' : 'Sin estado');
        return `<div class="dev-row">
          <div>
            <div style="font-weight:600;font-size:14px">${d.name}</div>
            <span class="badge ${d.is_on===true?'on':''}">${stLabel}</span>
          </div>
          <div class="row">
            <button class="btn ${d.is_on===true?'btn-on':''}" style="padding:8px 14px" onclick="domPower('${d.provider}','${d.id}',true)">ON</button>
            <button class="btn ${d.is_on===false?'btn-off':''}" style="padding:8px 14px" onclick="domPower('${d.provider}','${d.id}',false)">OFF</button>
          </div>
        </div>`;
      }).join('');
    }

    function renderScenes() {
      const box = document.getElementById('tab-scenes');
      const scs = state.scenes || [];
      if (!scs.length) {
        box.innerHTML = '<h2>Escenas</h2><p class="muted">No hay escenas creadas.</p>';
        return;
      }
      box.innerHTML = '<h2>Escenas</h2><div class="grid2">' + scs.map(s =>
        s.enabled === false
          ? `<button class="btn" style="opacity:.45" onclick="toast('Escena deshabilitada')">${s.name}<div style="font-size:10px;color:#94A3B8;margin-top:2px">Deshabilitada</div></button>`
          : `<button class="btn" onclick="runScene('${s.id}','${s.name.replace(/'/g,'')}')">${s.name}</button>`
      ).join('') + '</div>';
    }

    function renderPc() {
      const box = document.getElementById('tab-pc');
      const apps = state.apps || [];
      const vol = state.volume || { level: 50, muted: false };
      const ka = state.keep_awake || { enabled: false };
      const appsHtml = apps.map(a => `<button class="btn" onclick="launchApp('${a.id}','${a.name.replace(/'/g,'')}')">${a.name}</button>`).join('');
      box.innerHTML = `
        <h2>Apps en PC / TV</h2>
        <div class="grid2" style="margin-bottom:14px">${appsHtml || '<span class="muted">Sin apps</span>'}</div>
        <h2>Volumen PC (${vol.level}%)</h2>
        <input type="range" min="0" max="100" value="${vol.level}" style="width:100%;accent-color:#0EA5E9;margin-bottom:12px" onchange="setPcVol(this.value)" />
        <div class="grid2" style="margin-bottom:8px">
          <button class="btn" onclick="pcMedia('play_pause')">Play / Pausa</button>
          <button class="btn ${vol.muted?'btn-off':''}" onclick="setPcMute(${!vol.muted})">${vol.muted?'Quitar silencio':'Silenciar PC'}</button>
        </div>
        <button class="btn ${ka.enabled?'btn-on':''}" style="width:100%" onclick="setKeepAwake(${!ka.enabled})">
          Mantener PC despierta: ${ka.enabled?'ACTIVO':'INACTIVO'}
        </button>
      `;
    }

    async function tvKey(key) {
      try { await apiFetch(`/remote/api/tv/${selectedTvId}/key`, { method: 'POST', body: JSON.stringify({ key }) }); } catch (e) { toast(e.message); }
    }
    async function domPower(prov, id, on) {
      try {
        await apiFetch(`/remote/api/domotics/${prov}/${encodeURIComponent(id)}/power`, { method: 'POST', body: JSON.stringify({ on }) });
        toast(on ? 'Encendido' : 'Apagado');
        await refreshStatus();
      } catch (e) { toast(e.message); }
    }
    async function runScene(id, name) {
      try { await apiFetch(`/remote/api/scenes/${id}/run`, { method: 'POST' }); toast('Escena: ' + name); } catch (e) { toast(e.message); }
    }
    async function launchApp(id, name) {
      try { await apiFetch(`/remote/api/apps/${id}/launch`, { method: 'POST' }); toast('Abriendo ' + name); } catch (e) { toast(e.message); }
    }
    async function setPcVol(level) {
      try { await apiFetch('/remote/api/pc/volume', { method: 'POST', body: JSON.stringify({ level: Number(level) }) }); await refreshStatus(); } catch (e) { toast(e.message); }
    }
    async function setPcMute(muted) {
      try { await apiFetch('/remote/api/pc/volume', { method: 'POST', body: JSON.stringify({ muted }) }); await refreshStatus(); } catch (e) { toast(e.message); }
    }
    async function pcMedia(action) {
      try { await apiFetch('/remote/api/pc/media', { method: 'POST', body: JSON.stringify({ action }) }); } catch (e) { toast(e.message); }
    }
    async function setKeepAwake(enabled) {
      try { await apiFetch('/remote/api/pc/keep-awake', { method: 'POST', body: JSON.stringify({ enabled }) }); await refreshStatus(); } catch (e) { toast(e.message); }
    }
    async function sendCommand() {
      const inp = document.getElementById('cmdInput');
      const text = inp.value.trim();
      if (!text) return;
      try {
        const r = await apiFetch('/remote/api/command', { method: 'POST', body: JSON.stringify({ text }) });
        document.getElementById('cmdResp').textContent = r.response || 'Listo.';
        if (r.requires_confirmation) {
          document.getElementById('shutdownText').textContent = r.response;
          document.getElementById('shutdownConfirm').classList.remove('hidden');
        } else {
          document.getElementById('shutdownConfirm').classList.add('hidden');
        }
        inp.value = '';
        await refreshStatus();
      } catch (e) { toast(e.message); }
    }
    async function confirmShutdown(confirmed) {
      try {
        const r = await apiFetch('/remote/api/confirm-shutdown', { method: 'POST', body: JSON.stringify({ confirmed }) });
        document.getElementById('shutdownConfirm').classList.add('hidden');
        document.getElementById('cmdResp').textContent = r.response || '';
      } catch (e) { toast(e.message); }
    }

    function getShareDeviceName() {
      return (localStorage.getItem(SHARE_NAME_KEY) || '').trim() || 'Celular';
    }

    function copyTextFallback(text) {
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(() => toast('Copiado')).catch(() => _execCopy(text));
      } else {
        _execCopy(text);
      }
    }
    function _execCopy(text) {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      try {
        document.execCommand('copy');
        toast('Copiado');
      } catch {
        toast('No se pudo copiar automáticamente');
      }
      ta.remove();
    }

    function fmtSize(b) {
      if (b < 1024) return b + ' B';
      if (b < 1048576) return (b / 1024).toFixed(1) + ' KB';
      return (b / 1048576).toFixed(2) + ' MB';
    }

    async function refreshShare(silent = true) {
      if (!localStorage.getItem(TOKEN_KEY)) return;
      try {
        const me = getShareDeviceName();
        const res = await apiFetch('/remote/api/share/items?peer=' + encodeURIComponent(me));
        const items = res.items || [];
        if (lastShareIds.size > 0) {
          for (const it of items) {
            if (!lastShareIds.has(it.id) && it.sender_name !== me && (it.target_name === me || it.target_name === 'Todos')) {
              const label = it.kind === 'file' ? it.original_name : 'una nota';
              toast(it.sender_name + ' compartió ' + label);
              break;
            }
          }
        }
        lastShareIds = new Set(items.map(i => i.id));
        shareState = res;
        renderShare();
      } catch (e) {
        if (!silent) toast(e.message);
      }
    }

    function renderShare() {
      const box = document.getElementById('tab-share');
      if (!box) return;
      const me = getShareDeviceName();
      const peers = shareState.peers || ['Todos'];
      const peerOpts = peers.map(p => `<option value="${p}" ${p===shareTarget?'selected':''}>${p}</option>`).join('');
      const items = shareState.items || [];
      const itemsHtml = items.length ? items.map(it => {
        const isForMe = it.target_name && it.target_name !== 'Todos' && it.target_name.toLowerCase() === me.toLowerCase();
        const badge = `<span class="muted" style="${isForMe?'color:#10B981;font-weight:700':''}">${it.sender_name} → ${it.target_name}</span>`;
        let body = '';
        if (it.kind === 'text') {
          body = `<div style="margin:6px 0;white-space:pre-wrap;word-break:break-word;font-size:13px">${it.text_content.replace(/</g,'&lt;')}</div>`;
        } else {
          const urlInline = '/remote/api/share/files/' + encodeURIComponent(it.id) + '?inline=1';
          const preview = it.preview_kind === 'image'
            ? `<img src="${urlInline}" alt="" style="max-width:100%;max-height:220px;border-radius:10px;margin:8px 0;object-fit:contain;background:#0B1220" />`
            : it.preview_kind === 'video'
              ? `<video src="${urlInline}" controls playsinline preload="metadata" style="width:100%;max-height:240px;border-radius:10px;margin:8px 0;background:#000"></video>`
              : '';
          body = `<div style="font-weight:600;margin-top:4px;word-break:break-all">${it.original_name.replace(/</g,'&lt;')} <span class="muted">(${fmtSize(it.size_bytes)})</span></div>${preview}`;
        }
        const actions = [];
        if (it.kind === 'text') {
          actions.push(`<button class="btn" style="padding:7px 10px;font-size:12px" onclick='copyTextFallback(${JSON.stringify(it.text_content)})'>Copiar</button>`);
        } else {
          actions.push(`<a class="btn" style="padding:7px 10px;font-size:12px;text-decoration:none" href="/remote/api/share/files/${encodeURIComponent(it.id)}">Descargar</a>`);
        }
        if (it.can_open_tv) {
          actions.push(`<button class="btn btn-accent" style="padding:7px 10px;font-size:12px" onclick="shareOpenTv('${it.id}')">Abrir en TV</button>`);
        }
        actions.push(`<button class="btn btn-off" style="padding:7px 10px;font-size:12px" onclick="shareDelete('${it.id}')">Borrar</button>`);
        return `<div style="border:1px solid ${isForMe?'#10B981':'#1E293B'};border-radius:12px;padding:12px;margin-top:10px;background:#0B1220">
          <div class="row">${badge}</div>
          ${body}
          <div class="row" style="justify-content:flex-start;flex-wrap:wrap;margin-top:8px">${actions.join('')}</div>
        </div>`;
      }).join('') : '<p class="muted" style="margin-top:10px">Todavía no hay archivos ni notas compartidas.</p>';

      box.innerHTML = `
        <div class="row" style="margin-bottom:10px">
          <h2 style="margin:0">Compartir (LAN Drop)</h2>
          <div class="row">
            <button class="btn" style="padding:6px 10px;font-size:12px" onclick="refreshShare(false)">↻</button>
            <button class="btn btn-off" style="padding:6px 10px;font-size:12px" onclick="shareClearAll()">Vaciar</button>
          </div>
        </div>
        <div class="grid2" style="margin-bottom:8px">
          <div>
            <label class="muted">Mi dispositivo</label>
            <input id="shareDevName" class="input" style="margin-top:4px;padding:8px" value="${me.replace(/"/g,'&quot;')}" onchange="localStorage.setItem(SHARE_NAME_KEY, this.value.trim() || 'Celular');refreshShare(true)" />
          </div>
          <div>
            <label class="muted">Para</label>
            <select class="input" style="margin-top:4px;padding:8px" onchange="shareTarget=this.value">${peerOpts}</select>
          </div>
        </div>
        <div class="row" style="margin-bottom:8px">
          <input id="shareTextInput" class="input" placeholder="Pegá texto o enlace para compartir..." onkeydown="if(event.key==='Enter')shareSendText()" />
          <button class="btn btn-accent" style="padding:10px 14px;flex-shrink:0" onclick="shareSendText()">Enviar</button>
        </div>
        <div id="shareDropZone"
          onclick="document.getElementById('shareFileInput').click()"
          ondragenter="shareDragEnter(event)"
          ondragover="shareDragOver(event)"
          ondragleave="shareDragLeave(event)"
          ondrop="shareDrop(event)"
          style="border:2px dashed #334155;border-radius:14px;padding:18px 14px;text-align:center;margin-bottom:8px;background:#0B1220;cursor:pointer;transition:border-color .15s,background .15s">
          <input id="shareFileInput" type="file" style="display:none" onchange="shareUploadSelected(this.files);this.value=''" />
          <div style="pointer-events:none;font-size:13px;font-weight:600;color:#E2E8F0">Tocá para elegir o arrastrá y soltá un archivo</div>
          <div style="pointer-events:none;font-size:11px;color:#94A3B8;margin-top:4px">Fotos, videos o archivos (también podés pegar con Ctrl+V)</div>
          <div id="shareProgressWrap" class="hidden" style="pointer-events:none;margin-top:10px;height:8px;background:#1E293B;border-radius:999px;overflow:hidden">
            <div id="shareProgressBar" style="height:100%;width:0%;background:#10B981;transition:width .15s"></div>
          </div>
        </div>
        ${itemsHtml}
      `;
    }

    async function shareSendText() {
      const inp = document.getElementById('shareTextInput');
      const text = inp ? inp.value.trim() : '';
      if (!text) return;
      try {
        await apiFetch('/remote/api/share/text', {
          method: 'POST',
          body: JSON.stringify({ text, sender_name: getShareDeviceName(), target_name: shareTarget })
        });
        if (inp) inp.value = '';
        await refreshShare(true);
        toast('Texto compartido');
      } catch (e) { toast(e.message); }
    }

    function shareUploadSelected(files) {
      if (!files || !files.length) return;
      const file = files[0];
      const token = localStorage.getItem(TOKEN_KEY) || '';
      const wrap = document.getElementById('shareProgressWrap');
      const bar = document.getElementById('shareProgressBar');
      if (wrap) wrap.classList.remove('hidden');
      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/remote/api/share/upload');
      if (token) xhr.setRequestHeader('Authorization', 'Bearer ' + token);
      xhr.setRequestHeader('X-File-Name', encodeURIComponent(file.name));
      xhr.setRequestHeader('X-Sender-Name', encodeURIComponent(getShareDeviceName()));
      xhr.setRequestHeader('X-Target-Name', encodeURIComponent(shareTarget));
      xhr.setRequestHeader('Content-Type', file.type || 'application/octet-stream');
      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable && bar) bar.style.width = Math.round((ev.loaded / ev.total) * 100) + '%';
      };
      xhr.onload = async () => {
        if (wrap) wrap.classList.add('hidden');
        if (bar) bar.style.width = '0%';
        if (xhr.status >= 200 && xhr.status < 300) {
          toast('Archivo compartido');
          await refreshShare(true);
        } else {
          try { const j = JSON.parse(xhr.responseText); toast(j.detail || 'Error subiendo archivo'); }
          catch { toast('Error HTTP ' + xhr.status); }
        }
      };
      xhr.onerror = () => {
        if (wrap) wrap.classList.add('hidden');
        toast('Error de red al subir archivo');
      };
      xhr.send(file);
    }

    async function shareDelete(id) {
      try { await apiFetch('/remote/api/share/items/' + encodeURIComponent(id), { method: 'DELETE' }); await refreshShare(true); }
      catch (e) { toast(e.message); }
    }

    async function shareClearAll() {
      try { await apiFetch('/remote/api/share/items', { method: 'DELETE' }); await refreshShare(true); toast('Compartidos vaciados'); }
      catch (e) { toast(e.message); }
    }

    let shareDragCounter = 0;
    function _setDropStyle(active) {
      const dz = document.getElementById('shareDropZone');
      if (!dz) return;
      dz.style.borderColor = active ? '#0EA5E9' : '#334155';
      dz.style.background = active ? 'rgba(14,165,233,0.12)' : '#0B1220';
    }
    function shareDragEnter(e) {
      e.preventDefault();
      e.stopPropagation();
      shareDragCounter += 1;
      _setDropStyle(true);
    }
    function shareDragOver(e) {
      e.preventDefault();
      e.stopPropagation();
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
    }
    function shareDragLeave(e) {
      e.preventDefault();
      e.stopPropagation();
      shareDragCounter = Math.max(0, shareDragCounter - 1);
      if (shareDragCounter === 0) _setDropStyle(false);
    }
    function shareDrop(e) {
      e.preventDefault();
      e.stopPropagation();
      shareDragCounter = 0;
      _setDropStyle(false);
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
        shareUploadSelected(e.dataTransfer.files);
      }
    }

    window.addEventListener('dragover', (e) => { if (activeTab === 'share') e.preventDefault(); });
    window.addEventListener('drop', (e) => { if (activeTab === 'share') e.preventDefault(); });
    window.addEventListener('paste', (e) => {
      if (activeTab !== 'share') return;
      const files = e.clipboardData && e.clipboardData.files;
      if (files && files.length) {
        e.preventDefault();
        shareUploadSelected(files);
      }
    });

    let radioData = null;
    let radioSubTab = 'mine';
    let radioSearchResults = [];
    let radioSearchLoading = false;
    async function refreshRadio() {
      try {
        radioData = await apiFetch('/remote/api/radio/status');
        renderRadio();
      } catch (e) { toast(e.message); }
    }
    function setRadioSubTab(st) {
      radioSubTab = st;
      renderRadio();
    }
    async function remoteSearchBrowser() {
      const q = (document.getElementById('rbQuery')?.value || '').trim();
      const cc = (document.getElementById('rbCountry')?.value || '').trim();
      radioSearchLoading = true;
      renderRadio();
      try {
        const params = new URLSearchParams({ q, countrycode: cc, limit: '20', hidebroken: 'true' });
        const res = await apiFetch('/remote/api/radio/browser/search?' + params.toString());
        radioSearchResults = res.stations || [];
      } catch (e) {
        toast(e.message);
      } finally {
        radioSearchLoading = false;
        renderRadio();
      }
    }
    async function remotePreviewRadio(idx) {
      const item = radioSearchResults[idx];
      if (!item) return;
      try {
        await apiFetch('/remote/api/radio/preview', {
          method: 'POST',
          body: JSON.stringify({ url: item.url_resolved, title: item.name, is_hls: item.is_hls, station_uuid: item.station_uuid })
        });
        await refreshRadio();
      } catch (e) { toast(e.message); }
    }
    async function remoteSaveFromBrowser(idx) {
      const item = radioSearchResults[idx];
      if (!item) return;
      try {
        await apiFetch('/remote/api/radio/stations', {
          method: 'POST',
          body: JSON.stringify({
            name: item.name,
            url: item.url_resolved,
            source: 'radio_browser',
            station_uuid: item.station_uuid,
            country_code: item.country_code,
            tags: item.tags,
            codec: item.codec,
            bitrate: item.bitrate,
            is_hls: item.is_hls,
            favicon_url: item.favicon_url
          })
        });
        item.already_saved = true;
        toast('Emisora guardada');
        await refreshRadio();
      } catch (e) { toast(e.message); }
    }
    async function remoteAddManualRadio() {
      const name = (document.getElementById('rmName')?.value || '').trim();
      const url = (document.getElementById('rmUrl')?.value || '').trim();
      if (!name || !url) { toast('Completá nombre y URL'); return; }
      try {
        await apiFetch('/remote/api/radio/stations', {
          method: 'POST',
          body: JSON.stringify({ name, url, source: 'manual' })
        });
        toast('Emisora agregada');
        radioSubTab = 'mine';
        await refreshRadio();
      } catch (e) { toast(e.message); }
    }
    async function remoteExportM3u() {
      try {
        const token = localStorage.getItem(TOKEN_KEY) || '';
        const headers = token ? { 'Authorization': 'Bearer ' + token } : {};
        const r = await fetch('/remote/api/radio/stations/export-m3u', { headers });
        if (r.status === 401) { localStorage.removeItem(TOKEN_KEY); showPair(); return; }
        if (!r.ok) throw new Error('Error HTTP ' + r.status);
        const blob = await r.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'sitges-home-radios.m3u';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(() => URL.revokeObjectURL(url), 1500);
        toast('Lista descargada: sitges-home-radios.m3u');
      } catch (e) { toast(e.message || 'Error exportando .m3u'); }
    }
    function renderRadio() {
      const box = document.getElementById('tab-radio');
      if (!box) return;
      if (!radioData) { box.innerHTML = '<h2>Radios y Ambiente</h2><div class="muted">Cargando...</div>'; return; }
      const st = radioData.state || {};
      const stations = radioData.stations || [];
      const amb = st.ambient_sounds || [];
      const volPct = Math.round((st.volume || 0.55) * 100);
      const rem = st.sleep_remaining_seconds || 0;
      const remTxt = st.sleep_timer_active ? `Apagado en ${Math.floor(rem/60)}m ${rem%60}s${st.fading?' (fade-out)':''}` : 'Sin temporizador';
      const subContent = radioSubTab === 'mine' ? `
        ${stations.length ? `
          <div style="display:flex;justify-content:flex-end;margin-bottom:8px">
            <button class="btn" style="padding:6px 10px;font-size:11px" onclick="remoteExportM3u()">Exportar .m3u</button>
          </div>
        ` + stations.map(s => `
          <div class="dev-row">
            <div style="min-width:0;flex:1">
              <div style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px;font-weight:600">${s.favorite ? '★ ' : ''}${s.name}</div>
              <div class="muted">${[s.codec, s.bitrate ? s.bitrate+'k' : '', s.is_hls ? 'HLS' : ''].filter(Boolean).join(' · ') || 'Stream'}</div>
            </div>
            <button class="btn ${st.playing && st.source_type==='radio' && st.source_id===s.id ? 'btn-on' : 'btn-accent'}" style="padding:8px 12px;flex-shrink:0" onclick="radioPlay('radio','${s.id}')">Escuchar</button>
          </div>
        `).join('') : '<div class="muted">Todavía no guardaste radios. Buscá en Radio Browser o agregá una URL.</div>'}
      ` : radioSubTab === 'browser' ? `
        <div style="display:flex;gap:6px;margin-bottom:8px">
          <input id="rbQuery" class="input" style="padding:9px;font-size:13px" placeholder="Buscar radio (ej. Rock, Urbana...)" onkeydown="if(event.key==='Enter')remoteSearchBrowser()" />
          <select id="rbCountry" class="input" style="width:92px;padding:9px 6px;font-size:12px">
            <option value="AR">AR</option>
            <option value="">Todos</option>
            <option value="UY">UY</option>
            <option value="ES">ES</option>
            <option value="US">US</option>
          </select>
          <button class="btn btn-accent" style="padding:9px 12px;flex-shrink:0" onclick="remoteSearchBrowser()">Buscar</button>
        </div>
        ${radioSearchLoading ? '<div class="muted">Buscando en radio-browser.info...</div>' : (
          radioSearchResults.length ? radioSearchResults.map((r, i) => `
            <div class="dev-row">
              <div style="min-width:0;flex:1">
                <div style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px;font-weight:600">${r.name}</div>
                <div class="muted">${[r.country_code, r.codec, r.bitrate ? r.bitrate+'k' : '', r.is_hls ? 'HLS' : ''].filter(Boolean).join(' · ')}</div>
              </div>
              <div class="row" style="gap:4px;flex-shrink:0">
                <button class="btn" style="padding:6px 10px;font-size:11px" onclick="remotePreviewRadio(${i})">Probar</button>
                <button class="btn ${r.already_saved ? 'btn-on' : 'btn-accent'}" style="padding:6px 10px;font-size:11px" ${r.already_saved ? 'disabled' : ''} onclick="remoteSaveFromBrowser(${i})">${r.already_saved ? 'Guardada' : 'Agregar'}</button>
              </div>
            </div>
          `).join('') : '<div class="muted">Tocá Buscar para explorar radios en radio-browser.info.</div>'
        )}
      ` : `
        <div style="display:flex;flex-direction:column;gap:8px">
          <input id="rmName" class="input" style="padding:10px;font-size:13px" placeholder="Nombre de la radio" />
          <input id="rmUrl" class="input" style="padding:10px;font-size:13px" placeholder="https://stream.ejemplo.com/radio.mp3" />
          <button class="btn btn-accent" onclick="remoteAddManualRadio()">Guardar radio</button>
        </div>
      `;
      box.innerHTML = `
        <div class="row" style="margin-bottom:10px">
          <h2 style="margin:0">Radios y Ambiente</h2>
          <button class="btn" style="padding:6px 10px;font-size:12px" onclick="refreshRadio()">↻</button>
        </div>
        <div style="padding:12px;border-radius:12px;border:1px solid var(--border);background:var(--bg);margin-bottom:12px">
          <div class="row">
            <div>
              <div style="font-weight:700;font-size:14px">${st.playing ? st.title : 'Detenido'}</div>
              <div class="muted">${st.playing ? (st.source_type==='radio'?'Radio en vivo':'Sonido offline') + ' · ' + remTxt : 'Elegí un sonido o emisora'}</div>
            </div>
            ${st.playing ? '<button class="btn btn-off" style="padding:8px 12px" onclick="radioStop()">Detener</button>' : ''}
          </div>
          <div style="margin-top:10px">
            <div class="row"><span class="muted">Volumen</span><span class="muted" id="radioVolLbl">${volPct}%</span></div>
            <input type="range" min="0" max="100" value="${volPct}" style="width:100%" onchange="radioSetVolume(this.value)" oninput="document.getElementById('radioVolLbl').textContent=this.value+'%'" />
          </div>
          <div style="margin-top:10px">
            <div class="muted" style="margin-bottom:6px">Temporizador con fade-out</div>
            <div style="display:grid;grid-template-columns:repeat(5,1fr);gap:6px">
              <button class="btn" style="padding:8px 4px;font-size:12px" onclick="radioSetSleep(15)">15m</button>
              <button class="btn" style="padding:8px 4px;font-size:12px" onclick="radioSetSleep(30)">30m</button>
              <button class="btn" style="padding:8px 4px;font-size:12px" onclick="radioSetSleep(45)">45m</button>
              <button class="btn" style="padding:8px 4px;font-size:12px" onclick="radioSetSleep(60)">60m</button>
              <button class="btn" style="padding:8px 4px;font-size:12px" onclick="radioSetSleep(0)">Off</button>
            </div>
          </div>
        </div>
        <h2>Sonidos ambiente (offline)</h2>
        <div class="grid2" style="margin-bottom:14px">
          ${amb.map(a => `<button class="btn ${st.playing && st.source_type==='ambient' && st.source_id===a.id ? 'btn-on' : ''}" onclick="radioPlay('ambient','${a.id}')">${a.name}</button>`).join('')}
        </div>
        <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-bottom:10px">
          <button class="btn ${radioSubTab==='mine'?'btn-accent':''}" style="padding:8px 4px;font-size:12px" onclick="setRadioSubTab('mine')">Mis radios</button>
          <button class="btn ${radioSubTab==='browser'?'btn-accent':''}" style="padding:8px 4px;font-size:12px" onclick="setRadioSubTab('browser')">Buscar</button>
          <button class="btn ${radioSubTab==='manual'?'btn-accent':''}" style="padding:8px 4px;font-size:12px" onclick="setRadioSubTab('manual')">+ URL</button>
        </div>
        ${subContent}
      `;
    }
    async function radioPlay(source_type, source_id) {
      try {
        await apiFetch('/remote/api/radio/play', { method: 'POST', body: JSON.stringify({ source_type, source_id }) });
        await refreshRadio();
      } catch (e) { toast(e.message); }
    }
    async function radioStop() {
      try {
        await apiFetch('/remote/api/radio/stop', { method: 'POST' });
        await refreshRadio();
      } catch (e) { toast(e.message); }
    }
    async function radioSetVolume(pct) {
      try {
        await apiFetch('/remote/api/radio/volume', { method: 'POST', body: JSON.stringify({ volume: Number(pct)/100 }) });
      } catch (e) { toast(e.message); }
    }
    async function radioSetSleep(mins) {
      try {
        await apiFetch('/remote/api/radio/sleep-timer', { method: 'POST', body: JSON.stringify({ minutes: mins, fade_seconds: 60 }) });
        toast(mins > 0 ? ('Apagado en ' + mins + ' min') : 'Temporizador cancelado');
        await refreshRadio();
      } catch (e) { toast(e.message); }
    }

    async function shareOpenTv(id) {
      try { await apiFetch('/remote/api/share/items/' + encodeURIComponent(id) + '/open-tv', { method: 'POST' }); toast('Abriendo en TV...'); }
      catch (e) { toast(e.message); }
    }

    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/remote/sw.js', { scope: '/remote' }).catch(() => {});
    }
    if (localStorage.getItem(TOKEN_KEY)) {
      showApp();
      apiFetch('/remote/api/session-cookie', { method: 'POST' }).catch(() => {});
      refreshStatus();
      setInterval(() => { if (activeTab === 'share') refreshShare(true); }, 5000);
    } else {
      showPair();
    }
  </script>
</body>
</html>
"""


class PairRequest(BaseModel):
    pin: str = Field(..., min_length=4, max_length=12)
    device_name: str = Field(default="", max_length=60)


class RemoteManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self._running = False
        self._port = 8766
        self._selected_ip: str | None = None
        self._pin: str = ""
        self._pin_expires_at: float = 0.0
        # Rate limiting por IP: {ip: {"fails": int, "locked_until": float}}
        self._pin_attempts: dict[str, dict[str, Any]] = {}
        self._init_table()
        self.regenerate_pin()
        self.app = self._build_remote_app()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(config_manager.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_table(self) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS remote_sessions (
                    id TEXT PRIMARY KEY,
                    token_hash TEXT UNIQUE NOT NULL,
                    device_name TEXT NOT NULL,
                    user_agent TEXT NOT NULL DEFAULT '',
                    client_ip TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.commit()

    def regenerate_pin(self) -> dict[str, Any]:
        with self._lock:
            self._pin = f"{secrets.randbelow(900000) + 100000}"
            self._pin_expires_at = time.time() + PIN_TTL_SECONDS
            return {
                "pin": self._pin,
                "expires_in_seconds": PIN_TTL_SECONDS,
                "expires_at": self._pin_expires_at,
            }

    def _current_pin_valid(self, candidate: str) -> bool:
        with self._lock:
            if time.time() > self._pin_expires_at:
                return False
            return secrets.compare_digest(candidate.strip(), self._pin)

    def _verify_token(
        self,
        authorization: str | None,
        cookie_token: str | None = None,
    ) -> dict[str, Any]:
        token = ""
        if authorization and authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        elif cookie_token:
            token = cookie_token.strip()
        if not token:
            raise HTTPException(status_code=401, detail="Token requerido.")
        thash = _hash_token(token)
        with self._conn() as conn:
            row = conn.execute(
                "SELECT id, device_name, revoked FROM remote_sessions WHERE token_hash = ?",
                (thash,),
            ).fetchone()
            if not row or bool(row["revoked"]):
                raise HTTPException(status_code=401, detail="Sesión inválida o revocada.")
            now_iso = datetime.now().isoformat(timespec="seconds")
            conn.execute("UPDATE remote_sessions SET last_seen_at = ? WHERE id = ?", (now_iso, row["id"]))
            conn.commit()
            return {"id": row["id"], "device_name": row["device_name"]}

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT id, device_name, user_agent, client_ip, created_at, last_seen_at
                FROM remote_sessions
                WHERE revoked = 0
                ORDER BY last_seen_at DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def revoke_session(self, session_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("UPDATE remote_sessions SET revoked = 1 WHERE id = ?", (session_id,))
            conn.commit()
            return cur.rowcount > 0

    def revoke_all_sessions(self) -> int:
        with self._conn() as conn:
            cur = conn.execute("UPDATE remote_sessions SET revoked = 1 WHERE revoked = 0")
            conn.commit()
            return cur.rowcount

    def get_status(self) -> dict[str, Any]:
        ips = detect_lan_ips()
        rem_cfg = config_manager.get_section("remote")
        port = int(rem_cfg.get("port", self._port) or 8766)
        chosen_ip = self._selected_ip if (self._selected_ip in ips) else (ips[0] if ips else "127.0.0.1")
        remote_url = f"http://{chosen_ip}:{port}/remote"
        pin_remaining = max(0, int(self._pin_expires_at - time.time()))
        if pin_remaining == 0 and self._running:
            self.regenerate_pin()
            pin_remaining = PIN_TTL_SECONDS
        return {
            "enabled": self._running,
            "port": port,
            "available_ips": ips,
            "selected_ip": chosen_ip,
            "remote_url": remote_url,
            "qr_svg": generate_qr_svg(remote_url) if self._running else None,
            "pin": self._pin if self._running else None,
            "pin_remaining_seconds": pin_remaining if self._running else 0,
            "sessions": self.list_sessions(),
            "firewall_note": "Si Windows Firewall pregunta la primera vez, marcá solo 'Red privada'. Nunca abras este puerto en el router hacia internet.",
        }

    def start(self, port: int | None = None, selected_ip: str | None = None) -> dict[str, Any]:
        with self._lock:
            if selected_ip:
                self._selected_ip = selected_ip
            if port is not None:
                self._port = max(1024, min(65535, int(port)))
                config_manager.update_section("remote", {"port": self._port})
            else:
                self._port = int(config_manager.get_section("remote").get("port", 8766) or 8766)

            if self._running:
                return self.get_status()

            self.regenerate_pin()
            uv_cfg = uvicorn.Config(
                self.app,
                host="0.0.0.0",
                port=self._port,
                log_level="warning",
                log_config=None,
                access_log=False,
            )
            server = uvicorn.Server(uv_cfg)
            self._server = server

            def _serve() -> None:
                try:
                    asyncio.run(server.serve())
                except Exception as exc:
                    logger.warning("Error servidor remoto LAN: %s", exc)
                finally:
                    self._running = False

            self._thread = threading.Thread(target=_serve, daemon=True)
            self._thread.start()

            # Esperar brevemente hasta que uvicorn levante el socket
            deadline = time.monotonic() + 3.0
            while not server.started and time.monotonic() < deadline and self._thread.is_alive():
                time.sleep(0.05)

            self._running = bool(server.started)
            config_manager.update_section("remote", {"enabled": self._running, "port": self._port})
            return self.get_status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            if self._server is not None:
                self._server.should_exit = True
            if self._thread is not None:
                self._thread.join(timeout=2.5)
            self._server = None
            self._thread = None
            self._running = False
            config_manager.update_section("remote", {"enabled": False})
            return self.get_status()

    def set_selected_ip(self, ip: str) -> dict[str, Any]:
        self._selected_ip = ip
        return self.get_status()

    def _collect_safe_mobile_status(self) -> dict[str, Any]:
        """Solo expone controles de uso diario; NUNCA config.json, API keys, local_key, backups ni logs."""
        tvs: list[dict[str, Any]] = []
        tv_button_labels: dict[str, str] = {}
        try:
            from backend.fixtures.android_tv.fixture import (
                TV_BUTTON_LABELS,
                _load_tvs,
                _normalize_remote_config,
            )

            tv_button_labels = dict(TV_BUTTON_LABELS)
            for t in _load_tvs():
                rcfg = _normalize_remote_config(t.get("remote_config"))
                rem_btns = (
                    rcfg["enabled_buttons"]
                    if rcfg["same_buttons_on_remote"]
                    else rcfg["remote_enabled_buttons"]
                )
                tvs.append(
                    {
                        "id": t["id"],
                        "name": t["name"],
                        "paired": bool(t.get("paired")),
                        "remote_buttons": rem_btns,
                        "show_numpad_drawer": bool(rcfg["show_numpad_drawer"]),
                        "app_shortcuts": [a for a in rcfg["app_shortcuts"] if a.get("enabled")],
                    }
                )
        except Exception:
            pass

        domotics: list[dict[str, Any]] = []
        advanced_devices: list[dict[str, Any]] = []
        try:
            from backend.core.advanced_devices import advanced_device_manager
            from backend.fixtures.tuya_lan.fixture import _is_vacuum_item, _load_devices as load_tuya

            advanced_devices = advanced_device_manager.list_devices(refresh=False, only_remote=True)
            for d in load_tuya():
                if _is_vacuum_item(d):
                    continue
                domotics.append(
                    {
                        "id": d["id"],
                        "name": d["name"],
                        "provider": "tuya_lan",
                        "supports_power": d.get("supports_power", True),
                        "is_on": d.get("is_on"),
                        "online": d.get("online"),
                    }
                )
        except Exception:
            pass
        try:
            from backend.fixtures.sonoff_lan.fixture import _load_devices as load_sonoff

            for d in load_sonoff():
                domotics.append(
                    {
                        "id": d["id"],
                        "name": d["name"],
                        "provider": "sonoff_lan",
                        "supports_power": True,
                        "is_on": d.get("is_on"),
                        "online": True,
                    }
                )
        except Exception:
            pass
        try:
            from backend.core.fixture_loader import fixture_loader

            ha_fx = fixture_loader.get_fixture("home_assistant")
            if ha_fx and ha_fx.enabled:
                from backend.fixtures.home_assistant.fixture import _load_ha_data

                for e in _load_ha_data().get("entities", []):
                    domotics.append(
                        {
                            "id": e["entity_id"],
                            "name": e.get("name") or e["entity_id"],
                            "provider": "home_assistant",
                            "supports_power": True,
                            "is_on": None,
                            "online": True,
                        }
                    )
        except Exception:
            pass

        apps: list[dict[str, Any]] = []
        try:
            from backend.fixtures.launcher.fixture import _load_apps

            apps = [{"id": a["id"], "name": a["name"]} for a in _load_apps()]
        except Exception:
            pass

        scenes = [{"id": s["id"], "name": s["name"], "enabled": bool(s["enabled"])} for s in automation_manager.list_scenes()]
        return {
            "app_name": BRANDING.app_name,
            "tvs": tvs,
            "tv_button_labels": tv_button_labels,
            "advanced_devices": advanced_devices,
            "domotics": domotics,
            "scenes": scenes,
            "apps": apps,
            "volume": os_adapter.get_volume(),
            "keep_awake": os_adapter.get_keep_awake_status(),
        }

    def _build_remote_app(self) -> FastAPI:
        rm = self
        rapp = FastAPI(title="Sitges Home Remote", docs_url=None, redoc_url=None, openapi_url=None)

        @rapp.get("/remote", response_class=HTMLResponse)
        def remote_index() -> HTMLResponse:
            return HTMLResponse(MOBILE_REMOTE_HTML)

        @rapp.get("/remote/manifest.webmanifest")
        def remote_manifest() -> JSONResponse:
            return JSONResponse(
                content={
                    "name": BRANDING.app_name,
                    "short_name": BRANDING.app_name,
                    "start_url": "/remote",
                    "scope": "/remote",
                    "display": "standalone",
                    "background_color": "#0B1220",
                    "theme_color": "#0B1220",
                    "icons": [
                        {"src": "/remote/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                        {"src": "/remote/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                    ],
                },
                media_type="application/manifest+json",
            )

        @rapp.get("/remote/icon-192.png")
        def remote_icon_192() -> FileResponse:
            path = _remote_static_dir() / "icon-192.png"
            if not path.is_file():
                raise HTTPException(status_code=404, detail="Ícono 192x192 no disponible.")
            return FileResponse(path, media_type="image/png")

        @rapp.get("/remote/icon-512.png")
        def remote_icon_512() -> FileResponse:
            path = _remote_static_dir() / "icon-512.png"
            if not path.is_file():
                raise HTTPException(status_code=404, detail="Ícono 512x512 no disponible.")
            return FileResponse(path, media_type="image/png")

        @rapp.get("/remote/sw.js")
        def remote_sw() -> Response:
            return Response(content=REMOTE_SW_JS, media_type="application/javascript")

        @rapp.post("/remote/api/pair")
        def remote_pair(payload: PairRequest, request: Request) -> dict[str, Any]:
            client_ip = request.client.host if request.client else "unknown"
            now = time.time()

            with rm._lock:
                rec = rm._pin_attempts.setdefault(client_ip, {"fails": 0, "locked_until": 0.0})
                if now < rec["locked_until"]:
                    rem = int(rec["locked_until"] - now)
                    raise HTTPException(
                        status_code=429,
                        detail=f"Demasiados intentos fallidos. Volvé a intentar en {rem} segundos.",
                    )

                if not rm._current_pin_valid(payload.pin):
                    rec["fails"] += 1
                    if rec["fails"] >= MAX_PIN_FAILURES:
                        rec["locked_until"] = now + LOCKOUT_SECONDS
                        rec["fails"] = 0
                        raise HTTPException(
                            status_code=429,
                            detail="PIN bloqueado temporalmente (5 min) por 5 intentos fallidos.",
                        )
                    raise HTTPException(status_code=401, detail="PIN incorrecto o vencido.")

                rec["fails"] = 0
                rec["locked_until"] = 0.0

            raw_token = secrets.token_urlsafe(32)
            sid = uuid.uuid4().hex[:10]
            ua = (request.headers.get("user-agent") or "")[:180]
            dev_name = payload.device_name.strip() or ("Celular" if "Mobile" in ua else "Dispositivo LAN")
            now_iso = datetime.now().isoformat(timespec="seconds")

            with rm._conn() as conn:
                conn.execute(
                    """
                    INSERT INTO remote_sessions (id, token_hash, device_name, user_agent, client_ip, created_at, last_seen_at, revoked)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                    """,
                    (sid, _hash_token(raw_token), dev_name, ua, client_ip, now_iso, now_iso),
                )
                conn.commit()
            resp = JSONResponse({"ok": True, "session_id": sid, "device_name": dev_name, "token": raw_token})
            resp.set_cookie(
                key=REMOTE_COOKIE_NAME,
                value=raw_token,
                httponly=True,
                samesite="lax",
                path="/remote",
            )
            return resp

        @rapp.post("/remote/api/session-cookie")
        def remote_set_session_cookie(authorization: str | None = Header(default=None)) -> JSONResponse:
            rm._verify_token(authorization)
            raw_token = (authorization or "")[7:].strip()
            resp = JSONResponse({"ok": True})
            resp.set_cookie(
                key=REMOTE_COOKIE_NAME,
                value=raw_token,
                httponly=True,
                samesite="lax",
                path="/remote",
            )
            return resp

        @rapp.post("/remote/api/logout")
        def remote_logout(
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> JSONResponse:
            sess = rm._verify_token(authorization, sitges_remote_session)
            rm.revoke_session(sess["id"])
            resp = JSONResponse({"ok": True})
            resp.delete_cookie(key=REMOTE_COOKIE_NAME, path="/remote")
            return resp

        # --- LAN Drop (Compartir) endpoints autenticados ---
        @rapp.get("/remote/api/share/items")
        def remote_share_list(
            peer: str | None = None,
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            sess = rm._verify_token(authorization, sitges_remote_session)
            from backend.core.share import share_manager

            return share_manager.list_items(peer_name=peer or sess.get("device_name"))

        @rapp.post("/remote/api/share/text", status_code=201)
        def remote_share_text(
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            sess = rm._verify_token(authorization, sitges_remote_session)
            from backend.core.share import share_manager

            item = share_manager.create_text_item(
                str(body.get("text") or ""),
                str(body.get("sender_name") or sess.get("device_name") or "Remoto"),
                str(body.get("target_name") or "Todos"),
            )
            try:
                from backend.main import ws_manager

                ws_manager.broadcast_threadsafe("share_updated", {"action": "created", "item": item})
            except Exception:
                pass
            return {"ok": True, "item": item}

        @rapp.post("/remote/api/share/upload", status_code=201)
        async def remote_share_upload(
            request: Request,
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            sess = rm._verify_token(authorization, sitges_remote_session)
            from backend.core.share import share_manager

            fname = request.headers.get("x-file-name") or "archivo"
            sender = request.headers.get("x-sender-name") or sess.get("device_name") or "Remoto"
            target = request.headers.get("x-target-name") or "Todos"
            ctype = request.headers.get("content-type") or "application/octet-stream"
            item = await share_manager.save_stream_upload(
                request,
                filename=fname,
                content_type=ctype,
                sender_name=sender,
                target_name=target,
            )
            try:
                from backend.main import ws_manager

                ws_manager.broadcast_threadsafe("share_updated", {"action": "created", "item": item})
            except Exception:
                pass
            return {"ok": True, "item": item}

        @rapp.get("/remote/api/share/files/{item_id}")
        def remote_share_file(
            item_id: str,
            request: Request,
            inline: bool = False,
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> Response:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.share import share_manager

            return share_manager.build_file_response(item_id, request, inline=inline)

        @rapp.delete("/remote/api/share/items/{item_id}")
        def remote_share_delete(
            item_id: str,
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.share import share_manager

            if not share_manager.delete_item(item_id):
                raise HTTPException(status_code=404, detail="Elemento no encontrado.")
            return {"ok": True, "deleted": item_id}

        @rapp.delete("/remote/api/share/items")
        def remote_share_clear(
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.share import share_manager

            return {"ok": True, "deleted_count": share_manager.clear_all()}

        @rapp.post("/remote/api/share/items/{item_id}/open-tv")
        async def remote_share_open_tv(
            item_id: str,
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.share import share_manager

            return await asyncio.to_thread(share_manager.open_on_tv, item_id)

        # --- Radios y Sonidos ambiente (autenticados) ---
        @rapp.get("/remote/api/radio/status")
        def remote_radio_status(
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.radio_ambient import radio_ambient_manager

            return {
                "state": radio_ambient_manager.get_state(),
                "stations": radio_ambient_manager.list_stations(),
            }

        @rapp.post("/remote/api/radio/play")
        async def remote_radio_play(
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.radio_ambient import radio_ambient_manager

            stype = str(body.get("source_type") or "").strip().lower()
            sid = str(body.get("source_id") or "").strip()
            try:
                if stype == "ambient":
                    st = await radio_ambient_manager.play_ambient(sid)
                elif stype == "radio":
                    st = await radio_ambient_manager.play_station(sid)
                else:
                    raise ValueError("source_type debe ser 'ambient' o 'radio'.")
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            return {"ok": True, "state": st}

        @rapp.post("/remote/api/radio/stop")
        async def remote_radio_stop(
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.radio_ambient import radio_ambient_manager

            st = await radio_ambient_manager.stop(reason="remote")
            return {"ok": True, "state": st}

        @rapp.post("/remote/api/radio/volume")
        async def remote_radio_volume(
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.radio_ambient import radio_ambient_manager

            vol = float(body.get("volume", 0.55))
            st = await radio_ambient_manager.set_volume(vol)
            return {"ok": True, "state": st}

        @rapp.post("/remote/api/radio/sleep-timer")
        async def remote_radio_sleep_timer(
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.radio_ambient import radio_ambient_manager

            mins = float(body.get("minutes", 0))
            fade = int(body.get("fade_seconds", 60))
            st = await radio_ambient_manager.set_sleep_timer(mins, fade)
            return {"ok": True, "state": st}

        @rapp.post("/remote/api/radio/stations", status_code=201)
        def remote_radio_create_station(
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.radio_ambient import radio_ambient_manager

            try:
                st = radio_ambient_manager.create_station(
                    str(body.get("name") or ""),
                    str(body.get("url") or ""),
                    bool(body.get("favorite", False)),
                    source=str(body.get("source") or "manual"),
                    station_uuid=body.get("station_uuid"),
                    country_code=str(body.get("country_code") or ""),
                    tags=str(body.get("tags") or ""),
                    codec=str(body.get("codec") or ""),
                    bitrate=int(body.get("bitrate") or 0),
                    is_hls=body.get("is_hls"),
                    favicon_url=body.get("favicon_url"),
                    volume_offset=float(body.get("volume_offset", 1.0)),
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            return {"ok": True, "station": st, "stations": radio_ambient_manager.list_stations()}

        @rapp.post("/remote/api/radio/stations/{station_id}/refresh")
        async def remote_radio_refresh_station(
            station_id: str,
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.radio_ambient import radio_ambient_manager

            try:
                st = await radio_ambient_manager.refresh_station(station_id)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except RuntimeError as exc:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            return {"ok": True, "station": st, "stations": radio_ambient_manager.list_stations()}

        @rapp.post("/remote/api/radio/stations/import-m3u")
        def remote_radio_import_m3u(
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.radio_ambient import radio_ambient_manager

            try:
                return radio_ambient_manager.import_playlist_text(str(body.get("text") or ""))
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        @rapp.get("/remote/api/radio/stations/export-m3u")
        def remote_radio_export_m3u(
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> Response:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.radio_ambient import radio_ambient_manager

            return Response(
                content=radio_ambient_manager.export_m3u_text().encode("utf-8"),
                media_type="audio/x-mpegurl; charset=utf-8",
                headers={
                    "Content-Disposition": 'attachment; filename="sitges-home-radios.m3u"',
                    "X-Content-Type-Options": "nosniff",
                },
            )

        @rapp.get("/remote/api/radio/browser/search")
        async def remote_radio_browser_search(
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
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.radio_ambient import radio_ambient_manager

            try:
                items = await radio_ambient_manager.browser.search(
                    q=q,
                    countrycode=countrycode,
                    tag=tag,
                    codec=codec,
                    bitrate_min=bitrate_min,
                    hidebroken=hidebroken,
                    order=order,
                    limit=limit,
                    offset=offset,
                    include_hls=include_hls,
                    saved_uuids=radio_ambient_manager.get_saved_uuids(),
                )
                return {"ok": True, "stations": items, "count": len(items)}
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"Radio Browser no disponible: {exc}") from exc

        @rapp.get("/remote/api/radio/browser/tags")
        async def remote_radio_browser_tags(
            q: str = "",
            limit: int = 24,
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.radio_ambient import radio_ambient_manager

            return {"ok": True, "tags": await radio_ambient_manager.browser.get_tags(q=q, limit=limit)}

        @rapp.post("/remote/api/radio/browser/click/{station_uuid}")
        async def remote_radio_browser_click(
            station_uuid: str,
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.radio_ambient import radio_ambient_manager

            return {"ok": await radio_ambient_manager.browser.notify_click(station_uuid)}

        @rapp.post("/remote/api/radio/preview")
        async def remote_radio_preview(
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
            sitges_remote_session: str | None = Cookie(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization, sitges_remote_session)
            from backend.core.radio_ambient import radio_ambient_manager

            try:
                st = await radio_ambient_manager.play_preview(
                    url=str(body.get("url") or ""),
                    title=str(body.get("title") or "Vista previa"),
                    is_hls=bool(body.get("is_hls", False)),
                    station_uuid=body.get("station_uuid"),
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            return {"ok": True, "state": st}

        @rapp.get("/remote/api/status")
        def remote_status(authorization: str | None = Header(default=None)) -> dict[str, Any]:
            rm._verify_token(authorization)
            return rm._collect_safe_mobile_status()

        @rapp.get("/remote/api/advanced-devices")
        async def remote_list_advanced_devices(
            refresh: bool = False,
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization)
            from backend.core.advanced_devices import advanced_device_manager

            devices = await asyncio.to_thread(
                advanced_device_manager.list_devices, refresh, False, True
            )
            return {"devices": devices}

        @rapp.post("/remote/api/advanced-devices/{device_id}/action")
        async def remote_advanced_device_action(
            device_id: str,
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization)
            code = str(body.get("code") or "").strip()
            if not code or "value" not in body:
                raise HTTPException(status_code=400, detail="Faltan parámetros 'code' y 'value'.")
            from backend.core.advanced_devices import advanced_device_manager

            allowed = await asyncio.to_thread(
                advanced_device_manager.list_devices, False, False, True
            )
            if not any(d["id"] == device_id for d in allowed):
                raise HTTPException(status_code=403, detail="Dispositivo no habilitado en Remoto móvil.")
            return await asyncio.to_thread(
                advanced_device_manager.execute_action, device_id, code, body["value"]
            )

        @rapp.get("/remote/api/vacuums")
        async def remote_list_vacuums(
            refresh: bool = False,
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization)
            from backend.fixtures.tuya_lan.fixture import list_vacuums

            return {"vacuums": await asyncio.to_thread(list_vacuums, refresh)}

        @rapp.post("/remote/api/vacuums/{device_id}/command")
        async def remote_vacuum_command(
            device_id: str,
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization)
            code = str(body.get("code") or "").strip()
            if not code or "value" not in body:
                raise HTTPException(status_code=400, detail="Faltan parámetros 'code' y 'value'.")
            from backend.fixtures.tuya_lan.fixture import send_vacuum_command

            return await asyncio.to_thread(send_vacuum_command, device_id, code, body["value"])

        @rapp.post("/remote/api/tv/{tv_id}/key")
        async def remote_tv_key(
            tv_id: str,
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization)
            from backend.fixtures.android_tv.fixture import send_tv_key_async

            return await send_tv_key_async(tv_id, str(body.get("key", "")))

        @rapp.post("/remote/api/tv/{tv_id}/launch")
        async def remote_tv_launch(
            tv_id: str,
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization)
            from backend.fixtures.android_tv.fixture import launch_tv_app_async

            return await launch_tv_app_async(tv_id, str(body.get("app_link", "")))

        @rapp.post("/remote/api/domotics/{provider}/{device_id:path}/power")
        async def remote_domotics_power(
            provider: str,
            device_id: str,
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization)
            on = bool(body.get("on", True))
            if provider == "tuya_lan":
                from backend.fixtures.tuya_lan.fixture import set_tuya_power

                return await asyncio.to_thread(set_tuya_power, device_id, on)
            if provider == "sonoff_lan":
                from backend.fixtures.sonoff_lan.fixture import set_sonoff_power

                return await asyncio.to_thread(set_sonoff_power, device_id, on)
            if provider == "home_assistant":
                from backend.fixtures.home_assistant.fixture import call_ha_entity_action

                return await asyncio.to_thread(call_ha_entity_action, device_id, "turn_on" if on else "turn_off")
            raise HTTPException(status_code=400, detail="Proveedor no soportado.")

        @rapp.post("/remote/api/scenes/{scene_id}/run")
        async def remote_run_scene(
            scene_id: str,
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization)
            res = await asyncio.to_thread(automation_manager.run_scene, scene_id, "remote")
            if res.get("disabled"):
                raise HTTPException(status_code=409, detail=res.get("error") or "La escena está deshabilitada.")
            return res

        @rapp.post("/remote/api/apps/{app_id}/launch")
        async def remote_launch_app(
            app_id: str,
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization)
            from backend.fixtures.launcher.fixture import launch_app

            return await asyncio.to_thread(launch_app, app_id)

        @rapp.post("/remote/api/pc/volume")
        def remote_pc_volume(
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization)
            if "muted" in body:
                return os_adapter.set_mute(bool(body["muted"]))
            return os_adapter.set_volume(int(body.get("level", 50)))

        @rapp.post("/remote/api/pc/media")
        def remote_pc_media(
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization)
            return os_adapter.send_media_key(str(body.get("action", "play_pause")))

        @rapp.post("/remote/api/pc/keep-awake")
        def remote_pc_keep_awake(
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization)
            return os_adapter.set_keep_awake(enabled=bool(body.get("enabled", True)))

        @rapp.post("/remote/api/command")
        async def remote_command(
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization)
            from backend.core.router import hybrid_router

            text = str(body.get("text") or "").strip()
            if not text:
                raise HTTPException(status_code=400, detail="Comando vacío.")
            return await asyncio.to_thread(hybrid_router.route, text, False)

        @rapp.post("/remote/api/confirm-shutdown")
        def remote_confirm_shutdown(
            body: dict[str, Any],
            authorization: str | None = Header(default=None),
        ) -> dict[str, Any]:
            rm._verify_token(authorization)
            from backend.core.router import hybrid_router

            return hybrid_router.confirm_shutdown(bool(body.get("confirmed", False)), simulate=False)

        return rapp


remote_manager = RemoteManager()
