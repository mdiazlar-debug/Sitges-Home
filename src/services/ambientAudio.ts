/**
 * Motor local de audio para Sonidos Ambiente (100% offline con Web Audio API)
 * y Radios en vivo (<audio> HTML5).
 *
 * Se sincroniza con `radio_state` del backend para:
 * - Reproducir / detener desde escritorio, voz (Capa 1) o /remote.
 * - Aplicar fade-out progresivo del temporizador y atenuación (ducking)
 *   suave mientras Sitges Home habla por TTS.
 */

import type { RadioPlaybackState } from "../types/api";

class AmbientAudioEngine {
  private ctx: AudioContext | null = null;
  private masterGain: GainNode | null = null;
  private activeNodes: AudioNode[] = [];
  private activeSources: AudioBufferSourceNode[] = [];
  private activeLfo: OscillatorNode | null = null;
  private sparkTimer: number | null = null;

  private audioEl: HTMLAudioElement | null = null;
  private hlsInstance: { destroy: () => void } | null = null;
  private reconnectTimer: number | null = null;
  private reconnectAttempts = 0;

  private currentType: "ambient" | "radio" | null = null;
  private currentId: string | null = null;
  private currentUrl: string | null = null;
  private currentIsHls = false;
  private lastVolume = 0.55;
  private lastError: string | null = null;

  public getLastError(): string | null {
    return this.lastError;
  }

  private ensureContext(): AudioContext {
    if (!this.ctx) {
      const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      this.ctx = new AudioCtx();
      this.masterGain = this.ctx.createGain();
      this.masterGain.gain.value = 0;
      this.masterGain.connect(this.ctx.destination);
    }
    if (this.ctx.state === "suspended") {
      this.ctx.resume().catch(() => {});
    }
    return this.ctx;
  }

  private stopAmbientNodes(): void {
    if (this.sparkTimer !== null) {
      window.clearTimeout(this.sparkTimer);
      this.sparkTimer = null;
    }
    for (const src of this.activeSources) {
      try {
        src.stop();
      } catch {
        /* ignore */
      }
    }
    try {
      this.activeLfo?.stop();
    } catch {
      /* ignore */
    }
    for (const node of this.activeNodes) {
      try {
        node.disconnect();
      } catch {
        /* ignore */
      }
    }
    this.activeSources = [];
    this.activeLfo = null;
    this.activeNodes = [];
  }

  private clearReconnect(): void {
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.reconnectAttempts = 0;
  }

  private destroyHls(): void {
    if (this.hlsInstance) {
      try {
        this.hlsInstance.destroy();
      } catch {
        /* ignore */
      }
      this.hlsInstance = null;
    }
  }

  private stopRadioElement(): void {
    this.clearReconnect();
    this.destroyHls();
    if (this.audioEl) {
      try {
        this.audioEl.pause();
        this.audioEl.removeAttribute("src");
        this.audioEl.load();
      } catch {
        /* ignore */
      }
    }
  }

  public stop(): void {
    this.stopAmbientNodes();
    this.stopRadioElement();
    this.currentType = null;
    this.currentId = null;
    this.currentUrl = null;
    this.lastError = null;
  }

  private createNoiseBuffer(ctx: AudioContext, kind: "white" | "pink" | "brown"): AudioBuffer {
    const durationSec = 4;
    const length = ctx.sampleRate * durationSec;
    const buffer = ctx.createBuffer(2, length, ctx.sampleRate);

    for (let ch = 0; ch < 2; ch++) {
      const data = buffer.getChannelData(ch);
      if (kind === "white") {
        for (let i = 0; i < length; i++) {
          data[i] = (Math.random() * 2 - 1) * 0.35;
        }
      } else if (kind === "pink") {
        let b0 = 0, b1 = 0, b2 = 0, b3 = 0, b4 = 0, b5 = 0, b6 = 0;
        for (let i = 0; i < length; i++) {
          const white = Math.random() * 2 - 1;
          b0 = 0.99886 * b0 + white * 0.0555179;
          b1 = 0.99332 * b1 + white * 0.0750759;
          b2 = 0.96900 * b2 + white * 0.1538520;
          b3 = 0.86650 * b3 + white * 0.3104856;
          b4 = 0.55000 * b4 + white * 0.5329522;
          b5 = -0.7616 * b5 - white * 0.0168980;
          data[i] = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + white * 0.5362) * 0.065;
          b6 = white * 0.115926;
        }
      } else {
        let lastOut = 0.0;
        for (let i = 0; i < length; i++) {
          const white = Math.random() * 2 - 1;
          data[i] = (lastOut + 0.02 * white) / 1.02;
          lastOut = data[i];
          data[i] *= 1.8;
        }
      }
    }
    return buffer;
  }

  private startAmbient(ambientId: string, volume: number): void {
    this.stopRadioElement();
    this.stopAmbientNodes();

    const ctx = this.ensureContext();
    const master = this.masterGain!;

    const src = ctx.createBufferSource();
    src.loop = true;

    if (ambientId === "white") {
      src.buffer = this.createNoiseBuffer(ctx, "white");
      const lp = ctx.createBiquadFilter();
      lp.type = "lowpass";
      lp.frequency.value = 7500;
      src.connect(lp);
      lp.connect(master);
      this.activeNodes = [src, lp];
    } else if (ambientId === "pink") {
      src.buffer = this.createNoiseBuffer(ctx, "pink");
      src.connect(master);
      this.activeNodes = [src];
    } else if (ambientId === "brown") {
      src.buffer = this.createNoiseBuffer(ctx, "brown");
      const lp = ctx.createBiquadFilter();
      lp.type = "lowpass";
      lp.frequency.value = 600;
      src.connect(lp);
      lp.connect(master);
      this.activeNodes = [src, lp];
    } else if (ambientId === "rain") {
      src.buffer = this.createNoiseBuffer(ctx, "pink");
      const bp = ctx.createBiquadFilter();
      bp.type = "bandpass";
      bp.frequency.value = 1050;
      bp.Q.value = 0.55;

      const modGain = ctx.createGain();
      modGain.gain.value = 0.85;

      const lfo = ctx.createOscillator();
      lfo.type = "sine";
      lfo.frequency.value = 0.14;
      const lfoDepth = ctx.createGain();
      lfoDepth.gain.value = 0.12;

      lfo.connect(lfoDepth);
      lfoDepth.connect(modGain.gain);
      src.connect(bp);
      bp.connect(modGain);
      modGain.connect(master);
      lfo.start();
      this.activeLfo = lfo;
      this.activeNodes = [src, bp, modGain, lfo, lfoDepth];
    } else if (ambientId === "fireplace") {
      // 1. Base cálida de brasas: ruido marrón con lowpass ~190 Hz modulado suavemente
      src.buffer = this.createNoiseBuffer(ctx, "brown");
      const rumbleLp = ctx.createBiquadFilter();
      rumbleLp.type = "lowpass";
      rumbleLp.frequency.value = 195;
      rumbleLp.Q.value = 0.7;

      const rumbleLfo = ctx.createOscillator();
      rumbleLfo.type = "sine";
      rumbleLfo.frequency.value = 0.19;
      const rumbleLfoDepth = ctx.createGain();
      rumbleLfoDepth.gain.value = 40;
      rumbleLfo.connect(rumbleLfoDepth);
      rumbleLfoDepth.connect(rumbleLp.frequency);

      const rumbleGain = ctx.createGain();
      rumbleGain.gain.value = 0.72;

      src.connect(rumbleLp);
      rumbleLp.connect(rumbleGain);
      rumbleGain.connect(master);

      // 2. Crepiteo constante: micro-pulsos cortos aleatorios filtrados en medios/agudos
      const crackleBuf = this.createCrackleBuffer(ctx);
      const crackleSrc = ctx.createBufferSource();
      crackleSrc.loop = true;
      crackleSrc.buffer = crackleBuf;

      const crackleBp = ctx.createBiquadFilter();
      crackleBp.type = "bandpass";
      crackleBp.frequency.value = 2700;
      crackleBp.Q.value = 1.3;

      const crackleGain = ctx.createGain();
      crackleGain.gain.value = 0.55;

      crackleSrc.connect(crackleBp);
      crackleBp.connect(crackleGain);
      crackleGain.connect(master);

      rumbleLfo.start();
      crackleSrc.start();

      this.activeLfo = rumbleLfo;
      this.activeSources = [src, crackleSrc];
      this.activeNodes = [
        src,
        rumbleLp,
        rumbleLfo,
        rumbleLfoDepth,
        rumbleGain,
        crackleSrc,
        crackleBp,
        crackleGain,
      ];

      // 3. Chispazos ocasionales: estallidos breves y secos con decaimiento exponencial
      this.scheduleFireplaceSpark(ctx, master);
    } else {
      // wind
      src.buffer = this.createNoiseBuffer(ctx, "pink");
      const bp = ctx.createBiquadFilter();
      bp.type = "bandpass";
      bp.frequency.value = 340;
      bp.Q.value = 1.6;

      const lfo = ctx.createOscillator();
      lfo.type = "sine";
      lfo.frequency.value = 0.085;
      const lfoDepth = ctx.createGain();
      lfoDepth.gain.value = 150;

      lfo.connect(lfoDepth);
      lfoDepth.connect(bp.frequency);
      src.connect(bp);
      bp.connect(master);
      lfo.start();
      this.activeLfo = lfo;
      this.activeNodes = [src, bp, lfo, lfoDepth];
    }

    master.gain.setTargetAtTime(Math.max(0, Math.min(1, volume)), ctx.currentTime, 0.12);
    src.start();
    if (!this.activeSources.includes(src)) {
      this.activeSources.push(src);
    }
    this.currentType = "ambient";
    this.currentId = ambientId;
    this.currentUrl = null;
    this.lastError = null;
  }

  private createCrackleBuffer(ctx: AudioContext): AudioBuffer {
    const durationSec = 5;
    const length = ctx.sampleRate * durationSec;
    const buffer = ctx.createBuffer(2, length, ctx.sampleRate);
    for (let ch = 0; ch < 2; ch++) {
      const data = buffer.getChannelData(ch);
      let i = 0;
      while (i < length) {
        // Espaciado aleatorio entre micro-crepiteos (~25 a 160 ms)
        const gap = Math.floor(ctx.sampleRate * (0.025 + Math.random() * 0.135));
        i += gap;
        if (i >= length) break;
        const burstLen = Math.floor(ctx.sampleRate * (0.0005 + Math.random() * 0.0022));
        const amp = 0.2 + Math.random() * 0.55;
        for (let j = 0; j < burstLen && i + j < length; j++) {
          const env = Math.exp((-j / Math.max(1, burstLen)) * 4.5);
          data[i + j] = (Math.random() * 2 - 1) * amp * env;
        }
        i += burstLen;
      }
    }
    return buffer;
  }

  private scheduleFireplaceSpark(ctx: AudioContext, master: GainNode): void {
    const delayMs = 350 + Math.random() * 1450;
    this.sparkTimer = window.setTimeout(() => {
      if (this.currentType !== "ambient" || this.currentId !== "fireplace" || !this.ctx) {
        return;
      }
      try {
        const sparkLen = Math.floor(ctx.sampleRate * (0.012 + Math.random() * 0.022));
        const buf = ctx.createBuffer(1, sparkLen, ctx.sampleRate);
        const ch = buf.getChannelData(0);
        for (let i = 0; i < sparkLen; i++) {
          const decay = Math.exp((-i / sparkLen) * 7.5);
          ch[i] = (Math.random() * 2 - 1) * decay;
        }
        const popSrc = ctx.createBufferSource();
        popSrc.buffer = buf;

        const bp = ctx.createBiquadFilter();
        bp.type = "bandpass";
        bp.frequency.value = 1700 + Math.random() * 2600;
        bp.Q.value = 2.0;

        const g = ctx.createGain();
        g.gain.value = 0.28 + Math.random() * 0.32;

        popSrc.connect(bp);
        bp.connect(g);
        g.connect(master);
        popSrc.onended = () => {
          try {
            popSrc.disconnect();
            bp.disconnect();
            g.disconnect();
          } catch {
            /* ignore */
          }
        };
        popSrc.start();
      } catch {
        /* ignore */
      }
      this.scheduleFireplaceSpark(ctx, master);
    }, delayMs);
  }

  private scheduleReconnect(): void {
    if (this.currentType !== "radio" || !this.currentUrl || !this.currentId) return;
    if (this.reconnectAttempts >= 3 || this.reconnectTimer !== null) return;
    this.reconnectAttempts += 1;
    const delayMs = this.reconnectAttempts === 1 ? 1500 : this.reconnectAttempts === 2 ? 3000 : 5000;
    const targetId = this.currentId;
    const targetUrl = this.currentUrl;
    const targetHls = this.currentIsHls;
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null;
      if (this.currentType === "radio" && this.currentId === targetId && this.currentUrl === targetUrl) {
        this.attachAndPlayRadio(targetUrl, targetHls, this.lastVolume);
      }
    }, delayMs);
  }

  private attachAndPlayRadio(url: string, isHls: boolean, volume: number): void {
    if (!this.audioEl) {
      this.audioEl = new Audio();
      this.audioEl.preload = "none";
      this.audioEl.onerror = () => {
        this.lastError = "No se pudo reproducir el stream de radio.";
        this.scheduleReconnect();
      };
      this.audioEl.onended = () => {
        this.scheduleReconnect();
      };
      this.audioEl.onplaying = () => {
        this.lastError = null;
        this.reconnectAttempts = 0;
      };
    }

    this.destroyHls();
    const el = this.audioEl;
    el.volume = Math.max(0, Math.min(1, volume));
    const wantsHls = isHls || url.toLowerCase().includes(".m3u8");
    const nativeHls = wantsHls && Boolean(el.canPlayType("application/vnd.apple.mpegurl"));

    if (wantsHls && !nativeHls) {
      void import("hls.js")
        .then(({ default: Hls }) => {
          if (this.currentType !== "radio" || this.currentUrl !== url) return;
          if (Hls.isSupported()) {
            const hls = new Hls({ enableWorker: true, lowLatencyMode: false });
            this.hlsInstance = hls;
            hls.loadSource(url);
            hls.attachMedia(el);
            hls.on(Hls.Events.MANIFEST_PARSED, () => {
              el.play().catch((err) => {
                this.lastError = err?.message || "Error iniciando stream HLS.";
              });
            });
            hls.on(Hls.Events.ERROR, (_evt, data) => {
              if (data.fatal) {
                this.lastError = "Stream HLS interrumpido.";
                this.scheduleReconnect();
              }
            });
          } else {
            el.src = url;
            el.play().catch(() => {});
          }
        })
        .catch(() => {
          el.src = url;
          el.play().catch(() => {});
        });
      return;
    }

    el.src = url;
    el.play().catch((err) => {
      this.lastError = err?.message || "El navegador bloqueó o falló la reproducción del stream.";
    });
  }

  private startRadio(stationId: string, url: string, volume: number, isHls = false): void {
    this.stopAmbientNodes();
    this.clearReconnect();
    this.lastError = null;
    this.currentType = "radio";
    this.currentId = stationId;
    this.currentUrl = url;
    this.currentIsHls = isHls;
    this.lastVolume = volume;
    this.attachAndPlayRadio(url, isHls, volume);
  }

  public syncFromServerState(state: RadioPlaybackState | null | undefined): void {
    if (!state || !state.playing) {
      if (this.currentType !== null) {
        this.stop();
      }
      return;
    }

    const vol = Math.max(0, Math.min(1, Number(state.effective_volume ?? state.volume ?? 0.55)));
    this.lastVolume = vol;

    if (state.source_type === "ambient" && state.source_id) {
      if (this.currentType !== "ambient" || this.currentId !== state.source_id) {
        this.startAmbient(state.source_id, vol);
      } else if (this.ctx && this.masterGain) {
        this.masterGain.gain.setTargetAtTime(vol, this.ctx.currentTime, 0.15);
      }
    } else if (state.source_type === "radio" && state.source_id && state.url) {
      if (
        this.currentType !== "radio" ||
        this.currentId !== state.source_id ||
        this.currentUrl !== state.url
      ) {
        this.startRadio(state.source_id, state.url, vol, Boolean(state.is_hls));
      } else if (this.audioEl) {
        this.audioEl.volume = vol;
      }
    }
  }
}

export const ambientAudioEngine = new AmbientAudioEngine();
