import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  CheckCircle2,
  CloudRain,
  Download,
  Edit3,
  Flame,
  Globe,
  Moon,
  Play,
  Plus,
  Radio,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Square,
  Star,
  Trash2,
  Upload,
  Volume2,
  Wind,
  X,
  XCircle,
} from "lucide-react";
import { ToggleSwitch } from "../components/ToggleSwitch";
import { ambientAudioEngine } from "../services/ambientAudio";
import { api } from "../services/api";
import type {
  RadioBrowserStation,
  RadioPlaybackState,
  RadioStation,
  RadioTagItem,
} from "../types/api";

interface RadioAmbientPageProps {
  radioState: RadioPlaybackState | null;
  onRadioStateChange: (state: RadioPlaybackState) => void;
  onNotice: (message: string) => void;
}

type RadioSubTab = "mine" | "browser" | "manual";
type SavedFilter = "all" | "favorites" | "radio_browser" | "manual";

function formatRemaining(secs: number): string {
  const m = Math.floor(secs / 60);
  const s = secs % 60;
  return `${m}m ${String(s).padStart(2, "0")}s`;
}

export function RadioAmbientPage({
  radioState,
  onRadioStateChange,
  onNotice,
}: RadioAmbientPageProps) {
  const [stations, setStations] = useState<RadioStation[]>([]);
  const [localState, setLocalState] = useState<RadioPlaybackState | null>(radioState);
  const [loading, setLoading] = useState(true);
  const [subTab, setSubTab] = useState<RadioSubTab>("mine");

  // Filtros de "Mis radios"
  const [savedFilter, setSavedFilter] = useState<SavedFilter>("all");
  const [savedQuery, setSavedQuery] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [editUrl, setEditUrl] = useState("");
  const [editTags, setEditTags] = useState("");
  const [refreshingId, setRefreshingId] = useState<string | null>(null);
  const importFileRef = useRef<HTMLInputElement>(null);

  // Buscador de Radio Browser
  const [rbQuery, setRbQuery] = useState("");
  const [rbCountry, setRbCountry] = useState("AR");
  const [rbTag, setRbTag] = useState("");
  const [rbCodec, setRbCodec] = useState("");
  const [rbBitrateMin, setRbBitrateMin] = useState(0);
  const [rbOrder, setRbOrder] = useState<"clickcount" | "votes" | "name">("clickcount");
  const [rbIncludeHls, setRbIncludeHls] = useState(true);
  const [rbFiltersOpen, setRbFiltersOpen] = useState(false);
  const [rbResults, setRbResults] = useState<RadioBrowserStation[]>([]);
  const [rbTags, setRbTags] = useState<RadioTagItem[]>([]);
  const [rbLoading, setRbLoading] = useState(false);
  const [rbSearched, setRbSearched] = useState(false);
  const [failedLogos, setFailedLogos] = useState<Record<string, boolean>>({});

  // Formulario manual "Agregar URL específica"
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [tags, setTags] = useState("");
  const [favorite, setFavorite] = useState(false);
  const [testingUrl, setTestingUrl] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);

  // Temporizador + fade-out
  const [fadeSeconds, setFadeSeconds] = useState(60);
  const [customMinutes, setCustomMinutes] = useState("20");

  useEffect(() => {
    if (radioState) setLocalState(radioState);
  }, [radioState]);

  const loadData = useCallback(async () => {
    try {
      const res = await api.getRadioStatus();
      setLocalState(res.state);
      setStations(res.stations);
      setFadeSeconds(res.state.fade_seconds || 60);
      onRadioStateChange(res.state);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error cargando Radios y Ambiente.");
    } finally {
      setLoading(false);
    }
  }, [onNotice, onRadioStateChange]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  // Cargar tags populares al abrir la pestaña de Radio Browser
  useEffect(() => {
    if (subTab === "browser" && rbTags.length === 0) {
      api
        .getRadioBrowserTags("", 18)
        .then((res) => setRbTags(res.tags || []))
        .catch(() => {});
    }
  }, [subTab, rbTags.length]);

  const applyState = (st: RadioPlaybackState) => {
    setLocalState(st);
    onRadioStateChange(st);
    ambientAudioEngine.syncFromServerState(st);
  };

  const handlePlay = async (source_type: "ambient" | "radio", source_id: string) => {
    try {
      const res = await api.playRadioOrAmbient({ source_type, source_id });
      applyState(res.state);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo iniciar la reproducción.");
    }
  };

  const handleStop = async () => {
    try {
      const res = await api.stopRadioOrAmbient();
      applyState(res.state);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error deteniendo reproducción.");
    }
  };

  const handleVolume = async (vol: number) => {
    try {
      const res = await api.setRadioVolume(vol);
      applyState(res.state);
    } catch {
      /* ignore transient */
    }
  };

  const handleSleepTimer = async (mins: number) => {
    try {
      const res = await api.setRadioSleepTimer(mins, fadeSeconds);
      applyState(res.state);
      onNotice(
        mins > 0
          ? `Apagado progresivo programado en ${mins} min (fade-out ${fadeSeconds}s).`
          : "Temporizador cancelado."
      );
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error configurando temporizador.");
    }
  };

  const handlePinToggle = async (pinned: boolean) => {
    try {
      const res = await api.setRadioPinned(pinned);
      applyState(res.state);
      onNotice(pinned ? "Tarjeta fijada en Inicio." : "Tarjeta desfijada de Inicio.");
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo actualizar fijado.");
    }
  };

  // --- Radio Browser ---
  const handleBrowserSearch = async (overrides?: { tag?: string }) => {
    const activeTag = overrides?.tag !== undefined ? overrides.tag : rbTag;
    setRbLoading(true);
    setRbSearched(true);
    try {
      const res = await api.searchRadioBrowser({
        q: rbQuery.trim(),
        countrycode: rbCountry,
        tag: activeTag,
        codec: rbCodec,
        bitrate_min: rbBitrateMin,
        hidebroken: true,
        order: rbOrder,
        limit: 30,
        include_hls: rbIncludeHls,
      });
      setRbResults(res.stations || []);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error consultando Radio Browser.");
    } finally {
      setRbLoading(false);
    }
  };

  const handlePreviewBrowserStation = async (item: RadioBrowserStation) => {
    try {
      const res = await api.previewRadioStream({
        url: item.url_resolved,
        title: item.name,
        is_hls: item.is_hls,
        station_uuid: item.station_uuid,
      });
      applyState(res.state);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo reproducir la vista previa.");
    }
  };

  const handleSaveBrowserStation = async (item: RadioBrowserStation) => {
    try {
      const res = await api.createRadioStation({
        name: item.name,
        url: item.url_resolved,
        source: "radio_browser",
        station_uuid: item.station_uuid,
        country_code: item.country_code,
        tags: item.tags,
        codec: item.codec,
        bitrate: item.bitrate,
        is_hls: item.is_hls,
        favicon_url: item.favicon_url,
      });
      setStations(res.stations);
      setRbResults((prev) =>
        prev.map((r) => (r.station_uuid === item.station_uuid ? { ...r, already_saved: true } : r))
      );
      onNotice(`"${item.name}" agregada a Mis radios.`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo guardar la emisora.");
    }
  };

  // --- Gestión de Mis radios ---
  const filteredStations = useMemo(() => {
    const q = savedQuery.trim().toLowerCase();
    return stations.filter((s) => {
      if (savedFilter === "favorites" && !s.favorite) return false;
      if (savedFilter === "radio_browser" && s.source !== "radio_browser") return false;
      if (savedFilter === "manual" && s.source === "radio_browser") return false;
      if (q) {
        const hay = `${s.name} ${s.tags || ""} ${s.codec || ""} ${s.country_code || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [stations, savedFilter, savedQuery]);

  const handleStartEdit = (st: RadioStation) => {
    setEditingId(st.id);
    setEditName(st.name);
    setEditUrl(st.url);
    setEditTags(st.tags || "");
  };

  const handleSaveEdit = async (stationId: string) => {
    try {
      const res = await api.updateRadioStation(stationId, {
        name: editName.trim(),
        url: editUrl.trim(),
        tags: editTags.trim(),
      });
      setStations(res.stations);
      setEditingId(null);
      onNotice("Emisora actualizada.");
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error actualizando emisora.");
    }
  };

  const handleStationVolumeOffset = async (st: RadioStation, offset: number) => {
    try {
      const res = await api.updateRadioStation(st.id, { volume_offset: offset });
      setStations(res.stations);
    } catch {
      /* ignore */
    }
  };

  const handleRefreshStationUrl = async (st: RadioStation) => {
    setRefreshingId(st.id);
    try {
      const res = await api.refreshRadioStation(st.id);
      setStations(res.stations);
      onNotice(`URL y metadatos actualizados para "${st.name}".`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo actualizar la URL.");
    } finally {
      setRefreshingId(null);
    }
  };

  const handleImportM3uFile = async (file: File | null) => {
    if (!file) return;
    if (file.size > 512 * 1024) {
      onNotice("El archivo supera el límite máximo de 512 KB.");
      return;
    }
    try {
      const text = await file.text();
      const res = await api.importRadioM3u(text);
      setStations(res.stations);
      onNotice(
        `Importadas ${res.imported_count} emisora(s)` +
          (res.skipped_duplicates ? ` · ${res.skipped_duplicates} duplicadas` : "") +
          (res.skipped_invalid ? ` · ${res.skipped_invalid} inválidas` : "")
      );
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error importando archivo.");
    }
  };

  const handleExportM3u = async () => {
    try {
      const { text, filename } = await api.exportRadioM3u();
      if ("__TAURI_INTERNALS__" in window) {
        const { invoke } = await import("@tauri-apps/api/core");
        const result = await invoke<{ saved: boolean; cancelled: boolean; path?: string }>(
          "save_text_file_dialog",
          {
            title: "Exportar lista de radios (.m3u)",
            defaultName: filename,
            filterLabel: "Lista de reproducción M3U (*.m3u)",
            extension: "m3u",
            content: text,
          }
        );
        if (result.cancelled) {
          onNotice("Exportación cancelada.");
          return;
        }
        onNotice(result.path ? `Lista exportada en: ${result.path}` : `Lista exportada (${filename}).`);
        return;
      }

      const blob = new Blob([text], { type: "audio/x-mpegurl;charset=utf-8" });
      const blobUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = blobUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.setTimeout(() => URL.revokeObjectURL(blobUrl), 1500);
      onNotice(`Lista descargada: ${filename}`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo exportar la lista .m3u.");
    }
  };

  // --- Manual ---
  const handleTestStream = async (targetUrl?: string) => {
    const checkUrl = (targetUrl ?? url).trim();
    if (!checkUrl) {
      onNotice("Ingresá una URL http:// o https:// para probar.");
      return;
    }
    setTestingUrl(true);
    setTestResult(null);
    try {
      const res = await api.testRadioStream(checkUrl);
      if (res.ok) {
        setTestResult({
          ok: true,
          message: `Stream accesible (HTTP ${res.status_code ?? 200}${
            res.content_type ? ` · ${res.content_type}` : ""
          }${res.is_hls ? " · HLS" : ""})`,
        });
      } else {
        setTestResult({ ok: false, message: res.error || "No se pudo acceder al stream." });
      }
    } catch (err) {
      setTestResult({
        ok: false,
        message: err instanceof Error ? err.message : "Error probando stream.",
      });
    } finally {
      setTestingUrl(false);
    }
  };

  const handleAddStation = async () => {
    if (!name.trim() || !url.trim()) {
      onNotice("Completá nombre y URL del stream.");
      return;
    }
    try {
      const res = await api.createRadioStation({
        name: name.trim(),
        url: url.trim(),
        tags: tags.trim(),
        favorite,
        source: "manual",
      });
      setStations(res.stations);
      setName("");
      setUrl("");
      setTags("");
      setFavorite(false);
      setTestResult(null);
      setSubTab("mine");
      onNotice(`Emisora "${res.station.name}" guardada.`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error guardando emisora.");
    }
  };

  const handleToggleFavorite = async (st: RadioStation) => {
    try {
      const res = await api.updateRadioStation(st.id, { favorite: !st.favorite });
      setStations(res.stations);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error actualizando favorito.");
    }
  };

  const handleDeleteStation = async (st: RadioStation) => {
    try {
      const res = await api.deleteRadioStation(st.id);
      setStations(res.stations);
      onNotice(`Emisora "${st.name}" eliminada.`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Error eliminando emisora.");
    }
  };

  if (loading || !localState) {
    return (
      <div className="p-6 text-sm text-text-secondary">Cargando Radios y Sonidos ambiente...</div>
    );
  }

  const volPct = Math.round((localState.volume ?? 0.55) * 100);

  return (
    <div className="mx-auto max-w-5xl space-y-5 pb-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2.5 text-2xl font-bold text-text-primary">
            <Radio className="h-6 w-6 text-accent" />
            Radios y Sonidos ambiente
          </h1>
          <p className="mt-1 text-sm text-text-secondary">
            Sonidos ambiente 100% offline con Web Audio API, directorio público radio-browser.info, URLs manuales y fade-out.
          </p>
        </div>

        <div className="flex items-center gap-2.5 rounded-xl border border-border bg-surface px-3.5 py-2">
          <span className="text-xs font-medium text-text-secondary">Fijar tarjeta en Inicio</span>
          <ToggleSwitch
            checked={localState.pinned_on_dashboard}
            ariaLabel="Fijar tarjeta de Radios en Inicio"
            onChange={handlePinToggle}
          />
        </div>
      </div>

      {/* Reproductor activo + Volumen + Sleep Timer */}
      <div className="space-y-4 rounded-2xl border border-border bg-surface p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3.5">
            <div
              className={`flex h-11 w-11 items-center justify-center rounded-2xl ${
                localState.playing ? "bg-active/15 text-active" : "bg-canvas text-text-muted"
              }`}
            >
              {localState.source_type === "radio" ? (
                <Radio className="h-5 w-5" />
              ) : (
                <CloudRain className="h-5 w-5" />
              )}
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-base font-bold text-text-primary">
                  {localState.playing ? localState.title : "En pausa"}
                </span>
                {localState.playing && (
                  <span className="rounded-full bg-active/15 px-2 py-0.5 text-[11px] font-semibold text-active">
                    {localState.source_type === "radio"
                      ? localState.is_hls
                        ? "Radio en vivo · HLS"
                        : "Radio en vivo"
                      : "Offline"}
                  </span>
                )}
                {localState.ducked && (
                  <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] font-medium text-amber-300">
                    Atenuado por voz
                  </span>
                )}
              </div>
              <p className="mt-0.5 text-xs text-text-secondary">
                {localState.sleep_timer_active
                  ? `Apagado en ${formatRemaining(localState.sleep_remaining_seconds)}${
                      localState.fading ? " · Bajando volumen (fade-out)" : ""
                    }`
                  : "Independiente del asistente: se atenúa suavemente cuando Sitges Home habla."}
              </p>
            </div>
          </div>

          {localState.playing && (
            <button
              type="button"
              onClick={handleStop}
              className="flex items-center gap-2 rounded-xl border border-rose-500/40 bg-rose-500/15 px-4 py-2 text-xs font-semibold text-rose-300 transition hover:bg-rose-500/25"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              Detener
            </button>
          )}
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-2 rounded-xl border border-border bg-canvas/60 p-3.5">
            <div className="flex items-center justify-between text-xs">
              <span className="flex items-center gap-1.5 font-medium text-text-primary">
                <Volume2 className="h-4 w-4 text-accent" />
                Volumen general
              </span>
              <span className="font-mono text-text-secondary">{volPct}%</span>
            </div>
            <input
              type="range"
              min={0}
              max={100}
              value={volPct}
              onChange={(e) => handleVolume(Number(e.target.value) / 100)}
              className="w-full accent-sky-500"
            />
          </div>

          <div className="space-y-2.5 rounded-xl border border-border bg-canvas/60 p-3.5">
            <div className="flex items-center justify-between text-xs">
              <span className="flex items-center gap-1.5 font-medium text-text-primary">
                <Moon className="h-4 w-4 text-accent" />
                Apagado suave (fade-out)
              </span>
              <select
                value={fadeSeconds}
                onChange={(e) => setFadeSeconds(Number(e.target.value))}
                className="rounded-lg border border-border bg-surface px-2 py-1 text-[11px] text-text-primary"
              >
                <option value={30}>Fade 30 s</option>
                <option value={60}>Fade 60 s</option>
                <option value={120}>Fade 120 s</option>
              </select>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {[15, 30, 45, 60].map((m) => (
                <button
                  key={m}
                  type="button"
                  onClick={() => handleSleepTimer(m)}
                  className="rounded-lg border border-border bg-surface px-2.5 py-1 text-xs font-medium text-text-primary transition hover:border-accent"
                >
                  {m} min
                </button>
              ))}
              <div className="flex items-center gap-1">
                <input
                  type="number"
                  min={1}
                  max={720}
                  value={customMinutes}
                  onChange={(e) => setCustomMinutes(e.target.value)}
                  className="w-14 rounded-lg border border-border bg-surface px-2 py-1 text-xs text-text-primary"
                />
                <button
                  type="button"
                  onClick={() => handleSleepTimer(Math.max(1, Number(customMinutes) || 15))}
                  className="rounded-lg bg-accent/15 px-2.5 py-1 text-xs font-semibold text-accent hover:bg-accent/25"
                >
                  Aplicar
                </button>
              </div>
              {localState.sleep_timer_active && (
                <button
                  type="button"
                  onClick={() => handleSleepTimer(0)}
                  className="rounded-lg border border-rose-500/30 px-2 py-1 text-xs text-rose-300 hover:bg-rose-500/15"
                >
                  Cancelar
                </button>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Sonidos ambiente offline */}
      <div className="space-y-3 rounded-2xl border border-border bg-surface p-5">
        <div>
          <h2 className="text-base font-semibold text-text-primary">Sonidos ambiente (100% offline)</h2>
          <p className="text-xs text-text-secondary">
            Generados localmente en tiempo real con Web Audio API. Pedilos por voz: "poné lluvia" o "poné fogata".
          </p>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {localState.ambient_sounds.map((amb) => {
            const active =
              localState.playing &&
              localState.source_type === "ambient" &&
              localState.source_id === amb.id;
            return (
              <button
                key={amb.id}
                type="button"
                onClick={() => (active ? handleStop() : handlePlay("ambient", amb.id))}
                className={`flex flex-col items-start gap-1.5 rounded-2xl border p-3.5 text-left transition ${
                  active
                    ? "border-active/60 bg-active/10"
                    : "border-border bg-canvas/60 hover:border-accent/60"
                }`}
              >
                <div className="flex w-full items-center justify-between">
                  <span className="flex items-center gap-2 text-sm font-semibold text-text-primary">
                    {amb.id === "rain" ? (
                      <CloudRain className="h-4 w-4 text-accent" />
                    ) : amb.id === "wind" ? (
                      <Wind className="h-4 w-4 text-accent" />
                    ) : amb.id === "fireplace" ? (
                      <Flame className="h-4 w-4 text-amber-400" />
                    ) : (
                      <Volume2 className="h-4 w-4 text-accent" />
                    )}
                    {amb.name}
                  </span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                      active ? "bg-active text-slate-950" : "bg-surface text-text-muted"
                    }`}
                  >
                    {active ? "Sonando" : "Escuchar"}
                  </span>
                </div>
                <p className="text-xs leading-relaxed text-text-secondary">{amb.description}</p>
              </button>
            );
          })}
        </div>
      </div>

      {/* Sección Radios en vivo con 3 sub-pestañas */}
      <div className="space-y-4 rounded-2xl border border-border bg-surface p-5">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/70 pb-3">
          <div className="inline-flex flex-wrap rounded-xl border border-border bg-canvas p-1">
            <button
              type="button"
              onClick={() => setSubTab("mine")}
              className={`flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                subTab === "mine"
                  ? "bg-accent text-slate-950"
                  : "text-text-secondary hover:text-text-primary"
              }`}
            >
              <Radio className="h-3.5 w-3.5" />
              Mis radios ({stations.length})
            </button>
            <button
              type="button"
              onClick={() => setSubTab("browser")}
              className={`flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                subTab === "browser"
                  ? "bg-accent text-slate-950"
                  : "text-text-secondary hover:text-text-primary"
              }`}
            >
              <Globe className="h-3.5 w-3.5" />
              Buscar en Radio Browser
            </button>
            <button
              type="button"
              onClick={() => setSubTab("manual")}
              className={`flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                subTab === "manual"
                  ? "bg-accent text-slate-950"
                  : "text-text-secondary hover:text-text-primary"
              }`}
            >
              <Plus className="h-3.5 w-3.5" />
              Agregar URL específica
            </button>
          </div>

          {subTab === "mine" && (
            <div className="flex flex-wrap items-center gap-2">
              <input
                ref={importFileRef}
                type="file"
                accept=".m3u,.m3u8,.pls,.txt"
                className="hidden"
                onChange={(e) => {
                  void handleImportM3uFile(e.target.files?.[0] || null);
                  e.target.value = "";
                }}
              />
              <button
                type="button"
                onClick={() => importFileRef.current?.click()}
                className="flex items-center gap-1.5 rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs font-medium text-text-secondary transition hover:border-accent hover:text-text-primary"
              >
                <Upload className="h-3.5 w-3.5" />
                Importar .m3u/.pls
              </button>
              <button
                type="button"
                disabled={stations.length === 0}
                onClick={() => void handleExportM3u()}
                className="flex items-center gap-1.5 rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs font-medium text-text-secondary transition hover:border-accent hover:text-text-primary disabled:opacity-40"
              >
                <Download className="h-3.5 w-3.5" />
                Exportar .m3u
              </button>
            </div>
          )}
        </div>

        {/* SUB-TAB 1: MIS RADIOS */}
        {subTab === "mine" && (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap gap-1.5">
                {(
                  [
                    ["all", "Todas"],
                    ["favorites", "Favoritas"],
                    ["radio_browser", "Radio Browser"],
                    ["manual", "Manual / M3U"],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setSavedFilter(key)}
                    className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                      savedFilter === key
                        ? "bg-accent/20 text-accent ring-1 ring-accent/40"
                        : "border border-border bg-canvas text-text-secondary hover:text-text-primary"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <input
                value={savedQuery}
                onChange={(e) => setSavedQuery(e.target.value)}
                placeholder="Filtrar por nombre o tag..."
                className="w-full rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs text-text-primary outline-none focus:border-accent sm:w-56"
              />
            </div>

            {filteredStations.length === 0 ? (
              <div className="rounded-xl border border-dashed border-border p-6 text-center text-xs text-text-muted">
                {stations.length === 0
                  ? 'Todavía no guardaste radios. Explorá "Buscar en Radio Browser" o agregá una URL manual.'
                  : "Ninguna emisora coincide con el filtro actual."}
              </div>
            ) : (
              <div className="divide-y divide-border/60 rounded-xl border border-border bg-canvas/50">
                {filteredStations.map((st) => {
                  const active =
                    localState.playing &&
                    localState.source_type === "radio" &&
                    localState.source_id === st.id;
                  const isEditing = editingId === st.id;
                  const volOffPct = Math.round((st.volume_offset ?? 1.0) * 100);

                  return (
                    <div key={st.id} className="space-y-2.5 px-4 py-3">
                      {isEditing ? (
                        <div className="grid gap-2 md:grid-cols-12">
                          <input
                            value={editName}
                            onChange={(e) => setEditName(e.target.value)}
                            placeholder="Nombre"
                            className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary md:col-span-3"
                          />
                          <input
                            value={editUrl}
                            onChange={(e) => setEditUrl(e.target.value)}
                            placeholder="URL"
                            className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary md:col-span-5"
                          />
                          <input
                            value={editTags}
                            onChange={(e) => setEditTags(e.target.value)}
                            placeholder="Tags (ej. rock, noticias)"
                            className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary md:col-span-2"
                          />
                          <div className="flex items-center justify-end gap-1.5 md:col-span-2">
                            <button
                              type="button"
                              onClick={() => handleSaveEdit(st.id)}
                              className="rounded-lg bg-accent px-2.5 py-1.5 text-xs font-semibold text-slate-950"
                            >
                              Guardar
                            </button>
                            <button
                              type="button"
                              onClick={() => setEditingId(null)}
                              className="rounded-lg border border-border p-1.5 text-text-muted hover:text-text-primary"
                            >
                              <X className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </div>
                      ) : (
                        <div className="flex flex-wrap items-center justify-between gap-3">
                          <div className="flex min-w-0 flex-1 items-center gap-3">
                            <button
                              type="button"
                              onClick={() => handleToggleFavorite(st)}
                              title={st.favorite ? "Quitar de favoritos" : "Marcar favorita"}
                              className={
                                st.favorite
                                  ? "text-amber-400"
                                  : "text-slate-600 hover:text-amber-300"
                              }
                            >
                              <Star className={`h-4 w-4 ${st.favorite ? "fill-current" : ""}`} />
                            </button>

                            {st.favicon_url && !failedLogos[st.id] ? (
                              <img
                                src={st.favicon_url}
                                alt=""
                                loading="lazy"
                                onError={() =>
                                  setFailedLogos((prev) => ({ ...prev, [st.id]: true }))
                                }
                                className="h-8 w-8 shrink-0 rounded-lg border border-border bg-surface object-cover"
                              />
                            ) : (
                              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-border bg-surface text-accent">
                                <Radio className="h-4 w-4" />
                              </div>
                            )}

                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="truncate text-sm font-semibold text-text-primary">
                                  {st.name}
                                </span>
                                {st.codec && (
                                  <span className="rounded bg-surface px-1.5 py-0.5 text-[10px] font-medium text-text-secondary">
                                    {st.codec}
                                    {st.bitrate ? ` ${st.bitrate}k` : ""}
                                  </span>
                                )}
                                {st.is_hls && (
                                  <span className="rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300">
                                    HLS
                                  </span>
                                )}
                                <span className="rounded bg-surface px-1.5 py-0.5 text-[10px] text-text-muted">
                                  {st.source === "radio_browser"
                                    ? "Radio Browser"
                                    : st.source === "m3u_import"
                                      ? "M3U"
                                      : "Manual"}
                                </span>
                              </div>
                              <p className="mt-0.5 truncate text-[11px] text-text-muted">
                                {st.tags ? `${st.tags} · ` : ""}
                                {st.url}
                              </p>
                            </div>
                          </div>

                          <div className="flex flex-wrap items-center gap-2">
                            {/* Ajuste de volumen individual */}
                            <div
                              title={`Volumen individual: ${volOffPct}%`}
                              className="flex items-center gap-1.5 rounded-lg border border-border bg-surface px-2 py-1"
                            >
                              <Volume2 className="h-3 w-3 text-text-muted" />
                              <input
                                type="range"
                                min={30}
                                max={150}
                                step={5}
                                value={volOffPct}
                                onChange={(e) =>
                                  handleStationVolumeOffset(st, Number(e.target.value) / 100)
                                }
                                className="w-16 accent-sky-500"
                              />
                              <span className="w-8 text-right font-mono text-[10px] text-text-muted">
                                {volOffPct}%
                              </span>
                            </div>

                            {st.station_uuid && (
                              <button
                                type="button"
                                disabled={refreshingId === st.id}
                                onClick={() => handleRefreshStationUrl(st)}
                                title="Actualizar URL y metadatos desde Radio Browser"
                                className="flex items-center gap-1 rounded-lg border border-border bg-surface px-2 py-1.5 text-[11px] text-text-secondary hover:border-accent hover:text-text-primary disabled:opacity-50"
                              >
                                <RefreshCw
                                  className={`h-3 w-3 ${refreshingId === st.id ? "animate-spin" : ""}`}
                                />
                                Actualizar URL
                              </button>
                            )}

                            <button
                              type="button"
                              onClick={() => handleStartEdit(st)}
                              title="Editar emisora"
                              className="rounded-lg p-1.5 text-text-muted hover:bg-surface hover:text-text-primary"
                            >
                              <Edit3 className="h-3.5 w-3.5" />
                            </button>

                            <button
                              type="button"
                              onClick={() => (active ? handleStop() : handlePlay("radio", st.id))}
                              className={`flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs font-semibold transition ${
                                active
                                  ? "bg-rose-500/20 text-rose-300 hover:bg-rose-500/30"
                                  : "bg-accent text-slate-950 hover:bg-sky-400"
                              }`}
                            >
                              {active ? (
                                <>
                                  <Square className="h-3 w-3 fill-current" />
                                  Detener
                                </>
                              ) : (
                                <>
                                  <Play className="h-3 w-3 fill-current" />
                                  Escuchar
                                </>
                              )}
                            </button>

                            <button
                              type="button"
                              onClick={() => handleDeleteStation(st)}
                              title="Eliminar emisora"
                              className="rounded-lg p-1.5 text-text-muted transition hover:bg-rose-500/15 hover:text-rose-400"
                            >
                              <Trash2 className="h-4 w-4" />
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* SUB-TAB 2: BUSCAR EN RADIO BROWSER */}
        {subTab === "browser" && (
          <div className="space-y-4">
            <div className="flex flex-wrap gap-2">
              <div className="relative min-w-[200px] flex-1">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-text-muted" />
                <input
                  value={rbQuery}
                  onChange={(e) => setRbQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") void handleBrowserSearch();
                  }}
                  placeholder="Buscar por nombre (ej. Rock & Pop, Urbana, Mitre, Aspen...)"
                  className="w-full rounded-xl border border-border bg-canvas py-2 pl-9 pr-3 text-sm text-text-primary outline-none focus:border-accent"
                />
              </div>

              <select
                value={rbCountry}
                onChange={(e) => setRbCountry(e.target.value)}
                className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary outline-none focus:border-accent"
              >
                <option value="AR">Argentina (AR)</option>
                <option value="">Todos los países</option>
                <option value="UY">Uruguay (UY)</option>
                <option value="CL">Chile (CL)</option>
                <option value="ES">España (ES)</option>
                <option value="MX">México (MX)</option>
                <option value="US">Estados Unidos (US)</option>
                <option value="GB">Reino Unido (GB)</option>
              </select>

              <button
                type="button"
                onClick={() => setRbFiltersOpen((v) => !v)}
                className={`flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-medium transition ${
                  rbFiltersOpen
                    ? "border-accent bg-accent/15 text-accent"
                    : "border-border bg-canvas text-text-secondary hover:text-text-primary"
                }`}
              >
                <SlidersHorizontal className="h-3.5 w-3.5" />
                Filtros
              </button>

              <button
                type="button"
                disabled={rbLoading}
                onClick={() => void handleBrowserSearch()}
                className="flex items-center gap-1.5 rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 transition hover:bg-sky-400 disabled:opacity-50"
              >
                <Search className="h-3.5 w-3.5" />
                {rbLoading ? "Buscando..." : "Buscar"}
              </button>
            </div>

            {/* Chips de géneros */}
            <div className="flex flex-wrap items-center gap-1.5">
              {rbTag && (
                <button
                  type="button"
                  onClick={() => {
                    setRbTag("");
                    void handleBrowserSearch({ tag: "" });
                  }}
                  className="flex items-center gap-1 rounded-full bg-rose-500/15 px-2.5 py-1 text-[11px] font-medium text-rose-300"
                >
                  <X className="h-3 w-3" />
                  Tag: {rbTag}
                </button>
              )}
              {(rbTags.length
                ? rbTags.slice(0, 14)
                : [
                    { name: "noticias", stationcount: 0 },
                    { name: "rock", stationcount: 0 },
                    { name: "pop", stationcount: 0 },
                    { name: "folklore", stationcount: 0 },
                    { name: "jazz", stationcount: 0 },
                    { name: "lofi", stationcount: 0 },
                    { name: "ambient", stationcount: 0 },
                  ]
              ).map((t) => {
                const active = rbTag === t.name;
                return (
                  <button
                    key={t.name}
                    type="button"
                    onClick={() => {
                      const next = active ? "" : t.name;
                      setRbTag(next);
                      void handleBrowserSearch({ tag: next });
                    }}
                    className={`rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                      active
                        ? "bg-accent text-slate-950"
                        : "border border-border bg-canvas text-text-secondary hover:border-accent/60 hover:text-text-primary"
                    }`}
                  >
                    #{t.name}
                  </button>
                );
              })}
            </div>

            {/* Filtros avanzados desplegables */}
            {rbFiltersOpen && (
              <div className="grid gap-3 rounded-xl border border-border bg-canvas/60 p-3.5 sm:grid-cols-2 lg:grid-cols-4">
                <div>
                  <label className="mb-1 block text-[11px] text-text-muted">Codec</label>
                  <select
                    value={rbCodec}
                    onChange={(e) => setRbCodec(e.target.value)}
                    className="w-full rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                  >
                    <option value="">Todos (MP3/AAC/OGG)</option>
                    <option value="MP3">Solo MP3</option>
                    <option value="AAC">Solo AAC</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-text-muted">Bitrate mínimo</label>
                  <select
                    value={rbBitrateMin}
                    onChange={(e) => setRbBitrateMin(Number(e.target.value))}
                    className="w-full rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                  >
                    <option value={0}>Cualquiera</option>
                    <option value={64}>64 kbps+</option>
                    <option value={128}>128 kbps+</option>
                    <option value={192}>192 kbps+</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-text-muted">Ordenar por</label>
                  <select
                    value={rbOrder}
                    onChange={(e) =>
                      setRbOrder(e.target.value as "clickcount" | "votes" | "name")
                    }
                    className="w-full rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                  >
                    <option value="clickcount">Más escuchadas</option>
                    <option value="votes">Más votadas</option>
                    <option value="name">Nombre (A-Z)</option>
                  </select>
                </div>
                <div className="flex items-center justify-between rounded-lg border border-border bg-surface px-3 py-2">
                  <span className="text-xs text-text-secondary">Incluir HLS (.m3u8)</span>
                  <ToggleSwitch
                    checked={rbIncludeHls}
                    ariaLabel="Incluir streams HLS"
                    onChange={setRbIncludeHls}
                  />
                </div>
              </div>
            )}

            {/* Resultados */}
            {rbLoading ? (
              <div className="rounded-xl border border-border bg-canvas/50 p-6 text-center text-xs text-text-muted">
                Consultando radio-browser.info...
              </div>
            ) : rbResults.length === 0 ? (
              <div className="rounded-xl border border-dashed border-border p-6 text-center text-xs text-text-muted">
                {rbSearched
                  ? "No se encontraron emisoras con esos filtros. Probá otro término o elegí 'Todos los países'."
                  : "Buscá por nombre o tocá un género (ej. #noticias, #rock) para explorar miles de radios públicas."}
              </div>
            ) : (
              <div className="divide-y divide-border/60 rounded-xl border border-border bg-canvas/50">
                {rbResults.map((item) => {
                  const previewing =
                    localState.playing &&
                    localState.source_type === "radio" &&
                    localState.url === item.url_resolved;
                  return (
                    <div
                      key={item.station_uuid || item.url_resolved}
                      className="flex flex-wrap items-center justify-between gap-3 px-4 py-3"
                    >
                      <div className="flex min-w-0 flex-1 items-center gap-3">
                        {item.favicon_url && !failedLogos[item.station_uuid] ? (
                          <img
                            src={item.favicon_url}
                            alt=""
                            loading="lazy"
                            onError={() =>
                              setFailedLogos((prev) => ({
                                ...prev,
                                [item.station_uuid]: true,
                              }))
                            }
                            className="h-9 w-9 shrink-0 rounded-lg border border-border bg-surface object-cover"
                          />
                        ) : (
                          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border bg-surface text-accent">
                            <Radio className="h-4 w-4" />
                          </div>
                        )}
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="truncate text-sm font-semibold text-text-primary">
                              {item.name}
                            </span>
                            {item.country_code && (
                              <span className="rounded bg-surface px-1.5 py-0.5 text-[10px] text-text-muted">
                                {item.country_code}
                              </span>
                            )}
                            {item.codec && (
                              <span className="rounded bg-surface px-1.5 py-0.5 text-[10px] text-text-secondary">
                                {item.codec}
                                {item.bitrate ? ` ${item.bitrate}k` : ""}
                              </span>
                            )}
                            {item.is_hls && (
                              <span className="rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300">
                                HLS
                              </span>
                            )}
                          </div>
                          <p className="mt-0.5 truncate text-[11px] text-text-muted">
                            {item.state ? `${item.state} · ` : ""}
                            {item.tags || item.country || item.url_resolved}
                          </p>
                        </div>
                      </div>

                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() =>
                            previewing ? handleStop() : handlePreviewBrowserStation(item)
                          }
                          className={`flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-medium transition ${
                            previewing
                              ? "border-rose-500/40 bg-rose-500/15 text-rose-300"
                              : "border-border bg-surface text-text-primary hover:border-accent"
                          }`}
                        >
                          {previewing ? (
                            <>
                              <Square className="h-3 w-3 fill-current" />
                              Detener
                            </>
                          ) : (
                            <>
                              <Play className="h-3 w-3 fill-current" />
                              Probar
                            </>
                          )}
                        </button>

                        <button
                          type="button"
                          disabled={item.already_saved}
                          onClick={() => handleSaveBrowserStation(item)}
                          className={`flex items-center gap-1 rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                            item.already_saved
                              ? "border border-active/40 bg-active/15 text-active"
                              : "bg-accent text-slate-950 hover:bg-sky-400"
                          }`}
                        >
                          {item.already_saved ? (
                            <>
                              <Check className="h-3.5 w-3.5" />
                              Guardada
                            </>
                          ) : (
                            <>
                              <Plus className="h-3.5 w-3.5" />
                              Agregar
                            </>
                          )}
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* SUB-TAB 3: AGREGAR URL ESPECÍFICA */}
        {subTab === "manual" && (
          <div className="space-y-4">
            <p className="text-xs text-text-secondary">
              Agregá cualquier stream directo (<code>http://</code> o <code>https://</code>, incluyendo <code>.mp3</code>, <code>.aac</code> o <code>.m3u8</code> HLS). Se conserva en tu respaldo <code>.sitgesbackup</code>.
            </p>

            <div className="grid gap-3 md:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs text-text-secondary">Nombre de la emisora</label>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Ej. Radio Urbana"
                  className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary outline-none focus:border-accent"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-text-secondary">
                  Etiquetas opcionales (separadas por coma)
                </label>
                <input
                  value={tags}
                  onChange={(e) => setTags(e.target.value)}
                  placeholder="Ej. noticias, pop, local"
                  className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary outline-none focus:border-accent"
                />
              </div>
              <div className="md:col-span-2">
                <label className="mb-1 block text-xs text-text-secondary">URL del stream</label>
                <input
                  value={url}
                  onChange={(e) => {
                    setUrl(e.target.value);
                    setTestResult(null);
                  }}
                  placeholder="https://stream.ejemplo.com/radio.mp3"
                  className="w-full rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-text-primary outline-none focus:border-accent"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <ToggleSwitch
                  checked={favorite}
                  ariaLabel="Marcar emisora como favorita"
                  onChange={setFavorite}
                />
                <span className="text-xs text-text-secondary">Marcar como favorita</span>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={testingUrl}
                  onClick={() => handleTestStream()}
                  className="rounded-xl border border-border bg-canvas px-3.5 py-2 text-xs font-medium text-text-primary transition hover:border-accent disabled:opacity-50"
                >
                  {testingUrl ? "Probando..." : "Probar stream"}
                </button>
                <button
                  type="button"
                  onClick={handleAddStation}
                  className="flex items-center gap-1.5 rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 transition hover:bg-sky-400"
                >
                  <Plus className="h-4 w-4" />
                  Guardar emisora
                </button>
              </div>
            </div>

            {testResult && (
              <div
                className={`flex items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs ${
                  testResult.ok
                    ? "border-active/40 bg-active/10 text-emerald-300"
                    : "border-rose-500/40 bg-rose-500/10 text-rose-300"
                }`}
              >
                {testResult.ok ? (
                  <CheckCircle2 className="h-4 w-4 shrink-0" />
                ) : (
                  <XCircle className="h-4 w-4 shrink-0" />
                )}
                <span>{testResult.message}</span>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
