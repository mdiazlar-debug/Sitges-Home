import { useCallback, useEffect, useState } from "react";
import {
  Bot,
  CheckCircle2,
  Download,
  ExternalLink,
  KeyRound,
  MessageSquareText,
  Mic,
  Play,
  Plus,
  Radio,
  RefreshCw,
  Send,
  ShieldCheck,
  Sparkles,
  Square,
  Trash2,
  Volume2,
  X,
} from "lucide-react";
import { api } from "../services/api";
import type {
  AIProviderInfo,
  AIProvidersResponse,
  MicrophoneInfo,
  RouterTestResult,
  TtsVoicesResponse,
  VoiceModelInfo,
  VoiceStatus,
  WakeWordValidation,
} from "../types/api";

interface VoiceAiPageProps {
  voiceStatus: VoiceStatus | null;
  modelProgress: Record<string, { status: string; progress: number; error?: string | null }>;
  onRefreshGlobal: () => Promise<void>;
  onNotice: (message: string) => void;
}

type VoiceTab = "wake" | "tts" | "providers" | "commands";

const TABS: Array<{ id: VoiceTab; label: string; icon: typeof Mic }> = [
  { id: "wake", label: "Wake Word y Micrófono", icon: Mic },
  { id: "tts", label: "Voz (TTS) y Respuesta", icon: Volume2 },
  { id: "providers", label: "Proveedores de IA", icon: Bot },
  { id: "commands", label: "Comandos y Pruebas", icon: MessageSquareText },
];

export function VoiceAiPage({
  voiceStatus,
  modelProgress,
  onRefreshGlobal,
  onNotice,
}: VoiceAiPageProps) {
  const [tab, setTab] = useState<VoiceTab>("wake");
  const [models, setModels] = useState<VoiceModelInfo[]>([]);
  const [modelsDir, setModelsDir] = useState("");
  const [mics, setMics] = useState<MicrophoneInfo[]>([]);
  const [wakeInput, setWakeInput] = useState(voiceStatus?.wake_word || "sitges");
  const [validation, setValidation] = useState<WakeWordValidation | null>(null);
  const [newWakeAlias, setNewWakeAlias] = useState("");
  const [pttActive, setPttActive] = useState(false);

  const [ttsInfo, setTtsInfo] = useState<TtsVoicesResponse | null>(null);
  const [ttsTesting, setTtsTesting] = useState(false);

  const [aiData, setAiData] = useState<AIProvidersResponse | null>(null);
  const [keyDrafts, setKeyDrafts] = useState<Record<string, string>>({});
  const [aliasDrafts, setAliasDrafts] = useState<Record<string, string>>({});
  const [testingProvider, setTestingProvider] = useState<string | null>(null);

  const [reference, setReference] = useState<
    Array<{ category: string; examples: string[]; action: string }>
  >([]);
  const [newPrefix, setNewPrefix] = useState("");
  const [testPhrase, setTestPhrase] = useState("subí el volumen");
  const [testSimulate, setTestSimulate] = useState(true);
  const [routerResult, setRouterResult] = useState<RouterTestResult | null>(null);
  const [runningRouterTest, setRunningRouterTest] = useState(false);

  const loadAll = useCallback(async () => {
    try {
      const [mRes, micRes, ttsRes, aiRes, refRes] = await Promise.all([
        api.listVoiceModels(),
        api.listMicrophones(),
        api.getTtsVoices(),
        api.listAiProviders(),
        api.getRouterReference(),
      ]);
      setModels(mRes.models);
      setModelsDir(mRes.models_dir);
      setMics(micRes.microphones);
      setTtsInfo(ttsRes);
      setAiData(aiRes);
      setReference(refRes.commands);
    } catch {
      // Silenciar si el backend aún está reconectando
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (voiceStatus?.wake_word) {
      setWakeInput(voiceStatus.wake_word);
    }
  }, [voiceStatus?.wake_word]);

  // Refrescar lista de modelos cuando termina alguna descarga
  useEffect(() => {
    const anyInstalled = Object.values(modelProgress).some((p) => p.status === "installed");
    if (anyInstalled) {
      loadAll();
      onRefreshGlobal();
    }
  }, [modelProgress, loadAll, onRefreshGlobal]);

  useEffect(() => {
    if (voiceStatus?.state !== "recording") {
      setPttActive(false);
    }
  }, [voiceStatus?.state]);

  const handleValidateWake = async (phrase: string) => {
    setWakeInput(phrase);
    try {
      const res = await api.validateWakeWord(phrase);
      setValidation(res);
    } catch {
      // ignore
    }
  };

  const handleSaveWakeWord = async (phraseOverride?: string) => {
    const next = (phraseOverride ?? wakeInput).trim();
    if (!next) return;
    setWakeInput(next);
    const val = await api.validateWakeWord(next);
    setValidation(val);
    await api.updateVoiceConfig({ wake_word: next });
    await onRefreshGlobal();
    onNotice(`Palabra de activación actualizada a "${next}".`);
  };

  const handleAddWakeAlias = async (aliasText: string) => {
    const clean = aliasText.trim().toLowerCase();
    if (!clean) return;
    const current = voiceStatus?.config?.wake_word_aliases ?? [];
    if (current.includes(clean)) {
      onNotice(`El alias "${clean}" ya estaba guardado.`);
      return;
    }
    await api.updateVoiceConfig({ wake_word_aliases: [...current, clean] });
    setNewWakeAlias("");
    await onRefreshGlobal();
    onNotice(`Alias fonético "${clean}" guardado en la grammar de Vosk.`);
  };

  const handleRemoveWakeAlias = async (aliasText: string) => {
    const current = voiceStatus?.config?.wake_word_aliases ?? [];
    await api.updateVoiceConfig({
      wake_word_aliases: current.filter((a) => a !== aliasText),
    });
    await onRefreshGlobal();
  };

  const handleToggleListening = async () => {
    if (voiceStatus?.running) {
      await api.stopVoice();
      onNotice("Escucha continua detenida.");
    } else {
      const res = await api.startVoice();
      if (!res.ok) {
        onNotice(res.error || "Descargá primero el modelo Vosk español.");
      } else {
        onNotice("Escucha continua activada.");
      }
    }
    await onRefreshGlobal();
  };

  const handlePttToggle = async () => {
    if (!pttActive) {
      try {
        await api.pttStart();
        setPttActive(true);
      } catch (err) {
        onNotice(err instanceof Error ? err.message : "Error abriendo micrófono.");
      }
    } else {
      setPttActive(false);
      await api.pttStop();
    }
  };

  const handleTestTts = async () => {
    if (!ttsInfo) return;
    setTtsTesting(true);
    try {
      const res = await api.testTts({
        preset: ttsInfo.current_preset,
        rate: ttsInfo.current_rate,
      });
      if (!res.ok) {
        onNotice(res.error || "No se pudo reproducir la voz de prueba.");
      }
    } finally {
      setTtsTesting(false);
    }
  };

  const handleSaveKey = async (provider: AIProviderInfo) => {
    const val = (keyDrafts[provider.id] || "").trim();
    if (!val) return;
    await api.setAiProviderKey(provider.id, val);
    setKeyDrafts((prev) => ({ ...prev, [provider.id]: "" }));
    await loadAll();
    onNotice(`API Key de ${provider.name} guardada en Windows Credential Manager.`);
  };

  const handleTestProvider = async (providerId: string) => {
    setTestingProvider(providerId);
    try {
      const res = await api.testAiProvider(providerId);
      if (res.ok) {
        onNotice(`Conexión OK (${res.latency_ms ?? 0} ms): "${res.text}"`);
      } else {
        onNotice(res.error || "Falló la prueba de conexión.");
      }
    } finally {
      setTestingProvider(null);
    }
  };

  const handleAddAlias = async (provider: AIProviderInfo) => {
    const draft = (aliasDrafts[provider.id] || "").trim().toLowerCase();
    if (!draft || provider.aliases.includes(draft)) return;
    await api.updateAiProvider(provider.id, { aliases: [...provider.aliases, draft] });
    setAliasDrafts((prev) => ({ ...prev, [provider.id]: "" }));
    await loadAll();
  };

  const handleRemoveAlias = async (provider: AIProviderInfo, alias: string) => {
    await api.updateAiProvider(provider.id, {
      aliases: provider.aliases.filter((a) => a !== alias),
    });
    await loadAll();
  };

  const handleAddPrefix = async () => {
    if (!aiData || !newPrefix.trim()) return;
    const next = [...aiData.explicit_prefixes, newPrefix.trim()];
    await api.setAiPrefixes(next);
    setNewPrefix("");
    await loadAll();
  };

  const handleRemovePrefix = async (prefix: string) => {
    if (!aiData) return;
    const next = aiData.explicit_prefixes.filter((p) => p !== prefix);
    await api.setAiPrefixes(next);
    await loadAll();
  };

  const handleRunRouterTest = async () => {
    if (!testPhrase.trim()) return;
    setRunningRouterTest(true);
    try {
      const res = await api.testRouter(testPhrase.trim(), testSimulate);
      setRouterResult(res);
    } finally {
      setRunningRouterTest(false);
    }
  };

  const cfg = voiceStatus?.config;

  return (
    <div className="mx-auto max-w-6xl space-y-5 pb-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-text-primary">Voz e Inteligencias Artificiales</h1>
          <p className="mt-1 text-sm text-text-secondary">
            Wake word editable en caliente, modelos locales, síntesis de voz y conectores BYOK.
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={handlePttToggle}
            className={`flex items-center gap-2 rounded-xl px-4 py-2.5 text-xs font-semibold transition ${
              pttActive
                ? "bg-rose-500 text-white animate-pulse"
                : "border border-border bg-surface text-text-primary hover:border-accent/60"
            }`}
          >
            <Radio className="h-4 w-4" />
            <span>{pttActive ? "Detener y enviar" : "Pulsar para hablar"}</span>
          </button>

          <button
            type="button"
            onClick={handleToggleListening}
            className={`flex items-center gap-2 rounded-xl px-4 py-2.5 text-xs font-semibold transition ${
              voiceStatus?.running
                ? "bg-active text-slate-950 hover:bg-emerald-400"
                : "bg-accent text-slate-950 hover:bg-accent-hover"
            }`}
          >
            {voiceStatus?.running ? <Square className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
            <span>{voiceStatus?.running ? "Detener escucha" : "Activar escucha"}</span>
          </button>
        </div>
      </div>

      {/* Sub-navegación de 4 pestañas */}
      <div className="flex flex-wrap gap-2 rounded-2xl border border-border bg-surface p-2">
        {TABS.map((t) => {
          const Icon = t.icon;
          const active = tab === t.id;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-medium transition ${
                active
                  ? "bg-accent/15 text-accent ring-1 ring-accent/30"
                  : "text-text-secondary hover:bg-canvas/70 hover:text-text-primary"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{t.label}</span>
            </button>
          );
        })}
      </div>

      {/* TAB 1: Wake Word y Micrófono */}
      {tab === "wake" && (
        <div className="space-y-5">
          {/* Wake Word + Semáforo + Presets + Prueba 3 veces */}
          <section className="rounded-2xl border border-border bg-surface p-6">
            <h2 className="text-lg font-semibold text-text-primary">
              Palabra de activación (Wake Word)
            </h2>
            <p className="mt-1 text-xs text-text-muted">
              Se actualiza en caliente (&lt;1 s) con Vosk sin reentrenar modelos.
            </p>

            <div className="mt-4 flex flex-wrap gap-3">
              <input
                type="text"
                value={wakeInput}
                onChange={(e) => handleValidateWake(e.target.value)}
                placeholder="Ej. che sitges"
                className="min-w-[240px] flex-1 rounded-xl border border-border bg-canvas px-4 py-2.5 text-sm text-text-primary outline-none focus:border-accent"
              />
              <button
                type="button"
                onClick={() => handleSaveWakeWord()}
                className="rounded-xl bg-accent px-5 py-2.5 text-sm font-semibold text-slate-950 hover:bg-accent-hover"
              >
                Aplicar ahora
              </button>
              <button
                type="button"
                onClick={async () => {
                  if (voiceStatus?.test_mode_active) {
                    await api.stopWakeTest();
                  } else {
                    await api.startWakeTest();
                  }
                  await onRefreshGlobal();
                }}
                className="rounded-xl border border-border bg-canvas px-4 py-2.5 text-sm font-medium text-text-secondary hover:border-accent/60 hover:text-text-primary"
              >
                {voiceStatus?.test_mode_active
                  ? `Probando (${voiceStatus.test_hits}/${voiceStatus.test_target}) · Detener`
                  : "Probar 3 veces"}
              </button>
            </div>

            {validation && (
              <div
                className={`mt-4 rounded-xl border p-4 text-xs ${
                  validation.status === "green"
                    ? "border-active/40 bg-active/10 text-emerald-200"
                    : validation.status === "yellow"
                      ? "border-amber-500/40 bg-amber-500/10 text-amber-200"
                      : "border-rose-500/40 bg-rose-500/10 text-rose-200"
                }`}
              >
                <div className="flex items-center gap-2 font-semibold">
                  <span
                    className={`h-2.5 w-2.5 rounded-full ${
                      validation.status === "green"
                        ? "bg-active"
                        : validation.status === "yellow"
                          ? "bg-amber-400"
                          : "bg-rose-400"
                    }`}
                  />
                  <span>{validation.message}</span>
                </div>
                <ul className="mt-2 list-disc space-y-1 pl-5 opacity-90">
                  {validation.details.map((d) => (
                    <li key={d}>{d}</li>
                  ))}
                </ul>

                {validation.suggestions.length > 0 && (
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <span className="font-medium text-text-primary">Presets sugeridos:</span>
                    {validation.suggestions.map((sug) => (
                      <button
                        key={sug}
                        type="button"
                        onClick={() => handleSaveWakeWord(sug)}
                        className="rounded-lg border border-border bg-surface px-3 py-1 text-xs font-semibold text-accent hover:border-accent"
                      >
                        {sug}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* Panel de calibración "Probar 3 veces" (escucha libre + alias fonéticos) */}
            <div className="mt-4 rounded-xl border border-border bg-canvas/60 p-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="font-semibold text-text-primary">
                    Calibración y alias fonéticos (no entrena el modelo)
                  </p>
                  <p className="mt-0.5 text-text-muted">
                    &ldquo;Probar 3 veces&rdquo; es solo una prueba de detección. Si decís un nombre propio que Vosk no conoce, podés guardar literalmente lo que escuchó como alias fonético.
                  </p>
                </div>
                <label className="flex cursor-pointer items-center gap-2 text-text-secondary">
                  <input
                    type="checkbox"
                    checked={Boolean(cfg?.wake_debug_log)}
                    onChange={async (e) => {
                      await api.updateVoiceConfig({ wake_debug_log: e.target.checked });
                      await onRefreshGlobal();
                    }}
                    className="h-3.5 w-3.5 accent-[#0EA5E9]"
                  />
                  <span>Log Vosk en consola</span>
                </label>
              </div>

              {voiceStatus?.test_mode_active && (
                <div className="mt-3 rounded-lg border border-accent/40 bg-accent/10 p-3">
                  <p className="font-semibold text-accent">
                    Decí tu palabra 3 veces ({voiceStatus.test_hits}/{voiceStatus.test_target})
                  </p>
                  <p className="mt-1 text-text-secondary">
                    Vosk escuchó en modo libre:{" "}
                    <strong className="text-text-primary">
                      {voiceStatus.test_last_heard || "esperando voz..."}
                    </strong>
                  </p>
                  {voiceStatus.test_last_heard && (
                    <button
                      type="button"
                      onClick={() => handleAddWakeAlias(voiceStatus.test_last_heard!)}
                      className="mt-2 rounded-lg bg-accent px-3 py-1 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
                    >
                      Guardar &ldquo;{voiceStatus.test_last_heard}&rdquo; como alias fonético
                    </button>
                  )}
                </div>
              )}

              {/* Chips de alias fonéticos guardados */}
              <div className="mt-3 flex flex-wrap items-center gap-1.5">
                <span className="text-text-muted">Alias fonéticos activos:</span>
                {(cfg?.wake_word_aliases ?? []).map((alias) => (
                  <span
                    key={alias}
                    className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-2.5 py-1 text-xs text-text-primary"
                  >
                    {alias}
                    <button
                      type="button"
                      onClick={() => handleRemoveWakeAlias(alias)}
                      className="text-text-muted hover:text-rose-400"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </span>
                ))}
                <div className="inline-flex items-center gap-1">
                  <input
                    type="text"
                    value={newWakeAlias}
                    onChange={(e) => setNewWakeAlias(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && handleAddWakeAlias(newWakeAlias)}
                    placeholder="+ alias fonético"
                    className="w-32 rounded-lg border border-border bg-surface px-2 py-1 text-xs text-text-primary"
                  />
                  <button
                    type="button"
                    onClick={() => handleAddWakeAlias(newWakeAlias)}
                    className="rounded-lg border border-border bg-surface p-1 text-accent hover:border-accent"
                  >
                    <Plus className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              <p className="mt-2.5 text-[11px] text-text-muted">
                Nota futura: para detectar nombres propios inventados sin depender de diccionario español, en una versión futura se podrá sumar <code>openWakeWord</code> con modelos <code>.onnx</code> personalizados.
              </p>
            </div>
          </section>

          {/* Micrófono y Ducking */}
          <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div className="rounded-2xl border border-border bg-surface p-5">
              <div className="flex items-center justify-between">
                <h3 className="text-base font-semibold text-text-primary">Micrófono de entrada</h3>
                <button
                  type="button"
                  onClick={loadAll}
                  className="rounded-lg border border-border bg-canvas p-1.5 text-text-muted hover:text-text-primary"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                </button>
              </div>
              <select
                value={cfg?.mic_device_index ?? ""}
                onChange={async (e) => {
                  const val = e.target.value === "" ? null : Number(e.target.value);
                  await api.updateVoiceConfig({ mic_device_index: val });
                  await onRefreshGlobal();
                }}
                className="mt-3 w-full rounded-xl border border-border bg-canvas px-3.5 py-2.5 text-sm text-text-primary outline-none focus:border-accent"
              >
                <option value="">Micrófono predeterminado de Windows</option>
                {mics.map((m) => (
                  <option key={m.index} value={m.index}>
                    {m.name} {m.is_default ? "(Predeterminado)" : ""}
                  </option>
                ))}
              </select>

              <div className="mt-4">
                <label className="mb-1.5 block text-xs font-medium text-text-secondary">
                  Tamaño de modelo Whisper (STT)
                </label>
                <select
                  value={cfg?.whisper_size ?? "base"}
                  onChange={async (e) => {
                    await api.updateVoiceConfig({
                      whisper_size: e.target.value as "tiny" | "base" | "small",
                    });
                    await onRefreshGlobal();
                  }}
                  className="w-full rounded-xl border border-border bg-canvas px-3.5 py-2.5 text-sm text-text-primary outline-none focus:border-accent"
                >
                  <option value="tiny">Tiny (~75 MB · ultrarrápido en notebooks CPU)</option>
                  <option value="base">Base (~145 MB · balanceado)</option>
                  <option value="small">Small (~480 MB · mayor precisión, más lento en CPU)</option>
                </select>
              </div>
            </div>

            <div className="space-y-3 rounded-2xl border border-border bg-surface p-5">
              <h3 className="text-base font-semibold text-text-primary">
                Audio ducking y Overlay TV
              </h3>
              <label className="flex cursor-pointer items-center justify-between rounded-xl border border-border bg-canvas/70 px-3.5 py-2.5 text-sm">
                <span className="text-text-secondary">Bajar volumen al detectar wake word</span>
                <input
                  type="checkbox"
                  checked={Boolean(cfg?.ducking_enabled ?? true)}
                  onChange={async (e) => {
                    await api.updateVoiceConfig({ ducking_enabled: e.target.checked });
                    await onRefreshGlobal();
                  }}
                  className="h-4 w-4 accent-[#0EA5E9]"
                />
              </label>
              <label className="flex cursor-pointer items-center justify-between rounded-xl border border-border bg-canvas/70 px-3.5 py-2.5 text-sm">
                <span className="text-text-secondary">Pausar reproducción (SMTC) al hablar</span>
                <input
                  type="checkbox"
                  checked={Boolean(cfg?.pause_media_on_wake ?? true)}
                  onChange={async (e) => {
                    await api.updateVoiceConfig({ pause_media_on_wake: e.target.checked });
                    await onRefreshGlobal();
                  }}
                  className="h-4 w-4 accent-[#0EA5E9]"
                />
              </label>
              <div className="flex items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-3.5 py-2.5 text-sm">
                <span className="text-text-secondary">Auto-ocultar overlay (segundos)</span>
                <input
                  type="number"
                  min={2}
                  max={20}
                  value={cfg?.overlay_auto_hide_seconds ?? 6}
                  onChange={async (e) => {
                    await api.updateVoiceConfig({
                      overlay_auto_hide_seconds: Math.max(2, Math.min(20, Number(e.target.value))),
                    });
                    await onRefreshGlobal();
                  }}
                  className="w-20 rounded-lg border border-border bg-surface px-2.5 py-1 text-center text-sm text-text-primary"
                />
              </div>
              <button
                type="button"
                onClick={async () => {
                  await api.testOverlayPosition();
                  onNotice("Mostrando overlay de prueba por 3 segundos...");
                }}
                className="w-full rounded-xl border border-border bg-canvas px-4 py-2 text-xs font-medium text-accent transition hover:border-accent"
              >
                Probar posición del overlay (3 s)
              </button>
            </div>
          </section>

          {/* Gestor de descarga de modelos */}
          <section className="rounded-2xl border border-border bg-surface p-6">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-lg font-semibold text-text-primary">Modelos locales de voz</h2>
                <p className="text-xs text-text-muted">
                  Se guardan en <code>{modelsDir || "..."}</code> (nunca dentro del instalador).
                </p>
              </div>
            </div>

            <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
              {models.map((m) => {
                const live = modelProgress[m.id];
                const progress = live?.progress ?? m.progress;
                const isDownloading = live?.status === "downloading" || m.downloading;
                return (
                  <div
                    key={m.id}
                    className="flex flex-col justify-between rounded-xl border border-border bg-canvas/70 p-4"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-semibold text-text-primary">{m.name}</span>
                        <span className="rounded bg-surface px-2 py-0.5 text-[11px] text-text-muted">
                          ~{m.size_mb} MB
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-text-secondary">{m.description}</p>
                      {m.note && <p className="mt-1 text-[11px] text-amber-300/90">{m.note}</p>}
                    </div>

                    <div className="mt-3">
                      {isDownloading && (
                        <div className="mb-2">
                          <div className="h-2 w-full overflow-hidden rounded-full bg-surface">
                            <div
                              className="h-full bg-accent transition-all"
                              style={{ width: `${progress}%` }}
                            />
                          </div>
                          <p className="mt-1 text-[11px] text-accent">Descargando... {progress}%</p>
                        </div>
                      )}

                      <div className="flex items-center justify-between gap-2">
                        <span
                          className={`text-xs font-medium ${
                            m.installed ? "text-active" : "text-text-muted"
                          }`}
                        >
                          {m.installed ? "Instalado" : isDownloading ? "En curso" : "No descargado"}
                        </span>

                        {m.installed ? (
                          <button
                            type="button"
                            onClick={async () => {
                              await api.deleteVoiceModel(m.id);
                              await loadAll();
                            }}
                            className="flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-xs text-rose-300 hover:border-rose-500/50"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                            <span>Eliminar</span>
                          </button>
                        ) : isDownloading ? (
                          <button
                            type="button"
                            onClick={() => api.cancelVoiceModel(m.id)}
                            className="rounded-lg border border-border px-2.5 py-1.5 text-xs text-amber-300"
                          >
                            Cancelar
                          </button>
                        ) : (
                          <button
                            type="button"
                            onClick={() => api.downloadVoiceModel(m.id)}
                            className="flex items-center gap-1.5 rounded-lg bg-accent px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
                          >
                            <Download className="h-3.5 w-3.5" />
                            <span>Descargar</span>
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </section>
        </div>
      )}

      {/* TAB 2: Voz (TTS) y Respuesta */}
      {tab === "tts" && ttsInfo && (
        <div className="space-y-5">
          <section className="rounded-2xl border border-border bg-surface p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-lg font-semibold text-text-primary">
                  Voces disponibles ({ttsInfo.source === "edge_tts" ? "edge-tts en vivo" : "presets locales"})
                </h2>
                <p className="text-xs text-text-muted">
                  Elegí el acento y género de respuesta de Sitges Home.
                </p>
              </div>
              <button
                type="button"
                disabled={ttsTesting}
                onClick={handleTestTts}
                className="flex items-center gap-2 rounded-xl bg-accent px-4 py-2.5 text-xs font-semibold text-slate-950 hover:bg-accent-hover disabled:opacity-50"
              >
                <Play className="h-4 w-4" />
                <span>{ttsTesting ? "Reproduciendo..." : "Probar voz"}</span>
              </button>
            </div>

            <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
              {ttsInfo.presets.map((preset) => {
                const selected = ttsInfo.current_preset === preset.id;
                return (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={async () => {
                      await api.updateVoiceConfig({
                        tts_preset: preset.id,
                        tts_voice: preset.voice,
                      });
                      await loadAll();
                      await onRefreshGlobal();
                    }}
                    className={`rounded-xl border p-4 text-left transition ${
                      selected
                        ? "border-accent bg-accent/10"
                        : "border-border bg-canvas/70 hover:border-slate-600"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-semibold text-text-primary">{preset.label}</span>
                      {selected && <CheckCircle2 className="h-4 w-4 text-active" />}
                    </div>
                    <p className="mt-1 text-xs text-text-muted">{preset.description}</p>
                    <p className="mt-1 font-mono text-[11px] text-accent">{preset.voice}</p>
                  </button>
                );
              })}
            </div>

            {/* Velocidad y Modo de respuesta */}
            <div className="mt-6 grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="rounded-xl border border-border bg-canvas/70 p-4">
                <div className="flex items-center justify-between">
                  <span className="text-sm font-medium text-text-primary">Velocidad de lectura</span>
                  <span className="text-sm font-semibold text-accent tabular-nums">
                    {ttsInfo.current_rate.toFixed(2)}x
                  </span>
                </div>
                <input
                  type="range"
                  min={0.75}
                  max={1.5}
                  step={0.05}
                  value={ttsInfo.current_rate}
                  onChange={async (e) => {
                    const rate = Number(e.target.value);
                    setTtsInfo({ ...ttsInfo, current_rate: rate });
                    await api.updateVoiceConfig({ tts_rate: rate });
                  }}
                  className="mt-3 h-2 w-full cursor-pointer accent-[#0EA5E9]"
                />
                <div className="mt-1 flex justify-between text-[11px] text-text-muted">
                  <span>0.75x (lenta)</span>
                  <span>1.0x (normal)</span>
                  <span>1.5x (rápida)</span>
                </div>
              </div>

              <div className="rounded-xl border border-border bg-canvas/70 p-4">
                <span className="text-sm font-medium text-text-primary">Modo de respuesta global</span>
                <div className="mt-3 flex gap-2">
                  {[
                    { id: "spoken", label: "Hablado (default)" },
                    { id: "beep_only", label: "Solo beep" },
                  ].map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={async () => {
                        await api.updateVoiceConfig({
                          feedback_mode: opt.id as "spoken" | "beep_only",
                        });
                        await loadAll();
                      }}
                      className={`flex-1 rounded-xl border px-3 py-2 text-xs font-semibold transition ${
                        ttsInfo.feedback_mode === opt.id
                          ? "border-accent bg-accent/15 text-accent"
                          : "border-border bg-surface text-text-secondary"
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
                <p className="mt-2.5 text-[11px] text-text-muted">
                  Piper offline ({ttsInfo.piper_installed ? "instalado" : "opcional en pestaña Wake Word"})
                  sirve como respaldo sin internet (con menos variantes rioplatenses que edge-tts).
                </p>
              </div>
            </div>
          </section>
        </div>
      )}

      {/* TAB 3: Proveedores de IA (BYOK) */}
      {tab === "providers" && aiData && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-border bg-surface px-5 py-4">
            <div className="flex items-center gap-2 text-xs text-text-secondary">
              <ShieldCheck className="h-4 w-4 text-active" />
              <span>
                Tus API Keys se guardan únicamente en Windows Credential Manager (<code>keyring</code>).
              </span>
            </div>
            <div className="flex items-center gap-2">
              <span className="text-xs text-text-muted">IA predeterminada (Capa 2):</span>
              <select
                value={aiData.default_provider}
                onChange={async (e) => {
                  await api.setDefaultAiProvider(e.target.value);
                  await loadAll();
                  onNotice("IA predeterminada actualizada.");
                }}
                className="rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs font-semibold text-text-primary"
              >
                {aiData.providers.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {aiData.providers.map((p) => (
              <div key={p.id} className="rounded-2xl border border-border bg-surface p-5 space-y-3">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="text-base font-semibold text-text-primary">{p.name}</h3>
                      {aiData.default_provider === p.id && (
                        <span className="rounded bg-accent/15 px-2 py-0.5 text-[10px] font-semibold text-accent">
                          Predeterminada
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-text-muted">
                      ID: <code>{p.id}</code> ·{" "}
                      {p.requires_key
                        ? p.has_key
                          ? "API Key guardada"
                          : "Sin API Key"
                        : "No requiere API Key"}
                    </p>
                  </div>

                  {p.key_url && (
                    <a
                      href={p.key_url}
                      target="_blank"
                      rel="noreferrer"
                      className="flex items-center gap-1 rounded-lg border border-border bg-canvas px-2.5 py-1 text-[11px] font-medium text-accent hover:border-accent"
                    >
                      <KeyRound className="h-3 w-3" />
                      <span>Obtener clave</span>
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                </div>

                {/* Modelo y URL base */}
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <input
                    type="text"
                    defaultValue={p.model}
                    onBlur={(e) => api.updateAiProvider(p.id, { model: e.target.value })}
                    placeholder="Modelo"
                    className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
                  />
                  {p.id !== "gemini" && (
                    <input
                      type="text"
                      defaultValue={p.base_url}
                      onBlur={(e) => api.updateAiProvider(p.id, { base_url: e.target.value })}
                      placeholder="Base URL"
                      className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
                    />
                  )}
                </div>

                {/* API Key */}
                {p.requires_key && (
                  <div className="flex gap-2">
                    <input
                      type="password"
                      value={keyDrafts[p.id] || ""}
                      onChange={(e) =>
                        setKeyDrafts((prev) => ({ ...prev, [p.id]: e.target.value }))
                      }
                      placeholder={p.has_key ? "•••••••• (reemplazar clave)" : "Pegá tu API Key"}
                      className="flex-1 rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
                    />
                    <button
                      type="button"
                      onClick={() => handleSaveKey(p)}
                      className="rounded-xl bg-accent px-3 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
                    >
                      Guardar
                    </button>
                  </div>
                )}

                {/* Alias editables por voz */}
                <div>
                  <p className="mb-1.5 text-[11px] font-medium text-text-muted">
                    Alias de voz (chips):
                  </p>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {p.aliases.map((alias) => (
                      <span
                        key={alias}
                        className="inline-flex items-center gap-1 rounded-lg border border-border bg-canvas px-2 py-0.5 text-xs text-text-secondary"
                      >
                        {alias}
                        <button
                          type="button"
                          onClick={() => handleRemoveAlias(p, alias)}
                          className="text-text-muted hover:text-rose-400"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </span>
                    ))}
                    <div className="inline-flex items-center gap-1">
                      <input
                        type="text"
                        value={aliasDrafts[p.id] || ""}
                        onChange={(e) =>
                          setAliasDrafts((prev) => ({ ...prev, [p.id]: e.target.value }))
                        }
                        onKeyDown={(e) => e.key === "Enter" && handleAddAlias(p)}
                        placeholder="+ alias"
                        className="w-20 rounded-lg border border-border bg-canvas px-2 py-0.5 text-xs text-text-primary"
                      />
                      <button
                        type="button"
                        onClick={() => handleAddAlias(p)}
                        className="rounded-lg border border-border bg-canvas p-1 text-accent hover:border-accent"
                      >
                        <Plus className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                </div>

                <div className="flex justify-end border-t border-border pt-2.5">
                  <button
                    type="button"
                    disabled={testingProvider === p.id}
                    onClick={() => handleTestProvider(p.id)}
                    className="flex items-center gap-1.5 rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs font-medium text-text-secondary hover:border-accent hover:text-text-primary disabled:opacity-50"
                  >
                    <Sparkles className="h-3.5 w-3.5 text-accent" />
                    <span>{testingProvider === p.id ? "Probando..." : "Probar conexión"}</span>
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* TAB 4: Comandos y Pruebas */}
      {tab === "commands" && (
        <div className="space-y-5">
          {/* Caja Probar frase */}
          <section className="rounded-2xl border border-border bg-surface p-6">
            <h2 className="text-lg font-semibold text-text-primary">Probar enrutador híbrido</h2>
            <p className="mt-1 text-xs text-text-muted">
              Probá cualquier frase para ver si cae en Capa 1 (0 tokens), IA explícita o Capa 2.
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              <input
                type="text"
                value={testPhrase}
                onChange={(e) => setTestPhrase(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && handleRunRouterTest()}
                placeholder='Ej. "consultá a gemini qué hora es en Tokio" o "apagá la compu"'
                className="min-w-[260px] flex-1 rounded-xl border border-border bg-canvas px-4 py-2.5 text-sm text-text-primary outline-none focus:border-accent"
              />
              <label className="flex items-center gap-2 rounded-xl border border-border bg-canvas px-3 text-xs text-text-secondary">
                <input
                  type="checkbox"
                  checked={testSimulate}
                  onChange={(e) => setTestSimulate(e.target.checked)}
                  className="accent-[#0EA5E9]"
                />
                <span>Solo simular</span>
              </label>
              <button
                type="button"
                disabled={runningRouterTest}
                onClick={handleRunRouterTest}
                className="flex items-center gap-2 rounded-xl bg-accent px-5 py-2.5 text-sm font-semibold text-slate-950 hover:bg-accent-hover disabled:opacity-50"
              >
                <Send className="h-4 w-4" />
                <span>Probar frase</span>
              </button>
            </div>

            {routerResult && (
              <div className="mt-4 rounded-xl border border-border bg-canvas/80 p-4 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded bg-accent/15 px-2 py-0.5 font-semibold uppercase text-accent">
                    {routerResult.layer}
                  </span>
                  {routerResult.intent && (
                    <span className="rounded bg-surface px-2 py-0.5 text-text-secondary">
                      intent: {routerResult.intent}
                    </span>
                  )}
                  {routerResult.provider_name && (
                    <span className="rounded bg-active/15 px-2 py-0.5 text-active">
                      IA: {routerResult.provider_name}
                    </span>
                  )}
                  {routerResult.requires_confirmation && (
                    <span className="rounded bg-amber-500/20 px-2 py-0.5 font-semibold text-amber-300">
                      Requiere confirmación explícita
                    </span>
                  )}
                </div>
                <p className="mt-2.5 text-sm text-text-primary">{routerResult.response}</p>
              </div>
            )}
          </section>

          {/* Prefijos explícitos de IA */}
          {aiData && (
            <section className="rounded-2xl border border-border bg-surface p-6">
              <h2 className="text-base font-semibold text-text-primary">
                Prefijos para consultar una IA puntual
              </h2>
              <div className="mt-3 flex flex-wrap items-center gap-2">
                {aiData.explicit_prefixes.map((pref) => (
                  <span
                    key={pref}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs font-medium text-text-primary"
                  >
                    &ldquo;{pref}&rdquo;
                    <button
                      type="button"
                      onClick={() => handleRemovePrefix(pref)}
                      className="text-text-muted hover:text-rose-400"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </span>
                ))}
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={newPrefix}
                    onChange={(e) => setNewPrefix(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && handleAddPrefix()}
                    placeholder="Nuevo prefijo..."
                    className="rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs text-text-primary"
                  />
                  <button
                    type="button"
                    onClick={handleAddPrefix}
                    className="rounded-xl bg-accent px-3 py-1.5 text-xs font-semibold text-slate-950"
                  >
                    Agregar
                  </button>
                </div>
              </div>
            </section>
          )}

          {/* Tabla de referencia Capa 1 */}
          <section className="rounded-2xl border border-border bg-surface p-6">
            <h2 className="text-base font-semibold text-text-primary">
              Comandos locales Capa 1 (0 tokens · voseo + español neutro)
            </h2>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border text-text-muted">
                  <tr>
                    <th className="pb-2 pr-4">Categoría</th>
                    <th className="pb-2 pr-4">Ejemplos de voz</th>
                    <th className="pb-2">Destino</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/60">
                  {reference.map((row) => (
                    <tr key={row.category}>
                      <td className="py-3 pr-4 font-semibold text-text-primary">{row.category}</td>
                      <td className="py-3 pr-4 text-text-secondary">{row.examples.join(" · ")}</td>
                      <td className="py-3 text-accent">{row.action}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
