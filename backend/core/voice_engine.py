"""Voice engine: Vosk hot-editable wake word, real dictionary validation, VAD, faster-whisper STT, and edge-tts/Piper TTS."""

from __future__ import annotations

import asyncio
import ctypes
import json
import logging
import math
import os
import queue
import re
import sys
import tempfile
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable

from backend.core.config import config_manager
from backend.core.model_manager import model_manager
from backend.core.os_adapter import os_adapter

logger = logging.getLogger("sitges_home.voice_engine")

# Lista embebida de palabras cotidianas frecuentes en español (riesgo alto de falsos positivos)
COMMON_SPANISH_WORDS: set[str] = {
    "a", "al", "algo", "alguien", "alli", "aca", "alla", "ahora", "antes", "aqui",
    "agua", "aire", "amigo", "amiga", "amor", "ano", "arbol", "arriba", "abajo", "asi",
    "baja", "bajar", "bien", "bueno", "buena", "buenas", "buenos", "buscar",
    "cada", "calle", "cama", "cambiar", "camino", "casa", "casi", "cerca", "che",
    "chico", "chica", "cielo", "claro", "cosa", "cosas", "comer", "como", "compu",
    "con", "cuando", "cuanto", "cuatro", "cuerpo", "dale", "dar", "de", "decir",
    "del", "desde", "despues", "dia", "dias", "dice", "dijo", "donde", "dos",
    "el", "ella", "ellas", "ellos", "en", "encima", "entonces", "entre", "era",
    "es", "esa", "ese", "eso", "esta", "estar", "estas", "este", "esto", "estoy",
    "familia", "favor", "fuego", "fuera", "fui", "gente", "gracias", "grande",
    "haber", "habia", "hablar", "hace", "hacer", "hacia", "hasta", "hay", "hey",
    "hijo", "hija", "historia", "hola", "hombre", "hora", "hoy", "idea", "ir",
    "la", "lado", "largo", "las", "le", "les", "libro", "listo", "llama", "llamar",
    "llegar", "llevar", "lo", "los", "luego", "lugar", "luz", "luces",
    "madre", "mal", "malo", "mama", "manana", "mano", "mas", "me", "mejor",
    "menos", "mesa", "mes", "mi", "mientras", "mil", "minuto", "mira", "mirar",
    "mismo", "momento", "mucho", "mucha", "mujer", "mundo", "musica", "muy",
    "nada", "nadie", "ni", "nino", "nina", "no", "noche", "nombre", "nos",
    "nosotros", "nuevo", "nueva", "nunca", "o", "ocho", "ojo", "otra", "otro",
    "oye", "padre", "pais", "palabra", "papa", "para", "parece", "parte", "pasar",
    "paso", "pausa", "pausar", "pelicula", "pensar", "pequeno", "pero", "perro",
    "persona", "pie", "play", "poco", "poder", "pone", "poner", "por", "porque",
    "primero", "pronto", "puede", "puedo", "puerta", "pues", "punto",
    "que", "quedar", "querer", "quien", "quiero", "quince", "quizas",
    "rato", "razon", "reproducir", "saber", "salir", "se", "seguir", "segundo",
    "seis", "semana", "senor", "sentir", "ser", "serie", "si", "siempre", "siete",
    "sin", "sino", "sobre", "sol", "solo", "somos", "son", "soy", "su", "sube",
    "subi", "subir", "sus", "tal", "tambien", "tampoco", "tan", "tanto", "tarde",
    "te", "tele", "television", "tema", "tener", "tengo", "tiempo", "tiene",
    "tierra", "tipo", "toda", "todas", "todo", "todos", "tomar", "trabajo",
    "tres", "tu", "tus", "tv", "ultimo", "un", "una", "uno", "unos", "usar",
    "va", "vamos", "van", "varios", "vas", "ve", "veces", "ver", "verdad", "vez",
    "vida", "video", "viene", "vino", "vivir", "volumen", "vos", "voy", "y", "ya", "yo",
}

FALLBACK_TTS_PRESETS: dict[str, dict[str, str]] = {
    "ar_female": {
        "id": "ar_female",
        "label": "Mujer argentina",
        "voice": "es-AR-ElenaNeural",
        "locale": "es-AR",
        "gender": "Female",
        "description": "Español rioplatense (por defecto)",
    },
    "ar_male": {
        "id": "ar_male",
        "label": "Hombre argentino",
        "voice": "es-AR-TomasNeural",
        "locale": "es-AR",
        "gender": "Male",
        "description": "Español rioplatense masculino",
    },
    "neutral_female": {
        "id": "neutral_female",
        "label": "Mujer neutro",
        "voice": "es-MX-DaliaNeural",
        "locale": "es-MX",
        "gender": "Female",
        "description": "Español latinoamericano neutro",
    },
    "neutral_male": {
        "id": "neutral_male",
        "label": "Hombre neutro",
        "voice": "es-MX-JorgeNeural",
        "locale": "es-MX",
        "gender": "Male",
        "description": "Español latinoamericano neutro masculino",
    },
}


def normalize_spanish(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.strip().lower())
    without_accents = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    cleaned = re.sub(r"[^a-z0-9\s]", " ", without_accents)
    return re.sub(r"\s+", " ", cleaned).strip()


def rate_multiplier_to_edge_str(rate: float) -> str:
    clamped = max(0.75, min(1.5, float(rate)))
    pct = round((clamped - 1.0) * 100)
    return f"+{pct}%" if pct >= 0 else f"{pct}%"


class VoiceEngine:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._state: str = "idle"
        self._running = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._vosk_model = None
        self._whisper_model = None
        self._whisper_loaded_size: str | None = None
        self._tts_presets_cache: dict[str, dict[str, str]] | None = None

        # Modo prueba de 3 repeticiones + escucha libre para alias fonéticos
        self._test_mode_active = False
        self._test_hits = 0
        self._test_target = 3
        self._test_last_heard: str = ""
        self._test_heard_history: list[str] = []

        # Push-to-talk (comparte el mismo pipeline unificado que wake word)
        self._ptt_active = False
        self._ptt_manual_stop = threading.Event()
        self._ptt_thread: threading.Thread | None = None
        self._capture_busy = threading.Lock()

        # Callbacks conectados por main.py
        self._state_callback: Callable[[str, dict[str, Any]], None] | None = None
        self._command_handler: Callable[[str], dict[str, Any]] | None = None

        if model_manager.get_vosk_model_path() is None:
            self._state = "model_missing"

    def set_callbacks(
        self,
        state_callback: Callable[[str, dict[str, Any]], None],
        command_handler: Callable[[str], dict[str, Any]],
    ) -> None:
        self._state_callback = state_callback
        self._command_handler = command_handler

    def _emit_event(self, state: str, extra: dict[str, Any] | None = None) -> None:
        voice_cfg = config_manager.get_section("voice")
        payload = {
            "state": state,
            "auto_hide_seconds": int(voice_cfg.get("overlay_auto_hide_seconds", 6)),
            **(extra or {}),
        }
        if self._state_callback:
            try:
                self._state_callback(state, payload)
            except Exception:
                pass

    def _set_state(self, state: str, extra: dict[str, Any] | None = None, emit: bool = True) -> None:
        with self._lock:
            self._state = state
        if emit:
            self._emit_event(state, extra)

    def _passive_state(self) -> str:
        if config_manager.get_section("system").get("mic_muted"):
            return "muted"
        if self._running:
            return "listening"
        if model_manager.get_vosk_model_path() is None:
            return "model_missing"
        return "idle"

    def get_status(self) -> dict[str, Any]:
        voice_cfg = config_manager.get_section("voice")
        system_cfg = config_manager.get_section("system")
        vosk_ready = model_manager.get_vosk_model_path() is not None
        whisper_size = voice_cfg.get("whisper_size", "base")
        whisper_ready = model_manager.get_whisper_model_path(whisper_size) is not None
        muted = bool(system_cfg.get("mic_muted", False))

        effective_state = self._state
        if muted:
            effective_state = "muted"
        elif not vosk_ready and self._state in ("idle", "model_missing"):
            effective_state = "model_missing"

        return {
            "state": effective_state,
            "running": self._running,
            "muted": muted,
            "wake_word": voice_cfg.get("wake_word", "sitges"),
            "wake_word_aliases": list(voice_cfg.get("wake_word_aliases", [])),
            "vosk_ready": vosk_ready,
            "whisper_ready": whisper_ready,
            "whisper_size": whisper_size,
            "test_mode_active": self._test_mode_active,
            "test_hits": self._test_hits,
            "test_target": self._test_target,
            "test_last_heard": self._test_last_heard,
            "test_heard_history": list(self._test_heard_history[-5:]),
            "config": voice_cfg,
        }

    # --- Dispositivos de micrófono ---
    def list_microphones(self) -> list[dict[str, Any]]:
        try:
            import sounddevice as sd

            devices = sd.query_devices()
            default_in = sd.default.device[0] if isinstance(sd.default.device, (list, tuple)) else sd.default.device
            mics: list[dict[str, Any]] = []
            for idx, dev in enumerate(devices):
                if dev.get("max_input_channels", 0) > 0:
                    mics.append(
                        {
                            "index": idx,
                            "name": str(dev.get("name", f"Micrófono {idx}")),
                            "channels": int(dev.get("max_input_channels", 1)),
                            "sample_rate": int(dev.get("default_samplerate", 16000)),
                            "is_default": idx == default_in,
                        }
                    )
            return mics
        except Exception as exc:
            logger.warning("No se pudieron listar micrófonos con sounddevice: %s", exc)
            return []

    # --- Validación real contra el diccionario de Vosk ---
    def _ensure_vosk_model(self):
        vosk_path = model_manager.get_vosk_model_path()
        if vosk_path is None:
            return None
        with self._lock:
            if self._vosk_model is None:
                from vosk import Model, SetLogLevel

                SetLogLevel(-1)
                self._vosk_model = Model(str(vosk_path))
            return self._vosk_model

    def _check_tokens_in_vosk_model(self, raw_tokens: list[str]) -> tuple[bool, list[str]]:
        """Verifica cada token contra el diccionario real del modelo Vosk cargado."""
        model = self._ensure_vosk_model()
        if model is None:
            return (False, [])

        missing: list[str] = []
        for token in raw_tokens:
            norm_tok = normalize_spanish(token)
            if not norm_tok:
                continue
            # Probar tanto con la forma normalizada como la minúscula original con tilde
            found_norm = model.vosk_model_find_word(norm_tok) >= 0
            found_raw = model.vosk_model_find_word(token.lower()) >= 0
            if not (found_norm or found_raw):
                missing.append(token)
        return (True, missing)

    def validate_wake_word(self, phrase: str) -> dict[str, Any]:
        raw = phrase.strip()
        norm = normalize_spanish(raw)
        tokens = [t for t in norm.split(" ") if t]
        raw_tokens = [re.sub(r"[^\wáéíóúüñÁÉÍÓÚÜÑ]", "", t) for t in raw.split() if t.strip()]
        base_for_presets = norm if norm else "sitges"
        presets = [
            f"che {base_for_presets}",
            f"hey {base_for_presets}",
            f"hola {base_for_presets}",
        ]

        details: list[str] = []
        severity = "green"  # green | yellow | red
        override_message: str | None = None

        # Nivel 1: longitud mínima y lista de palabras frecuentes en español
        if not tokens or len(norm) < 3:
            severity = "red"
            details.append("Demasiado corta: usá al menos 3 letras o una frase de 2 palabras.")
        elif len(tokens) == 1 and tokens[0] in COMMON_SPANISH_WORDS:
            severity = "red"
            details.append(
                f"'{raw}' es una palabra muy común en español y generaría muchos falsos positivos."
            )
        elif len(tokens) > 1 and all(t in COMMON_SPANISH_WORDS for t in tokens):
            severity = "yellow"
            details.append("Combina palabras frecuentes; probala 3 veces para verificar falsos positivos.")

        # Nivel 2: riesgo de falsos positivos / longitud corta
        if severity != "red":
            if len(tokens) == 1 and len(tokens[0]) <= 4:
                severity = "yellow"
                details.append("Palabra única muy breve (≤4 letras): puede activarse con conversaciones de la TV.")
            elif len(tokens) == 1 and any(
                tokens[0] in w or w in tokens[0]
                for w in ("hola", "casa", "tele", "agua", "bueno", "pausa", "para", "como")
                if len(w) >= 4 and tokens[0] != w
            ):
                severity = "yellow"
                details.append("Tiene similitud fonética con palabras cotidianas en español.")

        # Nivel 3: verificación REAL contra el diccionario del modelo vosk-model-small-es-0.42
        vocab_checked = False
        in_vocab: bool | None = None
        missing_tokens: list[str] = []
        if tokens:
            try:
                vocab_checked, missing_tokens = self._check_tokens_in_vosk_model(raw_tokens or tokens)
            except Exception as exc:
                logger.warning("Error consultando vocabulario de Vosk: %s", exc)
                vocab_checked = False

        if vocab_checked:
            in_vocab = len(missing_tokens) == 0
            if not in_vocab:
                severity = "red"
                override_message = (
                    "El modelo de voz no conoce esta palabra, por eso no podrá activarse directamente."
                )
                details.append(
                    f"No figura en el diccionario de vosk-model-small-es-0.42: {', '.join(missing_tokens)}. "
                    "Podés usar 'Probar 3 veces' para guardar cómo la escucha Vosk como alias fonético."
                )
            else:
                details.append("Verificada en el diccionario real de vosk-model-small-es-0.42.")
        else:
            details.append("Descargá el modelo Vosk español para validar contra su diccionario real.")

        if override_message:
            message = override_message
        elif severity == "green":
            message = "Excelente palabra de activación: distintiva y con bajo riesgo de falsos positivos."
        elif severity == "yellow":
            message = "Aceptable con precaución: puede mejorar agregando un prefijo breve."
        else:
            message = "No recomendada sola: demasiado frecuente o corta. Elegí uno de los presets sugeridos."

        return {
            "status": severity,
            "word": raw,
            "normalized": norm,
            "message": message,
            "details": details,
            "vocab_checked": vocab_checked,
            "in_vocab": in_vocab,
            "missing_tokens": missing_tokens,
            "suggestions": [] if severity == "green" else presets,
        }

    # --- TTS con edge-tts (4 presets dinámicos) + Piper opcional ---
    async def list_tts_presets_async(self) -> dict[str, Any]:
        presets = {k: dict(v) for k, v in FALLBACK_TTS_PRESETS.items()}
        source = "fallback"
        try:
            import edge_tts

            voices = await edge_tts.list_voices()
            by_short = {v.get("ShortName"): v for v in voices}

            def pick(preferred: list[str], locale_prefix: str, gender: str, default_voice: str) -> str:
                for short in preferred:
                    if short in by_short:
                        return short
                for v in voices:
                    if str(v.get("Locale", "")).startswith(locale_prefix) and v.get("Gender") == gender:
                        return str(v["ShortName"])
                return default_voice

            presets["ar_female"]["voice"] = pick(["es-AR-ElenaNeural"], "es-AR", "Female", "es-AR-ElenaNeural")
            presets["ar_male"]["voice"] = pick(["es-AR-TomasNeural"], "es-AR", "Male", "es-AR-TomasNeural")
            presets["neutral_female"]["voice"] = pick(
                ["es-MX-DaliaNeural", "es-US-PalomaNeural"], "es-MX", "Female", "es-MX-DaliaNeural"
            )
            presets["neutral_male"]["voice"] = pick(
                ["es-MX-JorgeNeural", "es-US-AlonsoNeural"], "es-MX", "Male", "es-MX-JorgeNeural"
            )
            source = "edge_tts"
            self._tts_presets_cache = presets
        except Exception as exc:
            logger.warning("No se pudo consultar edge_tts.list_voices(), usando presets locales: %s", exc)

        voice_cfg = config_manager.get_section("voice")
        return {
            "source": source,
            "presets": list(presets.values()),
            "current_preset": voice_cfg.get("tts_preset", "ar_female"),
            "current_voice": voice_cfg.get("tts_voice", presets["ar_female"]["voice"]),
            "current_rate": float(voice_cfg.get("tts_rate", 1.0)),
            "feedback_mode": voice_cfg.get("feedback_mode", "spoken"),
            "tts_engine": voice_cfg.get("tts_engine", "edge"),
            "piper_installed": model_manager.get_model_path("piper-es") is not None,
        }

    def play_beep(self, freq: int = 880, duration_ms: int = 120) -> None:
        if sys.platform == "win32":
            try:
                import winsound

                winsound.Beep(freq, duration_ms)
            except Exception:
                pass

    def _play_mp3_windows(self, path: Path) -> None:
        if sys.platform != "win32":
            return
        winmm = ctypes.windll.winmm
        alias = f"sh_tts_{int(time.time() * 1000) % 100000}"
        winmm.mciSendStringW(f'open "{path}" type mpegvideo alias {alias}', None, 0, None)
        try:
            winmm.mciSendStringW(f"play {alias} wait", None, 0, None)
        finally:
            winmm.mciSendStringW(f"close {alias}", None, 0, None)

    async def speak_async(
        self,
        text: str,
        preset_override: str | None = None,
        rate_override: float | None = None,
        force_spoken: bool = False,
        emit_overlay: bool = True,
        transcript: str | None = None,
    ) -> dict[str, Any]:
        voice_cfg = config_manager.get_section("voice")
        feedback_mode = voice_cfg.get("feedback_mode", "spoken")

        if not force_spoken and feedback_mode == "beep_only":
            self.play_beep(760, 110)
            return {"ok": True, "mode": "beep_only"}

        preset_id = preset_override or voice_cfg.get("tts_preset", "ar_female")
        presets_map = self._tts_presets_cache or FALLBACK_TTS_PRESETS
        voice_name = presets_map.get(preset_id, FALLBACK_TTS_PRESETS["ar_female"])["voice"]
        rate_val = rate_override if rate_override is not None else float(voice_cfg.get("tts_rate", 1.0))
        rate_str = rate_multiplier_to_edge_str(rate_val)

        if emit_overlay:
            self._set_state("speaking", {"transcript": transcript, "response": text})

        tmp_path = Path(tempfile.gettempdir()) / f"sitges_tts_{int(time.time() * 1000)}.mp3"
        try:
            import edge_tts

            communicate = edge_tts.Communicate(text=text, voice=voice_name, rate=rate_str)
            await communicate.save(str(tmp_path))
            await asyncio.to_thread(self._play_mp3_windows, tmp_path)
            return {"ok": True, "engine": "edge_tts", "voice": voice_name, "rate": rate_str}
        except Exception as exc:
            logger.warning("Fallo edge-tts (%s), reproduciendo beep de respaldo.", exc)
            self.play_beep(620, 140)
            return {"ok": False, "engine": "fallback_beep", "error": str(exc)}
        finally:
            tmp_path.unlink(missing_ok=True)
            if emit_overlay and self._state == "speaking":
                self._set_state(self._passive_state(), emit=False)

    # --- Control del loop de escucha continua (Vosk + VAD + faster-whisper) ---
    def _build_grammar_phrases(self, voice_cfg: dict[str, Any]) -> list[str]:
        """Devuelve la wake word y todos los alias fonéticos normalizados en minúsculas sin tildes."""
        phrases: list[str] = []
        primary = normalize_spanish(str(voice_cfg.get("wake_word", "sitges")))
        if primary:
            phrases.append(primary)
        for alias in voice_cfg.get("wake_word_aliases", []) or []:
            norm_a = normalize_spanish(str(alias))
            if norm_a and norm_a not in phrases:
                phrases.append(norm_a)
        return phrases or ["sitges"]

    def start_listening(self) -> dict[str, Any]:
        if model_manager.get_vosk_model_path() is None:
            self._set_state("model_missing")
            return {"ok": False, "error": "Descargá primero el modelo Vosk español en Voz e IAs."}

        with self._lock:
            if self._running:
                return {"ok": True, "state": self._state}
            self._stop_event.clear()
            self._running = True
            self._thread = threading.Thread(target=self._listen_loop, daemon=True)
            self._thread.start()

        config_manager.update_section("voice", {"enabled": True})
        return {"ok": True, "state": "listening"}

    def stop_listening(self) -> dict[str, Any]:
        with self._lock:
            self._stop_event.set()
            self._running = False
            self._test_mode_active = False
        config_manager.update_section("voice", {"enabled": False})
        self._set_state("idle")
        return {"ok": True, "state": "idle"}

    def start_wake_test(self) -> dict[str, Any]:
        with self._lock:
            self._test_mode_active = True
            self._test_hits = 0
            self._test_target = 3
            self._test_last_heard = ""
            self._test_heard_history = []
        if not self._running and model_manager.get_vosk_model_path() is not None:
            self.start_listening()
        payload = {
            "active": True,
            "hits": 0,
            "target": 3,
            "last_heard": "",
            "heard_history": [],
        }
        self._emit_event(self._passive_state(), {"wake_test": payload})
        return payload

    def stop_wake_test(self) -> dict[str, Any]:
        with self._lock:
            self._test_mode_active = False
        payload = {
            "active": False,
            "hits": self._test_hits,
            "target": self._test_target,
            "last_heard": self._test_last_heard,
            "heard_history": list(self._test_heard_history[-5:]),
        }
        self._emit_event(self._passive_state(), {"wake_test": payload})
        return payload

    def _get_whisper_model(self):
        voice_cfg = config_manager.get_section("voice")
        size = voice_cfg.get("whisper_size", "base")
        with self._lock:
            if self._whisper_model is not None and self._whisper_loaded_size == size:
                return self._whisper_model
            from faster_whisper import WhisperModel

            local_path = model_manager.get_whisper_model_path(size)
            model_ref = str(local_path) if local_path is not None else size
            cpu_threads = min(8, max(2, os.cpu_count() or 4))
            self._whisper_model = WhisperModel(
                model_ref,
                device="cpu",
                compute_type="int8",
                cpu_threads=cpu_threads,
                num_workers=1,
            )
            self._whisper_loaded_size = size
            print(
                f"[whisper] Modelo cargado en caché: size={size}, compute_type=int8, cpu_threads={cpu_threads}",
                flush=True,
            )
            return self._whisper_model

    def transcribe_pcm16(self, pcm_bytes: bytes, sample_rate: int = 16000) -> tuple[str, int]:
        if not pcm_bytes:
            return ("", 0)
        import numpy as np

        started = time.monotonic()
        audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        model = self._get_whisper_model()
        segments, _ = model.transcribe(
            audio,
            language="es",
            beam_size=1,
            best_of=1,
            without_timestamps=True,
            condition_on_previous_text=False,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 300},
        )
        text = " ".join(seg.text.strip() for seg in segments).strip()
        elapsed_ms = round((time.monotonic() - started) * 1000)
        return (text, elapsed_ms)

    def _record_command_unified(
        self,
        audio_q: "queue.Queue[bytes]",
        manual_stop: threading.Event | None = None,
        silence_duration_s: float = 1.3,
        max_recording_s: float = 10.0,
        no_speech_timeout_s: float = 5.0,
    ) -> tuple[bytes, dict[str, Any]]:
        """Captura unificada (wake word y pulsar-para-hablar) con calibración de ruido ambiente (~300 ms) y corte automático por silencio."""
        vad = None
        try:
            import webrtcvad

            vad = webrtcvad.Vad(2)
        except Exception:
            vad = None

        frame_ms = 30
        frame_bytes = 960  # 30 ms a 16 kHz 16-bit mono
        calib_frames_target = 10  # ~300 ms de piso de ruido ambiente
        max_silent_frames = max(15, int((silence_duration_s * 1000) / frame_ms))

        collected = bytearray()
        buffer = bytearray()
        calib_rms_values: list[float] = []
        noise_floor_rms = 250.0
        rms_threshold = 450.0

        started_at = time.monotonic()
        speech_started = False
        silent_frames = 0
        stop_reason = "max_duration"

        while not self._stop_event.is_set():
            elapsed = time.monotonic() - started_at
            if manual_stop is not None and manual_stop.is_set():
                stop_reason = "manual_stop"
                break
            if elapsed >= max_recording_s:
                stop_reason = "max_duration"
                break
            if not speech_started and elapsed >= no_speech_timeout_s:
                stop_reason = "no_speech_timeout"
                break

            try:
                chunk = audio_q.get(timeout=0.08)
            except queue.Empty:
                continue

            buffer.extend(chunk)
            while len(buffer) >= frame_bytes:
                frame = bytes(buffer[:frame_bytes])
                del buffer[:frame_bytes]

                samples = memoryview(frame).cast("h")
                rms = math.sqrt(sum(s * s for s in samples) / max(1, len(samples)))

                # Fase 1: calibración rápida del piso de ruido (~300 ms)
                if len(calib_rms_values) < calib_frames_target:
                    calib_rms_values.append(rms)
                    if len(calib_rms_values) == calib_frames_target:
                        noise_floor_rms = sum(calib_rms_values) / len(calib_rms_values)
                        rms_threshold = max(350.0, noise_floor_rms * 2.2)
                    collected.extend(frame)
                    continue

                collected.extend(frame)

                vad_speech = bool(vad.is_speech(frame, 16000)) if vad is not None else True
                rms_speech = rms >= rms_threshold
                is_speech = (vad_speech and rms_speech) if vad is not None else rms_speech

                if is_speech:
                    speech_started = True
                    silent_frames = 0
                elif speech_started:
                    silent_frames += 1
                    if silent_frames >= max_silent_frames:
                        stop_reason = "silence"
                        break

            if stop_reason == "silence":
                break

        metrics = {
            "record_s": round(time.monotonic() - started_at, 2),
            "speech_detected": speech_started,
            "stop_reason": stop_reason,
            "noise_rms": round(noise_floor_rms, 1),
            "threshold": round(rms_threshold, 1),
            "silence_ms": silent_frames * frame_ms,
        }
        return (bytes(collected) if speech_started or stop_reason == "manual_stop" else b"", metrics)

    def _listen_loop(self) -> None:
        try:
            import sounddevice as sd
            from vosk import KaldiRecognizer

            vosk_model = self._ensure_vosk_model()
            if vosk_model is None:
                self._set_state("model_missing")
                self._running = False
                return

            audio_q: queue.Queue[bytes] = queue.Queue()

            def _audio_cb(indata, _frames, _time_info, _status):
                if not self._ptt_active:
                    audio_q.put(bytes(indata))

            voice_cfg = config_manager.get_section("voice")
            device_idx = voice_cfg.get("mic_device_index")
            current_phrases = self._build_grammar_phrases(voice_cfg)
            rec = KaldiRecognizer(vosk_model, 16000, json.dumps(current_phrases + ["[unk]"]))
            # Reconocedor en modo libre (sin grammar) para capturar literalmente qué escucha Vosk durante "Probar 3 veces"
            free_rec = KaldiRecognizer(vosk_model, 16000)

            self._set_state("listening")

            with sd.RawInputStream(
                samplerate=16000,
                blocksize=4000,
                dtype="int16",
                channels=1,
                device=device_idx,
                callback=_audio_cb,
            ):
                last_wake_time = 0.0
                while not self._stop_event.is_set():
                    latest_cfg = config_manager.get_section("voice")
                    latest_phrases = self._build_grammar_phrases(latest_cfg)
                    if latest_phrases != current_phrases:
                        current_phrases = latest_phrases
                        rec = KaldiRecognizer(vosk_model, 16000, json.dumps(current_phrases + ["[unk]"]))
                        print(f"[vosk] Grammar actualizada en caliente: {current_phrases}", flush=True)

                    if self._ptt_active or config_manager.get_section("system").get("mic_muted"):
                        time.sleep(0.1)
                        while not audio_q.empty():
                            audio_q.get_nowait()
                        continue

                    try:
                        data = audio_q.get(timeout=0.2)
                    except queue.Empty:
                        continue

                    debug_log = bool(latest_cfg.get("wake_debug_log", False)) or self._test_mode_active

                    # Escucha libre paralela SOLO durante "Probar 3 veces" para capturar alias fonéticos
                    if self._test_mode_active:
                        if free_rec.AcceptWaveform(data):
                            free_text = normalize_spanish(json.loads(free_rec.Result()).get("text", ""))
                            if free_text:
                                print(f"[vosk-free] Result: '{free_text}'", flush=True)
                                self._test_last_heard = free_text
                                if free_text not in self._test_heard_history:
                                    self._test_heard_history.append(free_text)
                                self._emit_event(
                                    "listening",
                                    {
                                        "wake_test": {
                                            "active": True,
                                            "hits": self._test_hits,
                                            "target": self._test_target,
                                            "last_heard": self._test_last_heard,
                                            "heard_history": list(self._test_heard_history[-5:]),
                                        }
                                    },
                                )
                        else:
                            free_partial = normalize_spanish(json.loads(free_rec.PartialResult()).get("partial", ""))
                            if free_partial and free_partial != self._test_last_heard:
                                print(f"[vosk-free] Partial: '{free_partial}'", flush=True)
                                self._test_last_heard = free_partial

                    detected_phrase: str | None = None
                    if rec.AcceptWaveform(data):
                        res_text = normalize_spanish(json.loads(rec.Result()).get("text", ""))
                        if debug_log and res_text:
                            print(f"[vosk-grammar] Result: '{res_text}' (objetivo={current_phrases})", flush=True)
                        for p in current_phrases:
                            if p and p in res_text:
                                detected_phrase = p
                                break
                    else:
                        partial = normalize_spanish(json.loads(rec.PartialResult()).get("partial", ""))
                        if debug_log and partial:
                            print(f"[vosk-grammar] Partial: '{partial}' (objetivo={current_phrases})", flush=True)
                        for p in current_phrases:
                            if p and p in partial:
                                detected_phrase = p
                                break

                    if detected_phrase and (time.monotonic() - last_wake_time) > 1.8:
                        last_wake_time = time.monotonic()
                        rec.Reset()
                        free_rec.Reset()

                        if self._test_mode_active:
                            self.play_beep(980, 90)
                            self._test_hits += 1
                            done = self._test_hits >= self._test_target
                            if done:
                                self._test_mode_active = False
                            self._emit_event(
                                "listening",
                                {
                                    "wake_test": {
                                        "active": not done,
                                        "hits": self._test_hits,
                                        "target": self._test_target,
                                        "completed": done,
                                        "matched": detected_phrase,
                                        "last_heard": self._test_last_heard or detected_phrase,
                                        "heard_history": list(self._test_heard_history[-5:]),
                                    }
                                },
                            )
                            continue

                        self._capture_and_process_command(audio_q, source="wake")
                        rec.Reset()
                        self._set_state("listening", emit=False)
        except Exception as exc:
            logger.exception("Error en el motor de voz")
            self._set_state("error", {"response": f"Error en el motor de voz: {exc}", "terminal": True})
        finally:
            self._running = False

    def _capture_and_process_command(
        self,
        audio_q: "queue.Queue[bytes]",
        source: str = "wake",
        manual_stop: threading.Event | None = None,
    ) -> dict[str, Any]:
        """Pipeline UNIFICADO para wake word y Pulsar para hablar:
        ducking -> captura con calibración/silencio -> RESTAURAR VOLUMEN ANTES DEL TTS -> transcripción -> router -> TTS -> reanudar SMTC.
        """
        if not self._capture_busy.acquire(blocking=False):
            return {"ok": False, "error": "Ya hay una captura de voz en curso."}

        voice_cfg = config_manager.get_section("voice")
        ducked_sessions: list[tuple[int, float]] = []
        orig_master_vol: int | None = None
        vol_restored = False
        paused_smtc = False

        def _restore_volume_once() -> bool:
            nonlocal vol_restored
            if vol_restored:
                return True
            vol_restored = True
            if ducked_sessions and hasattr(os_adapter, "restore_ducked_audio_sessions"):
                try:
                    os_adapter.restore_ducked_audio_sessions(ducked_sessions)
                except Exception:
                    pass
            if orig_master_vol is not None:
                try:
                    os_adapter.set_volume(orig_master_vol)
                except Exception:
                    pass
            return True

        try:
            if source == "wake":
                self._set_state("wake_detected")
            self.play_beep(880, 100)

            # Ducking: preferir bajar solo otras sesiones de audio (excluyendo Sitges Home);
            # si no hay sesiones activas detectadas, aplicar ducking al volumen maestro (que se restaurará ANTES del TTS).
            if voice_cfg.get("ducking_enabled", True):
                if hasattr(os_adapter, "duck_other_audio_sessions"):
                    ducked_sessions = os_adapter.duck_other_audio_sessions(0.25)
                if not ducked_sessions:
                    try:
                        vol = os_adapter.get_volume()
                        cur_vol = int(vol.get("level", 50))
                        if cur_vol > 25:
                            orig_master_vol = cur_vol
                            os_adapter.set_volume(20)
                    except Exception:
                        orig_master_vol = None

            if voice_cfg.get("pause_media_on_wake", True):
                try:
                    sess = os_adapter.get_media_session()
                    if sess.get("active") and sess.get("status") == "Playing":
                        res = os_adapter.send_media_key("pause")
                        paused_smtc = bool(res.get("ok"))
                except Exception:
                    pass

            # Limpiar buffer residual previo al beep
            while not audio_q.empty():
                audio_q.get_nowait()

            self._set_state("recording", {"source": source})
            pcm, rec_metrics = self._record_command_unified(
                audio_q,
                manual_stop=manual_stop,
                silence_duration_s=1.3,
                max_recording_s=10.0,
                no_speech_timeout_s=5.0,
            )

            # RESTAURAR VOLUMEN MAESTRO ANTES DE TRANSCRIBIR / REPRODUCIR TTS
            # (las otras sesiones ducked se restauran recién después del TTS para que no pisen la respuesta)
            if orig_master_vol is not None:
                try:
                    os_adapter.set_volume(orig_master_vol)
                    orig_master_vol = None
                except Exception:
                    pass
            volume_restored_before_tts = True

            if not pcm:
                self._set_state(self._passive_state())
                print(
                    f"[voice-perf] source={source} | stop={rec_metrics['stop_reason']} | "
                    f"record_s={rec_metrics['record_s']} | noise_rms={rec_metrics['noise_rms']} | "
                    f"threshold={rec_metrics['threshold']} (sin voz detectada)",
                    flush=True,
                )
                return {"ok": True, "transcript": "", "stop_reason": rec_metrics["stop_reason"]}

            self._set_state("transcribing", {"source": source})
            transcript, transcribe_ms = self.transcribe_pcm16(pcm)

            print(
                f"[voice-perf] source={source} | record_s={rec_metrics['record_s']} | "
                f"transcribe_ms={transcribe_ms} | model_size={voice_cfg.get('whisper_size', 'base')} | "
                f"compute_type=int8 | volume_restored_before_tts={volume_restored_before_tts} | "
                f"silence_ms={rec_metrics['silence_ms']} | noise_rms={rec_metrics['noise_rms']} | "
                f"threshold={rec_metrics['threshold']} | transcript={transcript!r}",
                flush=True,
            )

            if not transcript:
                self._set_state(self._passive_state())
                return {"ok": True, "transcript": ""}

            self._set_state("thinking", {"transcript": transcript})
            result = self._command_handler(transcript) if self._command_handler else {}
            spoken = result.get("spoken_response") or result.get("response") or ""

            if result.get("requires_confirmation"):
                self._set_state(
                    "confirm_pending",
                    {
                        "transcript": transcript,
                        "response": spoken,
                        "requires_confirmation": True,
                        "confirmation_action": result.get("confirmation_action"),
                    },
                )
                if spoken:
                    asyncio.run(self.speak_async(spoken, emit_overlay=False))
            elif not result.get("ok"):
                self._set_state(
                    "error",
                    {
                        "transcript": transcript,
                        "response": spoken or "No se pudo completar la orden.",
                        "terminal": True,
                    },
                )
                if spoken:
                    asyncio.run(self.speak_async(spoken, emit_overlay=False))
            else:
                if spoken:
                    asyncio.run(self.speak_async(spoken, emit_overlay=True, transcript=transcript))
                self._set_state(
                    "response",
                    {
                        "transcript": transcript,
                        "response": spoken or "Listo.",
                        "terminal": True,
                    },
                )

            return {"ok": True, "transcript": transcript, "result": result}
        except Exception as exc:
            logger.exception("Error en pipeline de voz (%s)", source)
            self._set_state("error", {"response": f"Error de voz: {exc}", "terminal": True})
            return {"ok": False, "error": str(exc)}
        finally:
            _restore_volume_once()
            # Reanudar SMTC recién DESPUÉS de terminar de hablar (y solo si Sitges Home lo pausó)
            if paused_smtc:
                try:
                    os_adapter.send_media_key("play")
                except Exception:
                    pass
            if self._state not in ("confirm_pending",):
                self._set_state(self._passive_state(), emit=False)
            self._capture_busy.release()

    # --- Push-to-talk desde UI PC (usa el mismo pipeline unificado con corte automático + paro manual) ---
    def push_to_talk_start(self) -> dict[str, Any]:
        if self._ptt_active:
            return {"ok": True, "recording": True}

        self._ptt_active = True
        self._ptt_manual_stop.clear()

        def _ptt_worker() -> None:
            import sounddevice as sd

            ptt_q: queue.Queue[bytes] = queue.Queue()
            device_idx = config_manager.get_section("voice").get("mic_device_index")

            def _cb(indata, _frames, _t, _status):
                ptt_q.put(bytes(indata))

            try:
                with sd.RawInputStream(
                    samplerate=16000,
                    blocksize=1600,
                    dtype="int16",
                    channels=1,
                    device=device_idx,
                    callback=_cb,
                ):
                    self._capture_and_process_command(
                        ptt_q,
                        source="push_to_talk",
                        manual_stop=self._ptt_manual_stop,
                    )
            except Exception as exc:
                logger.exception("Error abriendo micrófono para Pulsar para hablar")
                self._set_state("error", {"response": f"Error abriendo micrófono: {exc}", "terminal": True})
            finally:
                self._ptt_active = False

        self._ptt_thread = threading.Thread(target=_ptt_worker, daemon=True)
        self._ptt_thread.start()
        return {"ok": True, "recording": True}

    def push_to_talk_stop(self) -> dict[str, Any]:
        if not self._ptt_active:
            return {"ok": True, "stopped": True}
        self._ptt_manual_stop.set()
        return {"ok": True, "stopped": True}


voice_engine = VoiceEngine()
