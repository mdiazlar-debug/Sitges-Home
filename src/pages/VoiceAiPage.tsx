import { useCallback, useEffect, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Download,
  ExternalLink,
  KeyRound,
  MessageSquareText,
  Mic,
  Play,
  Plus,
  Radio,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldCheck,
  Sparkles,
  Square,
  Trash2,
  Volume2,
  X,
} from "lucide-react";
import { OllamaGuideModal } from "../components/OllamaGuideModal";
import { ToggleSwitch } from "../components/ToggleSwitch";
import { api } from "../services/api";
import type {
  AIProviderInfo,
  AIProvidersResponse,
  MicrophoneInfo,
  OllamaSuggestion,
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
  const [refreshingModels, setRefreshingModels] = useState<string | null>(null);
  const [modelFetchErrors, setModelFetchErrors] = useState<Record<string, string>>({});
  const [advancedOpen, setAdvancedOpen] = useState<Record<string, boolean>>({});
  const [openRouterFreeOnly, setOpenRouterFreeOnly] = useState(true);
  const [cooldownNow, setCooldownNow] = useState(() => Math.floor(Date.now() / 1000));
  const [ollamaGuide, setOllamaGuide] = useState<OllamaSuggestion | null>(null);
  const [ollamaLiveStatus, setOllamaLiveStatus] = useState<OllamaSuggestion | null>(null);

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

  useEffect(() => {
    if (tab !== "providers") return;
    const iv = window.setInterval(() => setCooldownNow(Math.floor(Date.now() / 1000)), 1000);
    void api.getOllamaStatus().then(setOllamaLiveStatus).catch(() => {});
    return () => window.clearInterval(iv);
  }, [tab]);

  const formatMmSs = (secs: number) => {
    const safe = Math.max(0, Math.floor(secs));
    const m = Math.floor(safe / 60);
    const s = safe % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  };

  const handleMoveProvider = async (index: number, dir: -1 | 1) => {
    if (!aiData) return;
    const target = index + dir;
    if (target < 0 || target >= aiData.providers.length) return;
    const ids = aiData.providers.map((p) => p.id);
    const [moved] = ids.splice(index, 1);
    ids.splice(target, 0, moved);
    await api.setAiPriority(ids);
    await loadAll();
  };

  const handleRefreshModels = async (provider: AIProviderInfo) => {
    setRefreshingModels(provider.id);
    setModelFetchErrors((prev) => ({ ...prev, [provider.id]: "" }));
    try {
      const res = await api.refreshAiModels(provider.id);
      await loadAll();
      if (provider.id === "ollama") {
        void api.getOllamaStatus().then(setOllamaLiveStatus).catch(() => {});
      }
      if (res.ok) {
        onNotice(`${provider.name}: ${res.models.length} modelos actualizados (${res.source}).`);
      } else {
        const msg = res.error || `No se pudo actualizar modelos de ${provider.name}.`;
        setModelFetchErrors((prev) => ({ ...prev, [provider.id]: msg }));
        onNotice(msg);
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : `Error consultando modelos de ${provider.name}.`;
      setModelFetchErrors((prev) => ({ ...prev, [provider.id]: msg }));
      onNotice(msg);
    } finally {
      setRefreshingModels(null);
    }
  };

  const handleRetryProvider = async (provider: AIProviderInfo) => {
    await api.retryAiProvider(provider.id);
    await loadAll();
    onNotice(`${provider.name} reactivado manualmente.`);
  };

  const handleOpenExternalUrl = async (url: string) => {
    try {
      const res = await api.openExternalUrl(url);
      if (!res.ok) {
        onNotice(`No se pudo abrir el navegador (${res.error || "error desconocido"}). Copiá esta URL: ${url}`);
      }
    } catch (err) {
      const reason = err instanceof Error ? err.message : "error de conexión";
      onNotice(`No se pudo abrir ${url} (${reason}).`);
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
                <div
                  onClick={async () => {
                    await api.updateVoiceConfig({ wake_debug_log: !Boolean(cfg?.wake_debug_log) });
                    await onRefreshGlobal();
                  }}
                  className="flex cursor-pointer items-center gap-2 text-text-secondary"
                >
                  <ToggleSwitch
                    checked={Boolean(cfg?.wake_debug_log)}
                    onChange={async (next) => {
                      await api.updateVoiceConfig({ wake_debug_log: next });
                      await onRefreshGlobal();
                    }}
                    size="sm"
                    ariaLabel="Log Vosk en consola"
                  />
                  <span>Log Vosk en consola</span>
                </div>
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
                  <option value="base">Base (~145 MB · mínimo recomendado para español/voseo)</option>
                  <option value="small">Small (~480 MB · mejor con nombres propios y TV/ruido)</option>
                </select>
                <p className="mt-1.5 text-[11px] text-text-muted">
                  <code>base</code> es el mínimo recomendado para español/voseo; si <code>tiny</code> distorsiona verbos iniciales (ej. &ldquo;abrí&rdquo;), pasá a <code>Whisper Base</code>.
                </p>
              </div>

              <div className="mt-4">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-text-secondary">Sensibilidad del micrófono (piso VAD)</span>
                  <span className="font-semibold text-accent tabular-nums">
                    {Math.round(cfg?.mic_sensitivity_floor ?? 45)}
                  </span>
                </div>
                <input
                  type="range"
                  min={20}
                  max={200}
                  step={5}
                  value={cfg?.mic_sensitivity_floor ?? 45}
                  onChange={async (e) => {
                    await api.updateVoiceConfig({ mic_sensitivity_floor: Number(e.target.value) });
                    await onRefreshGlobal();
                  }}
                  className="mt-1.5 h-2 w-full cursor-pointer accent-[#0EA5E9]"
                />
                <div className="mt-0.5 flex justify-between text-[10px] text-text-muted">
                  <span>Más sensible (20)</span>
                  <span>Recomendado (45)</span>
                  <span>Menos sensible (200)</span>
                </div>
              </div>

              <div
                onClick={async () => {
                  await api.updateVoiceConfig({
                    stt_cloud_groq_enabled: !Boolean(cfg?.stt_cloud_groq_enabled),
                  });
                  await onRefreshGlobal();
                }}
                className="mt-3 flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-3.5 py-2 text-xs"
              >
                <span className="text-text-secondary">
                  STT rápido en la nube (Groq Whisper, opcional si cargaste clave Groq)
                </span>
                <ToggleSwitch
                  checked={Boolean(cfg?.stt_cloud_groq_enabled)}
                  onChange={async (next) => {
                    await api.updateVoiceConfig({ stt_cloud_groq_enabled: next });
                    await onRefreshGlobal();
                  }}
                  size="sm"
                  ariaLabel="STT rápido en la nube Groq Whisper"
                />
              </div>
            </div>

            <div className="space-y-3 rounded-2xl border border-border bg-surface p-5">
              <h3 className="text-base font-semibold text-text-primary">
                Audio ducking y Overlay TV
              </h3>
              <div
                onClick={async () => {
                  await api.updateVoiceConfig({
                    voice_auto_listen_on_start: !Boolean(cfg?.voice_auto_listen_on_start),
                  });
                  await onRefreshGlobal();
                }}
                className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-3.5 py-2.5 text-sm"
              >
                <div>
                  <span className="block text-text-secondary">
                    Iniciar escucha de voz automáticamente al abrir Sitges Home
                  </span>
                  <span className="block text-[11px] text-text-muted">
                    Activa la detección de la palabra de activación apenas inicia la app.
                  </span>
                </div>
                <ToggleSwitch
                  checked={Boolean(cfg?.voice_auto_listen_on_start)}
                  onChange={async (next) => {
                    await api.updateVoiceConfig({ voice_auto_listen_on_start: next });
                    await onRefreshGlobal();
                  }}
                  size="sm"
                  ariaLabel="Iniciar escucha automáticamente al abrir"
                />
              </div>
              <div
                onClick={async () => {
                  await api.updateVoiceConfig({ ducking_enabled: !Boolean(cfg?.ducking_enabled ?? true) });
                  await onRefreshGlobal();
                }}
                className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-3.5 py-2.5 text-sm"
              >
                <span className="text-text-secondary">Bajar volumen al detectar wake word</span>
                <ToggleSwitch
                  checked={Boolean(cfg?.ducking_enabled ?? true)}
                  onChange={async (next) => {
                    await api.updateVoiceConfig({ ducking_enabled: next });
                    await onRefreshGlobal();
                  }}
                  size="sm"
                  ariaLabel="Bajar volumen al detectar wake word"
                />
              </div>
              <div
                onClick={async () => {
                  await api.updateVoiceConfig({
                    pause_media_on_wake: !Boolean(cfg?.pause_media_on_wake ?? true),
                  });
                  await onRefreshGlobal();
                }}
                className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-3.5 py-2.5 text-sm"
              >
                <span className="text-text-secondary">Pausar reproducción (SMTC) al hablar</span>
                <ToggleSwitch
                  checked={Boolean(cfg?.pause_media_on_wake ?? true)}
                  onChange={async (next) => {
                    await api.updateVoiceConfig({ pause_media_on_wake: next });
                    await onRefreshGlobal();
                  }}
                  size="sm"
                  ariaLabel="Pausar reproducción al hablar"
                />
              </div>
              <div
                onClick={async () => {
                  await api.updateVoiceConfig({ barge_in_enabled: !Boolean(cfg?.barge_in_enabled) });
                  await onRefreshGlobal();
                }}
                className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-3.5 py-2.5 text-sm"
              >
                <span className="text-text-secondary">Interrumpir respuesta con wake word (barge-in)</span>
                <ToggleSwitch
                  checked={Boolean(cfg?.barge_in_enabled)}
                  onChange={async (next) => {
                    await api.updateVoiceConfig({ barge_in_enabled: next });
                    await onRefreshGlobal();
                  }}
                  size="sm"
                  ariaLabel="Interrumpir respuesta con wake word"
                />
              </div>
              <div
                onClick={async () => {
                  await api.updateVoiceConfig({
                    voice_follow_up_after_reply: !Boolean(cfg?.voice_follow_up_after_reply),
                  });
                  await onRefreshGlobal();
                }}
                className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-3.5 py-2.5 text-sm"
              >
                <div>
                  <span className="block text-text-secondary">Modo conversación continua tras responder</span>
                  <span className="block text-[11px] text-text-muted">
                    Desactivado por defecto (1 orden → 1 respuesta → vuelve a reposo).
                  </span>
                </div>
                <ToggleSwitch
                  checked={Boolean(cfg?.voice_follow_up_after_reply)}
                  onChange={async (next) => {
                    await api.updateVoiceConfig({ voice_follow_up_after_reply: next });
                    await onRefreshGlobal();
                  }}
                  size="sm"
                  ariaLabel="Modo conversación continua tras responder"
                />
              </div>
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
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-semibold text-text-primary">{m.name}</span>
                          {m.active && (
                            <span className="rounded bg-active/20 px-1.5 py-0.5 text-[10px] font-semibold text-active">
                              Activo
                            </span>
                          )}
                        </div>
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
          <div className="space-y-3 rounded-2xl border border-border bg-surface px-5 py-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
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

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3 text-xs">
              <div className="flex flex-wrap items-center gap-2.5">
                <span className="font-medium text-text-secondary">
                  Color del overlay · Capa 1 (Local):
                </span>
                <input
                  type="color"
                  value={aiData.overlay_color_layer1 || "#10B981"}
                  onChange={async (e) => {
                    const hex = e.target.value.toUpperCase();
                    setAiData((prev) => (prev ? { ...prev, overlay_color_layer1: hex } : prev));
                    await api.setLayer1OverlayColor(hex);
                  }}
                  className="h-7 w-9 cursor-pointer rounded-lg border border-border bg-canvas p-0.5"
                />
                <span
                  className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold"
                  style={{
                    backgroundColor: `${aiData.overlay_color_layer1 || "#10B981"}22`,
                    color: aiData.overlay_color_layer1 || "#10B981",
                    border: `1px solid ${aiData.overlay_color_layer1 || "#10B981"}55`,
                  }}
                >
                  <span
                    className="h-1.5 w-1.5 rounded-full"
                    style={{ backgroundColor: aiData.overlay_color_layer1 || "#10B981" }}
                  />
                  <span>Capa 1 · Local</span>
                  <code className="font-mono text-[10px] opacity-80">
                    {aiData.overlay_color_layer1 || "#10B981"}
                  </code>
                </span>
                <button
                  type="button"
                  onClick={async () => {
                    const def = aiData.default_overlay_color_layer1 || "#10B981";
                    await api.setLayer1OverlayColor(def);
                    await loadAll();
                  }}
                  className="text-[11px] text-text-muted hover:text-accent"
                >
                  Restaurar
                </button>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3 text-xs">
              <div
                onClick={async () => {
                  await api.setAiFallbackSettings({
                    auto_fallback: !Boolean(aiData.auto_fallback ?? true),
                  });
                  await loadAll();
                }}
                className="flex cursor-pointer items-center gap-2.5 text-text-secondary"
              >
                <ToggleSwitch
                  checked={Boolean(aiData.auto_fallback ?? true)}
                  onChange={async (next) => {
                    await api.setAiFallbackSettings({ auto_fallback: next });
                    await loadAll();
                  }}
                  size="sm"
                  ariaLabel="Fallback automático de IA"
                />
                <span>Fallback automático si una IA se queda sin cupo o crédito (usa el orden de prioridad ↑ / ↓)</span>
              </div>

              <div
                onClick={async () => {
                  await api.setAiFallbackSettings({
                    fallback_tts_notice: !Boolean(aiData.fallback_tts_notice ?? true),
                  });
                  await loadAll();
                }}
                className="flex cursor-pointer items-center gap-2.5 text-text-secondary"
              >
                <ToggleSwitch
                  checked={Boolean(aiData.fallback_tts_notice ?? true)}
                  onChange={async (next) => {
                    await api.setAiFallbackSettings({ fallback_tts_notice: next });
                    await loadAll();
                  }}
                  size="sm"
                  ariaLabel="Aviso breve por voz al cambiar de IA"
                />
                <span>Aviso breve por voz al cambiar de IA</span>
              </div>
            </div>

            <p className="text-[11px] text-text-muted">
              Nota: aparecer en la lista de modelos de un proveedor no garantiza cupo gratuito activo en todos los modelos.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {aiData.providers.map((p, idx) => {
              const liveRem =
                p.cooldown_until && p.cooldown_until > cooldownNow
                  ? Math.max(0, Math.floor(p.cooldown_until - cooldownNow))
                  : 0;
              const rawRt =
                (p.runtime_status === "cooldown" || p.runtime_status === "no_credit") && liveRem <= 0
                  ? "active"
                  : p.runtime_status || "active";

              const isOfficialCloud = !["ollama", "openai_compatible"].includes(p.id);
              const isOllamaReady = Boolean(ollamaLiveStatus?.running && ollamaLiveStatus?.has_models);
              const isConfigured = p.requires_key
                ? p.has_key
                : p.id === "ollama"
                ? isOllamaReady
                : Boolean((p.base_url || "").trim());

              // Jerarquía estricta de 6 estados (1 solo badge coherente)
              let uiState:
                | "unconfigured"
                | "paused"
                | "invalid_key"
                | "no_credit"
                | "cooldown"
                | "ready";
              if (!isConfigured) {
                uiState = "unconfigured";
              } else if (!p.enabled) {
                uiState = "paused";
              } else if (rawRt === "invalid_key") {
                uiState = "invalid_key";
              } else if (rawRt === "no_credit") {
                uiState = "no_credit";
              } else if (rawRt === "cooldown" && liveRem > 0) {
                uiState = "cooldown";
              } else {
                uiState = "ready";
              }

              const rawModels = p.models || [];
              const filteredModels =
                p.id === "openrouter" && openRouterFreeOnly
                  ? rawModels.filter((m) => m.is_free)
                  : rawModels;
              const isAdvOpen = Boolean(advancedOpen[p.id]);
              const fetchErr = modelFetchErrors[p.id];

              return (
                <div key={p.id} className="rounded-2xl border border-border bg-surface p-5 space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="rounded bg-canvas px-1.5 py-0.5 text-[10px] font-bold text-text-muted">
                          #{idx + 1}
                        </span>
                        <h3 className="text-base font-semibold text-text-primary">{p.name}</h3>
                        {aiData.default_provider === p.id && (
                          <span className="rounded bg-accent/15 px-2 py-0.5 text-[10px] font-semibold text-accent">
                            Predeterminada
                          </span>
                        )}
                        {uiState === "unconfigured" && (
                          <span className="rounded bg-canvas px-2 py-0.5 text-[10px] font-semibold text-text-muted ring-1 ring-border">
                            Sin configurar
                          </span>
                        )}
                        {uiState === "paused" && (
                          <span className="rounded bg-amber-500/10 px-2 py-0.5 text-[10px] font-semibold text-amber-200/80 ring-1 ring-amber-500/20">
                            Pausado
                          </span>
                        )}
                        {uiState === "invalid_key" && (
                          <span className="rounded bg-rose-500/20 px-2 py-0.5 text-[10px] font-semibold text-rose-300">
                            Clave inválida
                          </span>
                        )}
                        {uiState === "no_credit" && (
                          <span className="rounded bg-orange-500/20 px-2 py-0.5 text-[10px] font-semibold text-orange-300">
                            Sin crédito
                          </span>
                        )}
                        {uiState === "cooldown" && (
                          <span className="rounded bg-amber-500/20 px-2 py-0.5 text-[10px] font-semibold text-amber-300 tabular-nums">
                            En espera · vuelve en {formatMmSs(liveRem)}
                          </span>
                        )}
                        {uiState === "ready" && (
                          <span className="rounded bg-active/15 px-2 py-0.5 text-[10px] font-semibold text-active ring-1 ring-active/30">
                            Listo
                          </span>
                        )}
                      </div>
                      <p className="text-xs text-text-muted">
                        ID: <code>{p.id}</code> ·{" "}
                        {p.requires_key
                          ? p.has_key
                            ? "API Key guardada"
                            : "Sin API Key"
                          : p.id === "ollama"
                          ? isOllamaReady
                            ? `Ollama conectado (${ollamaLiveStatus?.models.length ?? 0} modelo/s)`
                            : "Ollama local sin conexión o sin modelos"
                          : p.base_url
                          ? "Servidor configurado"
                          : "Sin URL de servidor"}
                      </p>
                    </div>

                    <div className="flex items-center gap-1">
                      <button
                        type="button"
                        disabled={idx === 0}
                        onClick={() => handleMoveProvider(idx, -1)}
                        title="Subir prioridad en fallback"
                        className="rounded-lg border border-border bg-canvas p-1 text-text-muted hover:text-text-primary disabled:opacity-30"
                      >
                        <ArrowUp className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        disabled={idx === aiData.providers.length - 1}
                        onClick={() => handleMoveProvider(idx, 1)}
                        title="Bajar prioridad en fallback"
                        className="rounded-lg border border-border bg-canvas p-1 text-text-muted hover:text-text-primary disabled:opacity-30"
                      >
                        <ArrowDown className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        disabled={p.requires_key && !p.has_key && !p.enabled}
                        title={
                          p.requires_key && !p.has_key
                            ? "Cargá primero tu API Key para habilitar este proveedor"
                            : p.enabled
                            ? "Deshabilitar proveedor"
                            : "Habilitar proveedor"
                        }
                        onClick={async () => {
                          if (p.requires_key && !p.has_key && !p.enabled) {
                            onNotice(`Cargá primero la API Key de ${p.name} para habilitarlo.`);
                            return;
                          }
                          await api.updateAiProvider(p.id, { enabled: !p.enabled });
                          await loadAll();
                        }}
                        className={`ml-1 rounded-lg px-2.5 py-1 text-[10px] font-semibold transition disabled:cursor-not-allowed disabled:opacity-45 ${
                          p.enabled && isConfigured
                            ? "bg-active/15 text-active ring-1 ring-active/30"
                            : "bg-canvas text-text-muted ring-1 ring-border hover:text-text-primary"
                        }`}
                      >
                        {p.enabled ? "Habilitado" : "Deshabilitado"}
                      </button>
                    </div>
                  </div>

                  {/* Enlace obtener clave / Guía Ollama */}
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    {p.key_url ? (
                      <button
                        type="button"
                        onClick={() => handleOpenExternalUrl(p.key_url)}
                        className="inline-flex items-center gap-1 rounded-lg border border-border bg-canvas px-2.5 py-1 text-[11px] font-medium text-accent hover:border-accent"
                      >
                        <KeyRound className="h-3 w-3" />
                        <span>{p.id === "ollama" ? "Descargar Ollama" : "Obtener clave"}</span>
                        <ExternalLink className="h-3 w-3" />
                      </button>
                    ) : (
                      <span className="text-[11px] text-text-muted">
                        Endpoint OpenAI-compatible personalizado
                      </span>
                    )}

                    {p.id === "ollama" && (
                      <button
                        type="button"
                        onClick={async () => {
                          const st = await api.getOllamaStatus();
                          setOllamaLiveStatus(st);
                          setOllamaGuide(st);
                        }}
                        className="rounded-lg border border-border bg-canvas px-2.5 py-1 text-[11px] font-medium text-text-secondary hover:border-accent hover:text-accent"
                      >
                        Guía y modelo recomendado
                      </button>
                    )}

                    {p.id === "openrouter" && (
                      <div
                        onClick={() => setOpenRouterFreeOnly((prev) => !prev)}
                        className="flex cursor-pointer items-center gap-2 text-[11px] text-text-secondary"
                      >
                        <ToggleSwitch
                          checked={openRouterFreeOnly}
                          onChange={setOpenRouterFreeOnly}
                          size="sm"
                          ariaLabel="Solo modelos gratuitos OpenRouter"
                        />
                        <span>Solo modelos :free / $0</span>
                      </div>
                    )}
                  </div>

                  {/* Selector dinámico de modelo (ancho completo, sin campo duplicado) */}
                  <div className="space-y-2">
                    <div className="flex gap-2">
                      <select
                        title={p.model || "Seleccionar modelo"}
                        value={
                          filteredModels.some((m) => m.id === p.model) ? p.model : "__custom__"
                        }
                        onChange={async (e) => {
                          const val = e.target.value;
                          if (val === "__write_custom__") {
                            setAdvancedOpen((prev) => ({ ...prev, [p.id]: true }));
                            return;
                          }
                          if (val !== "__custom__") {
                            await api.updateAiProvider(p.id, { model: val });
                            await loadAll();
                          }
                        }}
                        className="min-w-0 flex-1 truncate rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
                      >
                        {filteredModels.map((m) => (
                          <option key={m.id} value={m.id}>
                            {m.id} {m.is_free ? "· GRATIS" : ""}
                          </option>
                        ))}
                        {!filteredModels.some((m) => m.id === p.model) && p.model && (
                          <option value="__custom__">{p.model}</option>
                        )}
                        <option value="__write_custom__">Escribir otro modelo...</option>
                      </select>

                      <button
                        type="button"
                        disabled={refreshingModels === p.id}
                        onClick={() => handleRefreshModels(p)}
                        title="Consultar lista real de modelos del proveedor"
                        className="flex shrink-0 items-center gap-1 rounded-xl border border-border bg-canvas px-3 py-2 text-xs font-medium text-accent hover:border-accent disabled:opacity-50"
                      >
                        <RefreshCw
                          className={`h-3.5 w-3.5 ${refreshingModels === p.id ? "animate-spin" : ""}`}
                        />
                        <span>Actualizar modelos</span>
                      </button>
                    </div>

                    {fetchErr && (
                      <p className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-300">
                        {fetchErr}
                      </p>
                    )}

                    {/* Base URL visible SOLO en OpenAI-compatible y Ollama local */}
                    {p.id === "openai_compatible" && (
                      <div>
                        <label className="mb-1 block text-[11px] text-text-muted">
                          URL base del servidor OpenAI-compatible
                        </label>
                        <input
                          type="text"
                          key={`url-${p.id}-${p.base_url}`}
                          defaultValue={p.base_url}
                          onBlur={(e) => api.updateAiProvider(p.id, { base_url: e.target.value.trim() })}
                          placeholder="Ej.: https://mi-servidor.com/v1"
                          className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary placeholder:text-text-muted/70"
                        />
                      </div>
                    )}

                    {p.id === "ollama" && (
                      <div>
                        <label className="mb-1 block text-[11px] text-text-muted">
                          Servidor local de Ollama (en esta PC)
                        </label>
                        <input
                          type="text"
                          key={`url-${p.id}-${p.base_url}`}
                          defaultValue={p.base_url || "http://localhost:11434"}
                          onBlur={(e) =>
                            api.updateAiProvider(p.id, {
                              base_url: e.target.value.trim() || "http://localhost:11434",
                            })
                          }
                          placeholder="http://localhost:11434"
                          className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary placeholder:text-text-muted/70"
                        />
                      </div>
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

                  {/* Alias editables por voz + Color del overlay */}
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border/70 bg-canvas/50 px-3 py-2 text-xs">
                    <span className="text-[11px] font-medium text-text-muted">Color del overlay</span>
                    <div className="flex items-center gap-2">
                      <input
                        type="color"
                        value={p.overlay_color || p.default_overlay_color || "#0EA5E9"}
                        onChange={async (e) => {
                          const hex = e.target.value.toUpperCase();
                          setAiData((prev) =>
                            prev
                              ? {
                                  ...prev,
                                  providers: prev.providers.map((item) =>
                                    item.id === p.id ? { ...item, overlay_color: hex } : item
                                  ),
                                }
                              : prev
                          );
                          await api.updateAiProvider(p.id, { overlay_color: hex });
                        }}
                        className="h-6 w-8 cursor-pointer rounded border border-border bg-surface p-0.5"
                      />
                      <code
                        className="rounded px-1.5 py-0.5 font-mono text-[11px] font-semibold"
                        style={{
                          backgroundColor: `${p.overlay_color || p.default_overlay_color || "#0EA5E9"}22`,
                          color: p.overlay_color || p.default_overlay_color || "#0EA5E9",
                        }}
                      >
                        {p.overlay_color || p.default_overlay_color || "#0EA5E9"}
                      </code>
                      <button
                        type="button"
                        onClick={async () => {
                          const def = p.default_overlay_color || "#0EA5E9";
                          await api.updateAiProvider(p.id, { overlay_color: def });
                          await loadAll();
                        }}
                        className="text-[11px] text-text-muted hover:text-accent"
                      >
                        Restaurar
                      </button>
                    </div>
                  </div>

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

                  {/* Sección plegable Avanzado (cerrada por defecto): modelo manual + URL base de API */}
                  <div className="rounded-xl border border-border/70 bg-canvas/40">
                    <button
                      type="button"
                      onClick={() =>
                        setAdvancedOpen((prev) => ({ ...prev, [p.id]: !prev[p.id] }))
                      }
                      className="flex w-full items-center justify-between px-3 py-2 text-[11px] font-medium text-text-muted hover:text-text-primary"
                    >
                      <span>Avanzado</span>
                      {isAdvOpen ? (
                        <ChevronDown className="h-3.5 w-3.5" />
                      ) : (
                        <ChevronRight className="h-3.5 w-3.5" />
                      )}
                    </button>

                    {isAdvOpen && (
                      <div className="space-y-3 border-t border-border/70 px-3 py-3">
                        <div>
                          <label className="mb-1 block text-[11px] text-text-muted">
                            ID de modelo manual
                          </label>
                          <input
                            type="text"
                            key={`adv-model-${p.id}-${p.model}`}
                            defaultValue={p.model}
                            onBlur={async (e) => {
                              const nextModel = e.target.value.trim();
                              if (nextModel && nextModel !== p.model) {
                                await api.updateAiProvider(p.id, { model: nextModel });
                                await loadAll();
                              }
                            }}
                            placeholder="Ej.: gemini-2.5-flash"
                            className="w-full rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                          />
                        </div>

                        {isOfficialCloud && (
                          <div>
                            <div className="mb-1 flex items-center justify-between gap-2">
                              <label className="text-[11px] text-text-muted">
                                URL base de la API (uso interno del programa — no es una página web)
                              </label>
                              {p.default_base_url && (
                                <button
                                  type="button"
                                  onClick={async () => {
                                    await api.updateAiProvider(p.id, {
                                      base_url: p.id === "gemini" ? "" : p.default_base_url,
                                    });
                                    await loadAll();
                                    onNotice(`URL base de ${p.name} restaurada.`);
                                  }}
                                  className="shrink-0 text-[10px] font-medium text-accent hover:underline"
                                >
                                  Restaurar valor por defecto
                                </button>
                              )}
                            </div>
                            <input
                              type="text"
                              key={`adv-url-${p.id}-${p.base_url}`}
                              defaultValue={p.base_url || p.default_base_url || ""}
                              onBlur={async (e) => {
                                await api.updateAiProvider(p.id, {
                                  base_url: e.target.value.trim(),
                                });
                                await loadAll();
                              }}
                              className="w-full rounded-lg border border-border bg-surface px-2.5 py-1.5 font-mono text-[11px] text-text-secondary"
                            />
                          </div>
                        )}
                      </div>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-2.5">
                    {uiState === "cooldown" || uiState === "no_credit" || uiState === "invalid_key" ? (
                      <button
                        type="button"
                        onClick={() => handleRetryProvider(p)}
                        className="flex items-center gap-1.5 rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-semibold text-amber-300 hover:bg-amber-500/20"
                      >
                        <RotateCcw className="h-3.5 w-3.5" />
                        <span>Reintentar ahora</span>
                      </button>
                    ) : (
                      <span className="text-[11px] text-text-muted">
                        Lista: {p.models_source === "cache" ? "actualizada" : "base"} ({rawModels.length})
                      </span>
                    )}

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
              );
            })}
          </div>
        </div>
      )}

      {ollamaGuide && (
        <OllamaGuideModal
          suggestion={ollamaGuide}
          onClose={() => setOllamaGuide(null)}
          onDismissSession={() => setOllamaGuide(null)}
          onNotice={onNotice}
        />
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
              <div
                onClick={() => setTestSimulate((prev) => !prev)}
                className="flex cursor-pointer items-center gap-2 rounded-xl border border-border bg-canvas px-3 text-xs text-text-secondary"
              >
                <ToggleSwitch
                  checked={testSimulate}
                  onChange={setTestSimulate}
                  size="sm"
                  ariaLabel="Solo simular prueba"
                />
                <span>Solo simular</span>
              </div>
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

            <p className="mt-2 text-[11px] text-text-muted">
              Con <strong>Solo simular</strong> activado se muestra qué capa atendería la frase sin ejecutar acciones reales; al desmarcarlo se ejecuta en vivo (Capa 1 local o IA configurada).
            </p>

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
