import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  ChevronDown,
  ChevronUp,
  Cpu,
  Home,
  Lightbulb,
  Pencil,
  Play,
  Plug,
  Plus,
  Power,
  QrCode,
  Radar,
  RefreshCw,
  Sliders,
  Trash2,
  Tv,
  Upload,
  Volume1,
  Volume2,
  VolumeX,
} from "lucide-react";
import { AdvancedDeviceConfigModal } from "../components/AdvancedDeviceConfigModal";
import { TvButtonsConfigModal } from "../components/TvButtonsConfigModal";
import { ToggleSwitch } from "../components/ToggleSwitch";
import { api } from "../services/api";
import type { AdvancedDevice, TvCatalogResponse, TvRemoteConfig } from "../types/api";

interface DomoticsPageProps {
  onNotice: (message: string) => void;
  onRefreshGlobal: () => Promise<void>;
}

type DomTab = "devices" | "tv" | "others" | "wol" | "ha";

export function DomoticsPage({ onNotice, onRefreshGlobal }: DomoticsPageProps) {
  const [tab, setTab] = useState<DomTab>("devices");

  // Smart Life QR
  const [slStatus, setSlStatus] = useState<{ linked: boolean; user_code: string | null; mode_note: string } | null>(null);
  const [slUserCode, setSlUserCode] = useState("");
  const [slQrSvg, setSlQrSvg] = useState<string | null>(null);
  const [slQrToken, setSlQrToken] = useState<string | null>(null);
  const [slBusy, setSlBusy] = useState(false);

  // Tuya Avanzado (plegable) + edición
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [editingTuyaId, setEditingTuyaId] = useState<string | null>(null);
  const [tuyaDevices, setTuyaDevices] = useState<Array<Record<string, unknown>>>([]);
  const [sonoffDevices, setSonoffDevices] = useState<Array<Record<string, unknown>>>([]);
  const [scanning, setScanning] = useState(false);
  const [scanResults, setScanResults] = useState<Array<Record<string, unknown>>>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [tuyaForm, setTuyaForm] = useState({
    name: "",
    device_id: "",
    ip: "",
    local_key: "",
    version: "3.3",
    device_type: "light",
    power_code: "",
    aliases: "",
    favorite: true,
  });

  const [sonoffForm, setSonoffForm] = useState({
    name: "",
    ip: "",
    port: "8081",
    device_id: "",
    aliases: "",
    favorite: true,
  });

  // Otros dispositivos (avanzados)
  const [advancedDevices, setAdvancedDevices] = useState<AdvancedDevice[]>([]);
  const [loadingAdvanced, setLoadingAdvanced] = useState(false);
  const [configuringDevice, setConfiguringDevice] = useState<AdvancedDevice | null>(null);
  const [savingPinKey, setSavingPinKey] = useState<string | null>(null);

  // Android TV
  const [tvs, setTvs] = useState<Array<Record<string, unknown>>>([]);
  const [tvCatalog, setTvCatalog] = useState<TvCatalogResponse | null>(null);
  const [configuringTv, setConfiguringTv] = useState<Record<string, unknown> | null>(null);
  const [numpadOpenByTv, setNumpadOpenByTv] = useState<Record<string, boolean>>({});
  const [tvForm, setTvForm] = useState({ name: "TV Living", ip: "", mac: "", aliases: "tele, televisor" });
  const [pinDrafts, setPinDrafts] = useState<Record<string, string>>({});

  // Wake-on-LAN
  const [wolDevices, setWolDevices] = useState<Array<Record<string, unknown>>>([]);
  const [wolForm, setWolForm] = useState({ name: "", mac: "", broadcast: "255.255.255.255", aliases: "" });

  // Home Assistant
  const [haConfig, setHaConfig] = useState<{ url: string; has_token: boolean; entities_count: number } | null>(null);
  const [haUrl, setHaUrl] = useState("");
  const [haToken, setHaToken] = useState("");
  const [haEntities, setHaEntities] = useState<Array<Record<string, unknown>>>([]);
  const [haDisabled, setHaDisabled] = useState(false);

  const loadAll = useCallback(async () => {
    try {
      const [tRes, sRes, tvRes, wRes, slRes, advRes, catRes] = await Promise.all([
        api.listTuyaDevices().catch(() => ({ devices: [] })),
        api.listSonoffDevices().catch(() => ({ devices: [] })),
        api.listAndroidTvs().catch(() => ({ tvs: [] })),
        api.listWolDevices().catch(() => ({ devices: [] })),
        api.smartlifeStatus().catch(() => null),
        api.listAdvancedDevices(false, false).catch(() => ({ devices: [] })),
        api.getAndroidTvCatalog().catch(() => null),
      ]);
      setTuyaDevices(tRes.devices);
      setSonoffDevices(sRes.devices);
      setTvs(tvRes.tvs);
      setWolDevices(wRes.devices);
      setSlStatus(slRes);
      setAdvancedDevices(advRes.devices);
      if (catRes) setTvCatalog(catRes);
    } catch {
      // ignore
    }

    try {
      const fx = await api.listFixtures();
      const haEnabled = fx.fixtures.some((f) => f.id === "home_assistant" && f.enabled);
      if (!haEnabled) {
        setHaDisabled(true);
      } else {
        const [cfg, ents] = await Promise.all([api.getHaConfig(), api.listHaEntities()]);
        setHaDisabled(false);
        setHaConfig(cfg);
        setHaUrl(cfg.url);
        setHaEntities(ents.entities);
      }
    } catch {
      setHaDisabled(true);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const splitAliases = (raw: string) =>
    raw
      .split(",")
      .map((s) => s.trim().toLowerCase())
      .filter(Boolean);

  const resetTuyaForm = () => {
    setEditingTuyaId(null);
    setTuyaForm({
      name: "",
      device_id: "",
      ip: "",
      local_key: "",
      version: "3.3",
      device_type: "light",
      power_code: "",
      aliases: "",
      favorite: true,
    });
  };

  const handleImportDevicesJson = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const parsed = JSON.parse(await file.text());
      const arr = Array.isArray(parsed) ? parsed : parsed.devices || [];
      const res = await api.importTuyaJson(arr);
      onNotice(`Importados ${res.imported} dispositivo(s) desde ${file.name}.`);
      await loadAll();
      await onRefreshGlobal();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "Archivo JSON inválido.");
    } finally {
      e.target.value = "";
    }
  };

  return (
    <div className="mx-auto max-w-6xl space-y-5 pb-8">
      <div>
        <h1 className="text-2xl font-bold text-text-primary">Domótica nativa</h1>
        <p className="mt-1 text-sm text-text-secondary">
          Vinculá tu cuenta Smart Life por QR o configurá control 100% local en LAN. Todas las claves se guardan cifradas en el almacén de credenciales de Windows.
        </p>
      </div>

      {/* Sub-pestañas */}
      <div className="flex flex-wrap gap-2 rounded-2xl border border-border bg-surface p-2">
        {[
          { id: "devices" as DomTab, label: "Dispositivos (Smart Life / Sonoff)", icon: Lightbulb },
          { id: "tv" as DomTab, label: "Smart TV (Android TV / TCL)", icon: Tv },
          { id: "others" as DomTab, label: "Otros dispositivos", icon: Cpu },
          { id: "wol" as DomTab, label: "Wake-on-LAN", icon: Power },
          { id: "ha" as DomTab, label: "Home Assistant (Opcional)", icon: Home },
        ].map((t) => {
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

      {/* TAB 1: Smart Life QR + Avanzado LAN + Sonoff */}
      {tab === "devices" && (
        <div className="space-y-6">
          {/* Opción principal: Vincular cuenta Smart Life (QR) */}
          <section className="rounded-2xl border border-border bg-surface p-6 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2">
                  <QrCode className="h-5 w-5 text-accent" />
                  <h2 className="text-lg font-semibold text-text-primary">
                    Vincular cuenta Smart Life (QR)
                  </h2>
                  {slStatus?.linked && (
                    <span className="rounded-md bg-active/20 px-2 py-0.5 text-[11px] font-semibold text-active">
                      Vinculada ({slStatus.user_code})
                    </span>
                  )}
                </div>
                <p className="mt-1 text-xs text-text-muted">
                  Sin cuenta de desarrollador. En la app <strong>Smart Life</strong> andá a{" "}
                  <span className="text-text-secondary">Yo → Ajustes → Cuenta y seguridad → Código de usuario</span>, pegalo acá y escaneá el QR.
                </p>
                <p className="mt-1 text-[11px] text-amber-300/90">
                  Nota: la vinculación QR importa nombres reales y controla dispositivos vía nube Smart Life (no expone claves locales LAN). Para control 100% sin internet usá la sección Avanzado abajo.
                </p>
              </div>
              {slStatus?.linked && (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={slBusy}
                    onClick={async () => {
                      setSlBusy(true);
                      try {
                        const res = await api.smartlifeRefresh();
                        if (res.ok) {
                          if (res.devices) setTuyaDevices(res.devices);
                          await onRefreshGlobal();
                          onNotice("Estados actualizados desde Smart Life.");
                        } else {
                          onNotice(res.error || "No se pudieron actualizar los estados.");
                        }
                      } finally {
                        setSlBusy(false);
                      }
                    }}
                    className="flex items-center gap-1.5 rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs font-medium text-text-secondary hover:border-accent hover:text-text-primary disabled:opacity-50"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${slBusy ? "animate-spin" : ""}`} />
                    <span>Actualizar estados</span>
                  </button>
                  <button
                    type="button"
                    disabled={slBusy}
                    onClick={async () => {
                      setSlBusy(true);
                      try {
                        const res = await api.smartlifeSync();
                        if (res.ok) {
                          if (res.devices) setTuyaDevices(res.devices);
                          await loadAll();
                          await onRefreshGlobal();
                          onNotice(`Sincronización completa: ${res.imported ?? 0} dispositivo(s) nuevo(s).`);
                        } else {
                          onNotice(res.error || "No se pudo sincronizar con Smart Life.");
                        }
                      } finally {
                        setSlBusy(false);
                      }
                    }}
                    className="flex items-center gap-1.5 rounded-xl border border-accent/50 bg-accent/15 px-3 py-1.5 text-xs font-semibold text-accent hover:bg-accent/25 disabled:opacity-50"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    <span>Sincronizar / Importar</span>
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      await api.smartlifeUnlink();
                      setSlQrSvg(null);
                      setSlQrToken(null);
                      await loadAll();
                      onNotice("Cuenta Smart Life desvinculada.");
                    }}
                    className="rounded-xl border border-border bg-canvas px-3 py-1.5 text-xs text-rose-300 hover:border-rose-500/50"
                  >
                    Desvincular
                  </button>
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <input
                placeholder="Código de usuario de Smart Life (ej. az172...)"
                value={slUserCode}
                onChange={(e) => setSlUserCode(e.target.value)}
                className="min-w-[260px] flex-1 rounded-xl border border-border bg-canvas px-3.5 py-2.5 text-sm text-text-primary outline-none focus:border-accent"
              />
              <button
                type="button"
                disabled={slBusy}
                onClick={async () => {
                  if (!slUserCode.trim()) {
                    onNotice("Ingresá tu Código de usuario de Smart Life.");
                    return;
                  }
                  setSlBusy(true);
                  try {
                    const res = await api.smartlifeQrStart(slUserCode.trim());
                    if (res.ok && res.qr_svg && res.token) {
                      setSlQrSvg(res.qr_svg);
                      setSlQrToken(res.token);
                      onNotice(res.message || "QR generado. Escanealo desde Smart Life.");
                    } else {
                      onNotice(res.error || "No se pudo generar el QR.");
                    }
                  } finally {
                    setSlBusy(false);
                  }
                }}
                className="rounded-xl bg-accent px-4 py-2.5 text-xs font-semibold text-slate-950 hover:bg-accent-hover disabled:opacity-50"
              >
                {slBusy ? "Generando QR..." : "Generar código QR"}
              </button>
            </div>

            {slQrSvg && slQrToken && (
              <div className="flex flex-wrap items-center gap-5 rounded-xl border border-accent/40 bg-canvas/80 p-4">
                <div
                  className="h-44 w-44 rounded-xl bg-white p-2 [&>svg]:h-full [&>svg]:w-full"
                  dangerouslySetInnerHTML={{ __html: slQrSvg }}
                />
                <div className="flex-1 space-y-2 text-xs">
                  <p className="font-semibold text-text-primary">
                    1. Abrí Smart Life en tu celular → tocá <strong>+</strong> (arriba a la derecha) → <strong>Escanear</strong>.
                  </p>
                  <p className="text-text-secondary">
                    2. Confirmá el inicio de sesión en la app (es normal que Smart Life muestre{" "}
                    <strong>&ldquo;Home Assistant&rdquo;</strong> al confirmar, por el identificador público del SDK) y luego tocá el botón de abajo para importar tus dispositivos.
                  </p>
                  <button
                    type="button"
                    disabled={slBusy}
                    onClick={async () => {
                      setSlBusy(true);
                      try {
                        const res = await api.smartlifeQrPoll(slQrToken, slUserCode.trim());
                        if (res.ok && res.linked) {
                          setSlQrSvg(null);
                          setSlQrToken(null);
                          await loadAll();
                          await onRefreshGlobal();
                          onNotice(`Cuenta vinculada. Se importaron ${res.imported ?? 0} dispositivo(s).`);
                        } else {
                          onNotice(res.message || res.error || "Todavía no se confirmó el escaneo.");
                        }
                      } finally {
                        setSlBusy(false);
                      }
                    }}
                    className="rounded-xl bg-active px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
                  >
                    Ya lo escaneé · Importar dispositivos
                  </button>
                </div>
              </div>
            )}

            {/* Lista de dispositivos Tuya / Smart Life */}
            {tuyaDevices.length > 0 && (
              <div className="grid grid-cols-1 gap-3 pt-2 md:grid-cols-2">
                {tuyaDevices.map((d) => {
                  const id = String(d.id);
                  const isCloud = d.control_mode === "smartlife_cloud";
                  const isVacuum =
                    String(d.category || "").toLowerCase() === "sd" ||
                    String(d.device_type || "").toLowerCase() === "vacuum" ||
                    Boolean(d.is_vacuum);
                  const supportsPower = !isVacuum && d.supports_power !== false;
                  const isOn = typeof d.is_on === "boolean" ? d.is_on : null;
                  const online = typeof d.online === "boolean" ? d.online : null;

                  const stateBadge = isVacuum
                    ? { text: "Aspiradora Robot", cls: "bg-accent/20 text-accent" }
                    : !supportsPower
                      ? { text: "IR / Sensor", cls: "bg-surface text-text-muted" }
                      : online === false
                        ? { text: "Offline", cls: "bg-surface text-text-muted" }
                        : isOn === true
                          ? { text: "Encendido", cls: "bg-active/20 text-active" }
                          : isOn === false
                            ? { text: "Apagado", cls: "bg-rose-500/15 text-rose-300" }
                            : { text: "Sin estado", cls: "bg-surface text-text-muted" };

                  return (
                    <div key={id} className="flex items-center justify-between gap-2 rounded-xl border border-border bg-canvas/70 p-4">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <p className="truncate text-sm font-semibold text-text-primary">{String(d.name)}</p>
                          <span className={`shrink-0 rounded-md px-2 py-0.5 text-[10px] font-semibold ${stateBadge.cls}`}>
                            {stateBadge.text}
                          </span>
                        </div>
                        <p className="mt-0.5 truncate text-[11px] text-text-muted">
                          {isCloud
                            ? `Nube Smart Life · ${String(d.category || "dispositivo")}${d.power_code ? ` · ${String(d.power_code)}` : ""}${online === true ? " · Online" : online === false ? " · Offline" : ""}`
                            : `${String(d.ip)} · v${String(d.version)} · ${d.has_local_key ? "Clave local guardada" : "Sin clave local"}`}
                        </p>
                      </div>
                      <div className="flex shrink-0 items-center gap-1.5">
                        {supportsPower && (
                          <>
                            <button
                              type="button"
                              onClick={async () => {
                                const r = await api.tuyaPower(id, true);
                                if (r.ok) {
                                  setTuyaDevices((prev) =>
                                    prev.map((item) => (String(item.id) === id ? { ...item, is_on: true } : item))
                                  );
                                  onNotice(`Encendido: ${d.name}`);
                                  await onRefreshGlobal();
                                } else {
                                  onNotice(r.error || `Error encendiendo ${d.name}.`);
                                }
                              }}
                              className={`rounded-lg px-2.5 py-1.5 text-xs font-semibold transition ${
                                isOn === true
                                  ? "bg-active text-slate-950 shadow-sm"
                                  : "border border-border bg-surface text-text-secondary hover:border-active/60 hover:text-active"
                              }`}
                            >
                              ON
                            </button>
                            <button
                              type="button"
                              onClick={async () => {
                                const r = await api.tuyaPower(id, false);
                                if (r.ok) {
                                  setTuyaDevices((prev) =>
                                    prev.map((item) => (String(item.id) === id ? { ...item, is_on: false } : item))
                                  );
                                  onNotice(`Apagado: ${d.name}`);
                                  await onRefreshGlobal();
                                } else {
                                  onNotice(r.error || `Error apagando ${d.name}.`);
                                }
                              }}
                              className={`rounded-lg px-2.5 py-1.5 text-xs font-semibold transition ${
                                isOn === false
                                  ? "border border-rose-500/40 bg-rose-500/20 text-rose-200"
                                  : "border border-border bg-surface text-text-secondary hover:text-text-primary"
                              }`}
                            >
                              OFF
                            </button>
                          </>
                        )}
                        <button
                          type="button"
                          title="Editar dispositivo"
                          onClick={() => {
                            setEditingTuyaId(id);
                            setAdvancedOpen(true);
                            setTuyaForm({
                              name: String(d.name || ""),
                              device_id: String(d.device_id || ""),
                              ip: String(d.ip || ""),
                              local_key: "",
                              version: String(d.version || "3.3"),
                              device_type: String(d.device_type || "light"),
                              power_code: String(d.power_code || ""),
                              aliases: Array.isArray(d.aliases) ? (d.aliases as string[]).join(", ") : "",
                              favorite: Boolean(d.favorite),
                            });
                          }}
                          className="rounded-lg p-1.5 text-accent hover:bg-surface"
                        >
                          <Pencil className="h-4 w-4" />
                        </button>
                        <button
                          type="button"
                          title="Eliminar"
                          onClick={async () => {
                            await api.deleteTuyaDevice(id);
                            if (editingTuyaId === id) resetTuyaForm();
                            await loadAll();
                            await onRefreshGlobal();
                          }}
                          className="rounded-lg p-1.5 text-text-muted hover:text-rose-400"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {/* Sección plegable: Avanzado (control 100% local / sin nube) */}
            <div className="rounded-xl border border-border bg-canvas/50">
              <button
                type="button"
                onClick={() => setAdvancedOpen((prev) => !prev)}
                className="flex w-full items-center justify-between px-4 py-3 text-left text-xs font-semibold text-text-secondary hover:text-text-primary"
              >
                <span>
                  Avanzado (control 100% local / sin nube · Escáner LAN, edición manual e importar devices.json)
                </span>
                {advancedOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
              </button>

              {advancedOpen && (
                <div className="space-y-4 border-t border-border p-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={scanning}
                      onClick={async () => {
                        setScanning(true);
                        try {
                          const res = await api.tuyaScan();
                          setScanResults(res.found || []);
                          onNotice(
                            res.ok
                              ? `Escaneo finalizado: ${res.found.length} dispositivo(s) encontrado(s).`
                              : res.error || "No se pudo escanear la red."
                          );
                        } finally {
                          setScanning(false);
                        }
                      }}
                      className="flex items-center gap-2 rounded-xl border border-border bg-surface px-3.5 py-2 text-xs font-medium text-accent hover:border-accent disabled:opacity-50"
                    >
                      <Radar className="h-4 w-4" />
                      <span>{scanning ? "Escaneando LAN..." : "Escanear red local"}</span>
                    </button>

                    <input
                      ref={fileInputRef}
                      type="file"
                      accept=".json"
                      onChange={handleImportDevicesJson}
                      className="hidden"
                    />
                    <button
                      type="button"
                      onClick={() => fileInputRef.current?.click()}
                      className="flex items-center gap-2 rounded-xl border border-border bg-surface px-3.5 py-2 text-xs font-medium text-text-secondary hover:border-accent hover:text-text-primary"
                    >
                      <Upload className="h-4 w-4" />
                      <span>Importar devices.json</span>
                    </button>
                  </div>

                  {scanResults.length > 0 && (
                    <div className="rounded-xl border border-accent/30 bg-surface p-3 text-xs space-y-1.5">
                      <p className="font-semibold text-accent">Dispositivos detectados en LAN:</p>
                      {scanResults.map((item, i) => {
                        const rawVer = String(item.version || "3.3");
                        const normalizedVer = ["3.1", "3.3", "3.4", "3.5"].includes(rawVer) ? rawVer : "3.3";
                        return (
                          <div key={i} className="flex items-center justify-between gap-2">
                            <span className="text-text-secondary">
                              IP: <code>{String(item.ip)}</code> · ID: <code>{String(item.device_id)}</code> · v{rawVer}
                            </span>
                            <button
                              type="button"
                              onClick={() => {
                                setEditingTuyaId(null);
                                setTuyaForm((prev) => ({
                                  ...prev,
                                  ip: String(item.ip || ""),
                                  device_id: String(item.device_id || ""),
                                  version: normalizedVer,
                                }));
                              }}
                              className="rounded bg-accent/20 px-2 py-0.5 text-accent hover:bg-accent/30"
                            >
                              Usar datos (v{normalizedVer})
                            </button>
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {/* Formulario alta / edición Tuya */}
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                    <input
                      placeholder="Nombre (ej. Luz del living)"
                      value={tuyaForm.name}
                      onChange={(e) => setTuyaForm({ ...tuyaForm, name: e.target.value })}
                      className="rounded-xl border border-border bg-surface px-3 py-2 text-xs text-text-primary"
                    />
                    <input
                      placeholder="Device ID"
                      value={tuyaForm.device_id}
                      onChange={(e) => setTuyaForm({ ...tuyaForm, device_id: e.target.value })}
                      className="rounded-xl border border-border bg-surface px-3 py-2 text-xs text-text-primary"
                    />
                    <input
                      placeholder="IP local (ej. 192.168.1.50)"
                      value={tuyaForm.ip}
                      onChange={(e) => setTuyaForm({ ...tuyaForm, ip: e.target.value })}
                      className="rounded-xl border border-border bg-surface px-3 py-2 text-xs text-text-primary"
                    />
                    <input
                      type="password"
                      placeholder={editingTuyaId ? "Nueva clave local (dejar vacío para mantener)" : "Clave local (se guarda en Windows)"}
                      value={tuyaForm.local_key}
                      onChange={(e) => setTuyaForm({ ...tuyaForm, local_key: e.target.value })}
                      className="rounded-xl border border-border bg-surface px-3 py-2 text-xs text-text-primary"
                    />
                    <div className="flex gap-2">
                      <select
                        value={tuyaForm.version}
                        onChange={(e) => setTuyaForm({ ...tuyaForm, version: e.target.value })}
                        className="flex-1 rounded-xl border border-border bg-surface px-3 py-2 text-xs text-text-primary"
                      >
                        <option value="3.1">Protocolo 3.1</option>
                        <option value="3.3">Protocolo 3.3</option>
                        <option value="3.4">Protocolo 3.4</option>
                        <option value="3.5">Protocolo 3.5</option>
                      </select>
                      <select
                        value={tuyaForm.device_type}
                        onChange={(e) => setTuyaForm({ ...tuyaForm, device_type: e.target.value })}
                        className="flex-1 rounded-xl border border-border bg-surface px-3 py-2 text-xs text-text-primary"
                      >
                        <option value="light">Luz</option>
                        <option value="plug">Enchufe</option>
                        <option value="switch">Interruptor</option>
                        <option value="other">Otro</option>
                      </select>
                    </div>
                    <input
                      placeholder="Alias de voz (separados por coma)"
                      value={tuyaForm.aliases}
                      onChange={(e) => setTuyaForm({ ...tuyaForm, aliases: e.target.value })}
                      className="rounded-xl border border-border bg-surface px-3 py-2 text-xs text-text-primary"
                    />
                    {editingTuyaId && (
                      <input
                        placeholder="Código encendido nube (ej. switch_1, switch_led)"
                        value={tuyaForm.power_code}
                        onChange={(e) => setTuyaForm({ ...tuyaForm, power_code: e.target.value })}
                        className="rounded-xl border border-border bg-surface px-3 py-2 text-xs text-text-primary"
                      />
                    )}
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div
                      onClick={() => setTuyaForm((prev) => ({ ...prev, favorite: !prev.favorite }))}
                      className="flex cursor-pointer items-center gap-2.5 text-xs text-text-secondary"
                    >
                      <ToggleSwitch
                        checked={tuyaForm.favorite}
                        onChange={(next) => setTuyaForm((prev) => ({ ...prev, favorite: next }))}
                        size="sm"
                        ariaLabel="Mostrar en Domótica rápida"
                      />
                      <span>Mostrar en Domótica rápida (Inicio)</span>
                    </div>
                    <div className="flex items-center gap-2">
                      {editingTuyaId && (
                        <button
                          type="button"
                          onClick={resetTuyaForm}
                          className="rounded-xl border border-border bg-surface px-3 py-2 text-xs text-text-secondary"
                        >
                          Cancelar edición
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={async () => {
                          if (!tuyaForm.name || !tuyaForm.device_id) {
                            onNotice("Completá nombre y Device ID.");
                            return;
                          }
                          const payload: Record<string, unknown> = {
                            name: tuyaForm.name,
                            device_id: tuyaForm.device_id,
                            ip: tuyaForm.ip,
                            version: tuyaForm.version,
                            device_type: tuyaForm.device_type,
                            aliases: splitAliases(tuyaForm.aliases),
                            favorite: tuyaForm.favorite,
                          };
                          if (tuyaForm.local_key.trim()) {
                            payload.local_key = tuyaForm.local_key.trim();
                          }
                          if (tuyaForm.power_code.trim()) {
                            payload.power_code = tuyaForm.power_code.trim();
                          }
                          if (editingTuyaId) {
                            await api.updateTuyaDevice(editingTuyaId, payload);
                            onNotice("Dispositivo Tuya actualizado.");
                          } else {
                            if (!tuyaForm.ip) {
                              onNotice("Completá la IP local para un dispositivo LAN.");
                              return;
                            }
                            await api.createTuyaDevice(payload);
                            onNotice("Dispositivo Tuya agregado.");
                          }
                          resetTuyaForm();
                          await loadAll();
                          await onRefreshGlobal();
                        }}
                        className="flex items-center gap-1.5 rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
                      >
                        <Plus className="h-4 w-4" />
                        <span>{editingTuyaId ? "Guardar cambios" : "Agregar Tuya local"}</span>
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </section>

          {/* Sonoff LAN */}
          <section className="rounded-2xl border border-border bg-surface p-6 space-y-4">
            <div>
              <h2 className="text-lg font-semibold text-text-primary">Sonoff LAN / Modo DIY</h2>
              <p className="text-xs text-text-muted">
                Compatible con dispositivos Sonoff con Modo DIY habilitado en red local (puerto 8081).
              </p>
            </div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
              <input
                placeholder="Nombre (ej. Velador)"
                value={sonoffForm.name}
                onChange={(e) => setSonoffForm({ ...sonoffForm, name: e.target.value })}
                className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
              />
              <input
                placeholder="IP local"
                value={sonoffForm.ip}
                onChange={(e) => setSonoffForm({ ...sonoffForm, ip: e.target.value })}
                className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
              />
              <input
                placeholder="Alias de voz (coma)"
                value={sonoffForm.aliases}
                onChange={(e) => setSonoffForm({ ...sonoffForm, aliases: e.target.value })}
                className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
              />
              <button
                type="button"
                onClick={async () => {
                  if (!sonoffForm.name || !sonoffForm.ip) {
                    onNotice("Completá nombre e IP de Sonoff.");
                    return;
                  }
                  await api.createSonoffDevice({
                    name: sonoffForm.name,
                    ip: sonoffForm.ip,
                    port: Number(sonoffForm.port) || 8081,
                    device_id: sonoffForm.device_id,
                    aliases: splitAliases(sonoffForm.aliases),
                    favorite: sonoffForm.favorite,
                  });
                  setSonoffForm({ name: "", ip: "", port: "8081", device_id: "", aliases: "", favorite: true });
                  await loadAll();
                  await onRefreshGlobal();
                  onNotice("Dispositivo Sonoff agregado.");
                }}
                className="flex items-center justify-center gap-1.5 rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
              >
                <Plug className="h-4 w-4" />
                <span>Agregar Sonoff</span>
              </button>
            </div>

            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {sonoffDevices.map((d) => (
                <div key={String(d.id)} className="flex items-center justify-between rounded-xl border border-border bg-canvas/70 p-4">
                  <div>
                    <p className="text-sm font-semibold text-text-primary">{String(d.name)}</p>
                    <p className="text-[11px] text-text-muted">{String(d.ip)}:{String(d.port)}</p>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={async () => {
                        const r = await api.sonoffPower(String(d.id), true);
                        onNotice(r.ok ? `Encendido: ${d.name}` : r.error || "Error de conexión.");
                      }}
                      className="rounded-lg bg-active/20 px-2.5 py-1.5 text-xs font-semibold text-active"
                    >
                      ON
                    </button>
                    <button
                      type="button"
                      onClick={async () => {
                        const r = await api.sonoffPower(String(d.id), false);
                        onNotice(r.ok ? `Apagado: ${d.name}` : r.error || "Error de conexión.");
                      }}
                      className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs font-semibold text-text-secondary"
                    >
                      OFF
                    </button>
                    <button
                      type="button"
                      onClick={async () => {
                        await api.deleteSonoffDevice(String(d.id));
                        await loadAll();
                        await onRefreshGlobal();
                      }}
                      className="rounded-lg p-1.5 text-text-muted hover:text-rose-400"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </section>
        </div>
      )}

      {/* TAB 2: Smart TV Android TV / TCL con D-pad en cruz */}
      {tab === "tv" && (
        <section className="rounded-2xl border border-border bg-surface p-6 space-y-5">
          <div>
            <h2 className="text-lg font-semibold text-text-primary">Android TV / Google TV / TCL</h2>
            <p className="text-xs text-text-muted">
              Agregá la IP local de tu TV y vinculala con el código PIN que aparece en pantalla.
            </p>
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
            <input
              placeholder="Nombre (ej. TV Living)"
              value={tvForm.name}
              onChange={(e) => setTvForm({ ...tvForm, name: e.target.value })}
              className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
            />
            <input
              placeholder="IP de la TV"
              value={tvForm.ip}
              onChange={(e) => setTvForm({ ...tvForm, ip: e.target.value })}
              className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
            />
            <input
              placeholder="MAC opcional (para encendido WoL)"
              value={tvForm.mac}
              onChange={(e) => setTvForm({ ...tvForm, mac: e.target.value })}
              className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
            />
            <button
              type="button"
              onClick={async () => {
                if (!tvForm.name || !tvForm.ip) {
                  onNotice("Completá nombre e IP de la TV.");
                  return;
                }
                await api.createAndroidTv({
                  name: tvForm.name,
                  ip: tvForm.ip,
                  mac: tvForm.mac,
                  aliases: splitAliases(tvForm.aliases),
                });
                setTvForm({ name: "TV Living", ip: "", mac: "", aliases: "tele, televisor" });
                await loadAll();
                onNotice("Smart TV agregada.");
              }}
              className="rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
            >
              Agregar TV
            </button>
          </div>

          <div className="space-y-4">
            {tvs.map((tv) => {
              const id = String(tv.id);
              const sendKey = async (key: string) => {
                const r = await api.androidTvKey(id, key);
                if (!r.ok && r.error) onNotice(r.error);
              };
              return (
                <div key={id} className="rounded-xl border border-border bg-canvas/70 p-5 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="text-base font-semibold text-text-primary">{String(tv.name)}</p>
                      <p className="text-xs text-text-muted">
                        IP: {String(tv.ip)} · {tv.paired ? "Emparejada" : "Sin emparejar"}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={async () => {
                          const r = await api.androidTvPairStart(id);
                          onNotice(r.ok ? r.message || "PIN en pantalla de la TV." : r.error || "No se pudo iniciar.");
                        }}
                        className="rounded-lg border border-accent/50 bg-accent/10 px-3 py-1.5 text-xs font-medium text-accent"
                      >
                        Pedir PIN en TV
                      </button>
                      <input
                        placeholder="PIN"
                        value={pinDrafts[id] || ""}
                        onChange={(e) => setPinDrafts({ ...pinDrafts, [id]: e.target.value })}
                        className="w-24 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary"
                      />
                      <button
                        type="button"
                        onClick={async () => {
                          const r = await api.androidTvPairFinish(id, pinDrafts[id] || "");
                          onNotice(r.ok ? "TV emparejada." : r.error || "PIN inválido.");
                          await loadAll();
                        }}
                        className="rounded-lg bg-active px-3 py-1.5 text-xs font-semibold text-slate-950"
                      >
                        Vincular
                      </button>
                      <button
                        type="button"
                        onClick={() => setConfiguringTv(tv)}
                        className="flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs font-medium text-text-primary hover:border-accent/60 hover:text-accent"
                      >
                        <Sliders className="h-3.5 w-3.5" />
                        <span>Configurar botones</span>
                      </button>
                      <button
                        type="button"
                        onClick={async () => {
                          await api.deleteAndroidTv(id);
                          await loadAll();
                        }}
                        className="rounded-lg p-1.5 text-text-muted hover:text-rose-400"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>

                  {/* Control remoto visual: D-pad en cruz + controles secundarios agrupados al costado */}
                  <div className="flex flex-wrap items-center gap-8 border-t border-border pt-4">
                    {/* D-pad en cruz 3x3 */}
                    <div className="grid grid-cols-3 gap-2">
                      <div />
                      <button
                        type="button"
                        onClick={() => sendKey("DPAD_UP")}
                        title="Arriba"
                        className="flex h-12 w-12 items-center justify-center rounded-xl border border-border bg-surface text-text-primary transition hover:border-accent hover:bg-surface-elevated"
                      >
                        <ArrowUp className="h-5 w-5" />
                      </button>
                      <div />

                      <button
                        type="button"
                        onClick={() => sendKey("DPAD_LEFT")}
                        title="Izquierda"
                        className="flex h-12 w-12 items-center justify-center rounded-xl border border-border bg-surface text-text-primary transition hover:border-accent hover:bg-surface-elevated"
                      >
                        <ArrowLeft className="h-5 w-5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => sendKey("DPAD_CENTER")}
                        title="OK / Seleccionar"
                        className="flex h-12 w-12 items-center justify-center rounded-xl bg-accent text-xs font-bold text-slate-950 transition hover:bg-accent-hover"
                      >
                        OK
                      </button>
                      <button
                        type="button"
                        onClick={() => sendKey("DPAD_RIGHT")}
                        title="Derecha"
                        className="flex h-12 w-12 items-center justify-center rounded-xl border border-border bg-surface text-text-primary transition hover:border-accent hover:bg-surface-elevated"
                      >
                        <ArrowRight className="h-5 w-5" />
                      </button>

                      <div />
                      <button
                        type="button"
                        onClick={() => sendKey("DPAD_DOWN")}
                        title="Abajo"
                        className="flex h-12 w-12 items-center justify-center rounded-xl border border-border bg-surface text-text-primary transition hover:border-accent hover:bg-surface-elevated"
                      >
                        <ArrowDown className="h-5 w-5" />
                      </button>
                      <div />
                    </div>

                    {/* Botones secundarios ordenados */}
                    <div className="flex flex-1 flex-col gap-3 min-w-[240px]">
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() => sendKey("POWER")}
                          className="flex items-center gap-2 rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs font-semibold text-rose-200 hover:bg-rose-500/20"
                        >
                          <Power className="h-4 w-4" />
                          <span>Encender / Apagar</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => sendKey("MEDIA_PLAY_PAUSE")}
                          className="flex items-center gap-2 rounded-xl border border-border bg-surface px-4 py-2.5 text-xs font-medium text-text-primary hover:border-accent"
                        >
                          <Play className="h-4 w-4 text-accent" />
                          <span>Play / Pausa</span>
                        </button>
                      </div>

                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() => sendKey("VOLUME_DOWN")}
                          className="flex items-center gap-1.5 rounded-xl border border-border bg-surface px-3.5 py-2 text-xs text-text-secondary hover:border-accent hover:text-text-primary"
                        >
                          <Volume1 className="h-4 w-4" />
                          <span>Vol -</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => sendKey("VOLUME_UP")}
                          className="flex items-center gap-1.5 rounded-xl border border-border bg-surface px-3.5 py-2 text-xs text-text-secondary hover:border-accent hover:text-text-primary"
                        >
                          <Volume2 className="h-4 w-4" />
                          <span>Vol +</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => sendKey("VOLUME_MUTE")}
                          className="flex items-center gap-1.5 rounded-xl border border-border bg-surface px-3.5 py-2 text-xs text-text-secondary hover:border-accent hover:text-text-primary"
                        >
                          <VolumeX className="h-4 w-4" />
                          <span>Silenciar</span>
                        </button>
                      </div>

                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() => sendKey("BACK")}
                          className="flex items-center gap-1.5 rounded-xl border border-border bg-surface px-4 py-2 text-xs text-text-secondary hover:border-accent hover:text-text-primary"
                        >
                          <ArrowLeft className="h-3.5 w-3.5" />
                          <span>Atrás</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => sendKey("HOME")}
                          className="flex items-center gap-1.5 rounded-xl border border-border bg-surface px-4 py-2 text-xs text-text-secondary hover:border-accent hover:text-text-primary"
                        >
                          <Home className="h-3.5 w-3.5" />
                          <span>Inicio</span>
                        </button>
                      </div>

                      {/* Botones extra configurados + panel desplegable 123 / Colores + atajos de apps */}
                      {(() => {
                        const rc = (tv.remote_config || {}) as Partial<TvRemoteConfig>;
                        const extraKeys = (rc.enabled_buttons || []).filter(
                          (k) => k !== "VOLUME_MUTE" && k !== "MEDIA_PLAY_PAUSE"
                        );
                        const labelByKey = new Map((tvCatalog?.buttons || []).map((b) => [b.key, b.label]));
                        const activeShortcuts = (rc.app_shortcuts || []).filter((a) => a.enabled);
                        const numpadOpen = Boolean(numpadOpenByTv[id]);

                        return (
                          <>
                            {(extraKeys.length > 0 || rc.show_numpad_drawer) && (
                              <div className="flex flex-wrap gap-2 pt-1">
                                {extraKeys.map((k) => (
                                  <button
                                    key={k}
                                    type="button"
                                    onClick={() => sendKey(k)}
                                    className="rounded-xl border border-border bg-surface px-3 py-1.5 text-xs font-medium text-text-secondary transition hover:border-accent hover:text-text-primary"
                                  >
                                    {labelByKey.get(k) || k}
                                  </button>
                                ))}
                                {rc.show_numpad_drawer && (
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setNumpadOpenByTv((prev) => ({ ...prev, [id]: !prev[id] }))
                                    }
                                    className={`rounded-xl border px-3 py-1.5 text-xs font-semibold transition ${
                                      numpadOpen
                                        ? "border-accent bg-accent/15 text-accent"
                                        : "border-border bg-surface text-text-secondary hover:border-accent hover:text-text-primary"
                                    }`}
                                  >
                                    123 · Colores
                                  </button>
                                )}
                              </div>
                            )}

                            {rc.show_numpad_drawer && numpadOpen && (
                              <div className="space-y-2 rounded-xl border border-border bg-canvas/80 p-3">
                                <div className="grid max-w-[220px] grid-cols-3 gap-1.5">
                                  {["1", "2", "3", "4", "5", "6", "7", "8", "9"].map((n) => (
                                    <button
                                      key={n}
                                      type="button"
                                      onClick={() => sendKey(n)}
                                      className="rounded-lg border border-border bg-surface py-1.5 text-xs font-semibold text-text-primary hover:border-accent"
                                    >
                                      {n}
                                    </button>
                                  ))}
                                  <div />
                                  <button
                                    type="button"
                                    onClick={() => sendKey("0")}
                                    className="rounded-lg border border-border bg-surface py-1.5 text-xs font-semibold text-text-primary hover:border-accent"
                                  >
                                    0
                                  </button>
                                  <div />
                                </div>
                                <div className="flex max-w-[220px] gap-1.5">
                                  <button
                                    type="button"
                                    onClick={() => sendKey("PROG_RED")}
                                    title="Rojo"
                                    className="h-7 flex-1 rounded-lg bg-red-600/80 hover:bg-red-500"
                                  />
                                  <button
                                    type="button"
                                    onClick={() => sendKey("PROG_GREEN")}
                                    title="Verde"
                                    className="h-7 flex-1 rounded-lg bg-emerald-600/80 hover:bg-emerald-500"
                                  />
                                  <button
                                    type="button"
                                    onClick={() => sendKey("PROG_YELLOW")}
                                    title="Amarillo"
                                    className="h-7 flex-1 rounded-lg bg-amber-500/80 hover:bg-amber-400"
                                  />
                                  <button
                                    type="button"
                                    onClick={() => sendKey("PROG_BLUE")}
                                    title="Azul"
                                    className="h-7 flex-1 rounded-lg bg-blue-600/80 hover:bg-blue-500"
                                  />
                                </div>
                              </div>
                            )}

                            {activeShortcuts.length > 0 && (
                              <div className="flex flex-wrap items-center gap-2 pt-1">
                                <span className="text-[11px] font-medium text-text-muted">Apps:</span>
                                {activeShortcuts.map((app) => (
                                  <button
                                    key={app.id}
                                    type="button"
                                    onClick={async () => {
                                      const r = await api.androidTvLaunch(id, app.url);
                                      onNotice(
                                        r.ok
                                          ? `Abriendo ${app.name} en ${tv.name}...`
                                          : r.error || `No se pudo abrir ${app.name}.`
                                      );
                                    }}
                                    className="rounded-xl border border-accent/40 bg-accent/10 px-3 py-1.5 text-xs font-semibold text-accent transition hover:bg-accent/20"
                                  >
                                    {app.name}
                                  </button>
                                ))}
                              </div>
                            )}
                          </>
                        );
                      })()}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* TAB 3: Wake-on-LAN */}
      {tab === "wol" && (
        <section className="rounded-2xl border border-border bg-surface p-6 space-y-4">
          <div>
            <h2 className="text-lg font-semibold text-text-primary">Wake-on-LAN</h2>
            <p className="text-xs text-text-muted">
              Encendé PCs o servidores en tu red enviando paquetes mágicos UDP por dirección MAC.
            </p>
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
            <input
              placeholder="Nombre (ej. PC Escritorio)"
              value={wolForm.name}
              onChange={(e) => setWolForm({ ...wolForm, name: e.target.value })}
              className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
            />
            <input
              placeholder="MAC (AA:BB:CC:DD:EE:FF)"
              value={wolForm.mac}
              onChange={(e) => setWolForm({ ...wolForm, mac: e.target.value })}
              className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
            />
            <input
              placeholder="Broadcast (255.255.255.255)"
              value={wolForm.broadcast}
              onChange={(e) => setWolForm({ ...wolForm, broadcast: e.target.value })}
              className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
            />
            <button
              type="button"
              onClick={async () => {
                if (!wolForm.name || !wolForm.mac) {
                  onNotice("Completá nombre y dirección MAC.");
                  return;
                }
                await api.createWolDevice({
                  ...wolForm,
                  aliases: splitAliases(wolForm.aliases),
                });
                setWolForm({ name: "", mac: "", broadcast: "255.255.255.255", aliases: "" });
                await loadAll();
                onNotice("Equipo Wake-on-LAN agregado.");
              }}
              className="rounded-xl bg-accent px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover"
            >
              Agregar equipo
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {wolDevices.map((d) => (
              <div key={String(d.id)} className="flex items-center justify-between rounded-xl border border-border bg-canvas/70 p-4">
                <div>
                  <p className="text-sm font-semibold text-text-primary">{String(d.name)}</p>
                  <p className="text-xs text-text-muted">{String(d.mac)}</p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={async () => {
                      const r = await api.wolWake(String(d.id));
                      onNotice(r.ok ? `Paquete enviado a ${d.name}.` : r.error || "Error enviando WoL.");
                    }}
                    className="rounded-lg bg-accent px-3 py-1.5 text-xs font-semibold text-slate-950"
                  >
                    Encender ahora
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      await api.deleteWolDevice(String(d.id));
                      await loadAll();
                    }}
                    className="rounded-lg p-1.5 text-text-muted hover:text-rose-400"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* TAB 4: Home Assistant opcional */}
      {tab === "ha" && (
        <section className="rounded-2xl border border-border bg-surface p-6 space-y-4">
          {haDisabled ? (
            <div className="rounded-xl border border-border bg-canvas/70 p-5 text-sm text-text-secondary">
              El puente opcional de <strong>Home Assistant</strong> está desactivado por defecto. Si ya tenés Home Assistant en tu red, activalo desde la sección <strong>Fixtures</strong>.
            </div>
          ) : (
            <>
              <div>
                <h2 className="text-lg font-semibold text-text-primary">Home Assistant (Puente opcional)</h2>
                <p className="text-xs text-text-muted">
                  El token se guarda únicamente en el almacén de credenciales de Windows.
                </p>
              </div>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                <input
                  placeholder="http://homeassistant.local:8123"
                  value={haUrl}
                  onChange={(e) => setHaUrl(e.target.value)}
                  className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
                />
                <input
                  type="password"
                  placeholder={haConfig?.has_token ? "•••••••• (reemplazar token)" : "Long-Lived Access Token"}
                  value={haToken}
                  onChange={(e) => setHaToken(e.target.value)}
                  className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-primary"
                />
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={async () => {
                      await api.saveHaConfig(haUrl, haToken || undefined);
                      setHaToken("");
                      await loadAll();
                      onNotice("Configuración de Home Assistant guardada.");
                    }}
                    className="flex-1 rounded-xl bg-accent px-3 py-2 text-xs font-semibold text-slate-950"
                  >
                    Guardar
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      const r = await api.testHa();
                      onNotice(r.ok ? r.message || "Conectado." : r.error || "Error de conexión.");
                    }}
                    className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-text-secondary"
                  >
                    Probar
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      const r = await api.syncHa();
                      onNotice(r.ok ? `Importadas ${r.imported} entidades.` : r.error || "Error sincronizando.");
                      await loadAll();
                    }}
                    className="rounded-xl border border-border bg-canvas px-3 py-2 text-xs text-accent"
                  >
                    <RefreshCw className="h-4 w-4" />
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                {haEntities.map((ent) => (
                  <div key={String(ent.entity_id)} className="flex items-center justify-between rounded-xl border border-border bg-canvas/70 px-4 py-3 text-xs">
                    <div>
                      <p className="font-semibold text-text-primary">{String(ent.name)}</p>
                      <p className="text-text-muted">{String(ent.entity_id)} · {String(ent.state)}</p>
                    </div>
                    <button
                      type="button"
                      onClick={() => api.haEntityAction(String(ent.entity_id), "toggle")}
                      className="rounded-lg bg-accent/15 px-3 py-1 font-semibold text-accent hover:bg-accent/25"
                    >
                      Alternar
                    </button>
                  </div>
                ))}
              </div>
            </>
          )}
        </section>
      )}
      {/* TAB OTROS DISPOSITIVOS (controles más allá de ON/OFF + configurador + pin a Inicio / Remoto) */}
      {tab === "others" && (
        <section className="space-y-4 rounded-2xl border border-border bg-surface p-6">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <Cpu className="h-5 w-5 text-accent" />
                <h2 className="text-lg font-semibold text-text-primary">Otros dispositivos</h2>
              </div>
              <p className="mt-1 text-xs text-text-muted">
                Equipos con funciones más allá de prender y apagar (aspiradoras robot, sensores, controles IR, enchufes con medición, etc.). Elegí qué acciones mostrar y cuáles fijar en Inicio o en el Remoto móvil.
              </p>
            </div>
            <button
              type="button"
              disabled={loadingAdvanced}
              onClick={async () => {
                setLoadingAdvanced(true);
                try {
                  const res = await api.listAdvancedDevices(true, false);
                  setAdvancedDevices(res.devices);
                  onNotice(`Detectados ${res.devices.length} dispositivo(s) avanzado(s).`);
                } catch (err) {
                  onNotice(err instanceof Error ? err.message : "No se pudieron actualizar los dispositivos.");
                } finally {
                  setLoadingAdvanced(false);
                }
              }}
              className="flex items-center gap-1.5 rounded-xl border border-border bg-canvas px-3.5 py-2 text-xs font-medium text-text-secondary transition hover:border-accent/60 hover:text-text-primary disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loadingAdvanced ? "animate-spin" : ""}`} />
              <span>Actualizar desde Smart Life</span>
            </button>
          </div>

          {advancedDevices.length === 0 ? (
            <div className="rounded-xl border border-dashed border-border bg-canvas/50 px-6 py-10 text-center">
              <p className="text-sm font-medium text-text-secondary">
                No se encontraron dispositivos con acciones avanzadas
              </p>
              <p className="mt-1 text-xs text-text-muted">
                Vinculá tu cuenta Smart Life y presioná &ldquo;Actualizar desde Smart Life&rdquo; para detectar equipos con funciones adicionales.
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {advancedDevices.map((dev) => {
                const enabledCount = (dev.actions || []).filter((a) => a.enabled).length;
                const fnNames = Object.keys(dev.functions || {});
                const dashKey = `${dev.id}:dashboard`;
                const remKey = `${dev.id}:remote`;

                const handlePinToggle = async (
                  field: "show_on_dashboard" | "show_on_remote",
                  next: boolean
                ) => {
                  const lockKey = field === "show_on_dashboard" ? dashKey : remKey;
                  if (savingPinKey === lockKey) return;
                  setSavingPinKey(lockKey);
                  try {
                    const res = await api.saveAdvancedDeviceConfig(dev.id, { [field]: next });
                    setAdvancedDevices((prev) =>
                      prev.map((item) => (item.id === dev.id ? res.device : item))
                    );
                    const where = field === "show_on_dashboard" ? "Inicio" : "Remoto móvil";
                    onNotice(
                      next
                        ? `Guardado · Visible en ${where}.`
                        : `Guardado · Oculto en ${where}.`
                    );
                  } catch (err) {
                    onNotice(err instanceof Error ? err.message : "No se pudo guardar la preferencia.");
                  } finally {
                    setSavingPinKey(null);
                  }
                };

                return (
                  <div
                    key={dev.id}
                    className="flex flex-col justify-between gap-4 rounded-2xl border border-border bg-canvas/70 p-5"
                  >
                    <div className="space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <h3 className="text-base font-semibold text-text-primary">
                            {dev.display_name || dev.name}
                          </h3>
                          <span className="rounded-md bg-accent/15 px-2 py-0.5 text-[10px] font-semibold text-accent">
                            {dev.category_label}
                          </span>
                        </div>
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${
                            dev.online === false
                              ? "bg-surface text-text-muted"
                              : "bg-active/20 text-active"
                          }`}
                        >
                          {dev.status_label}
                        </span>
                      </div>

                      <p className="text-xs text-text-muted">
                        {fnNames.length > 0
                          ? `Funciones detectadas (${fnNames.length}): ${fnNames.slice(0, 6).join(", ")}${fnNames.length > 6 ? "…" : ""}`
                          : "Dispositivo de solo lectura (métricas/sensores)."}
                      </p>
                      <p className="text-[11px] text-text-secondary">
                        Controles/métricas habilitados: <strong>{enabledCount}</strong>
                      </p>
                    </div>

                    <div className="space-y-2.5 border-t border-border/70 pt-3">
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="text-text-secondary">Mostrar en Inicio</span>
                        <ToggleSwitch
                          size="sm"
                          checked={dev.show_on_dashboard}
                          disabled={savingPinKey === dashKey}
                          onChange={(next) => void handlePinToggle("show_on_dashboard", next)}
                          ariaLabel={`Mostrar ${dev.display_name} en Inicio`}
                        />
                      </div>

                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="text-text-secondary">Mostrar en Remoto móvil</span>
                        <ToggleSwitch
                          size="sm"
                          checked={dev.show_on_remote}
                          disabled={savingPinKey === remKey}
                          onChange={(next) => void handlePinToggle("show_on_remote", next)}
                          ariaLabel={`Mostrar ${dev.display_name} en Remoto móvil`}
                        />
                      </div>

                      <div className="pt-1">
                        <button
                          type="button"
                          onClick={() => setConfiguringDevice(dev)}
                          className="flex w-full items-center justify-center gap-1.5 rounded-xl border border-border bg-surface px-3 py-2 text-xs font-semibold text-text-primary transition hover:border-accent/60 hover:text-accent"
                        >
                          <Sliders className="h-3.5 w-3.5" />
                          <span>Configurar acciones</span>
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      )}

      <TvButtonsConfigModal
        tv={configuringTv}
        catalog={tvCatalog}
        onClose={() => setConfiguringTv(null)}
        onSaved={loadAll}
        onNotice={onNotice}
      />

      <AdvancedDeviceConfigModal
        device={configuringDevice}
        onClose={() => setConfiguringDevice(null)}
        onSaved={(updated) => {
          setAdvancedDevices((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));
        }}
        onNotice={onNotice}
      />
    </div>
  );
}
