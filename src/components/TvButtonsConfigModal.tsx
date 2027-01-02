import { useEffect, useState } from "react";
import { ArrowDown, ArrowUp, ExternalLink, Play, Plus, Save, Trash2, X } from "lucide-react";
import { api } from "../services/api";
import type { TvAppShortcut, TvCatalogResponse, TvPresetItem, TvRemoteConfig } from "../types/api";
import { ToggleSwitch } from "./ToggleSwitch";

interface TvButtonsConfigModalProps {
  tv: Record<string, unknown> | null;
  catalog: TvCatalogResponse | null;
  onClose: () => void;
  onSaved: () => Promise<void>;
  onNotice: (message: string) => void;
}

export function TvButtonsConfigModal({
  tv,
  catalog,
  onClose,
  onSaved,
  onNotice,
}: TvButtonsConfigModalProps) {
  const [presetId, setPresetId] = useState("google_tv_minimal");
  const [desktopBtns, setDesktopBtns] = useState<string[]>([]);
  const [sameOnRemote, setSameOnRemote] = useState(true);
  const [remoteBtns, setRemoteBtns] = useState<string[]>([]);
  const [showNumpad, setShowNumpad] = useState(false);
  const [shortcuts, setShortcuts] = useState<TvAppShortcut[]>([]);
  const [newAppName, setNewAppName] = useState("");
  const [newAppUrl, setNewAppUrl] = useState("");
  const [saving, setSaving] = useState(false);
  const [testingKey, setTestingKey] = useState<string | null>(null);

  const tvId = tv ? String(tv.id) : "";
  const tvName = tv ? String(tv.name || "Smart TV") : "";

  useEffect(() => {
    if (!tv) return;
    const rc = (tv.remote_config || {}) as Partial<TvRemoteConfig>;
    setPresetId(rc.preset_id || "google_tv_minimal");
    const desk = Array.isArray(rc.enabled_buttons) ? [...rc.enabled_buttons] : ["VOLUME_MUTE", "TV_INPUT"];
    const same = rc.same_buttons_on_remote !== false;
    setDesktopBtns(desk);
    setSameOnRemote(same);
    setRemoteBtns(same ? [...desk] : Array.isArray(rc.remote_enabled_buttons) ? [...rc.remote_enabled_buttons] : [...desk]);
    setShowNumpad(Boolean(rc.show_numpad_drawer));
    setShortcuts(
      Array.isArray(rc.app_shortcuts)
        ? rc.app_shortcuts.map((s) => ({ ...s }))
        : (catalog?.default_app_shortcuts || []).map((s) => ({ ...s, enabled: false }))
    );
  }, [tvId, tv, catalog]);

  if (!tv || !catalog) return null;

  const applyPreset = (preset: TvPresetItem) => {
    setPresetId(preset.id);
    setDesktopBtns([...preset.enabled_buttons]);
    if (sameOnRemote) {
      setRemoteBtns([...preset.enabled_buttons]);
    }
    setShowNumpad(Boolean(preset.show_numpad_drawer));
    // Habilitar/deshabilitar los 4 presets por defecto conservando los custom del usuario
    const defaultIds = new Set((catalog.default_app_shortcuts || []).map((d) => d.id));
    setShortcuts((prev) => {
      const existingById = new Map(prev.map((s) => [s.id, s]));
      const mergedDefaults = (catalog.default_app_shortcuts || []).map((d) => ({
        ...(existingById.get(d.id) || d),
        enabled: preset.enable_default_apps,
      }));
      const customs = prev.filter((s) => !defaultIds.has(s.id));
      return [...mergedDefaults, ...customs];
    });
    onNotice(`Plantilla "${preset.name}" aplicada (tocá Guardar para persistir).`);
  };

  const toggleDesktopBtn = (key: string, next: boolean) => {
    setDesktopBtns((prev) => {
      const updated = next ? Array.from(new Set([...prev, key])) : prev.filter((k) => k !== key);
      if (sameOnRemote) setRemoteBtns(updated);
      return updated;
    });
  };

  const toggleRemoteBtn = (key: string, next: boolean) => {
    setRemoteBtns((prev) => (next ? Array.from(new Set([...prev, key])) : prev.filter((k) => k !== key)));
  };

  const testKey = async (key: string, label: string) => {
    setTestingKey(key);
    try {
      const r = await api.androidTvKey(tvId, key);
      onNotice(r.ok ? `Tecla enviada a ${tvName}: ${label} (${key})` : r.error || `Error probando ${key}.`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : `Error probando ${key}.`);
    } finally {
      setTestingKey(null);
    }
  };

  const testApp = async (app: TvAppShortcut) => {
    setTestingKey(`app:${app.id}`);
    try {
      const r = await api.androidTvLaunch(tvId, app.url);
      onNotice(r.ok ? `Abriendo ${app.name} en ${tvName}...` : r.error || `No se pudo abrir ${app.name}.`);
    } catch (err) {
      onNotice(err instanceof Error ? err.message : `Error abriendo ${app.name}.`);
    } finally {
      setTestingKey(null);
    }
  };

  const addCustomShortcut = () => {
    const name = newAppName.trim();
    const url = newAppUrl.trim();
    if (!name || !url) {
      onNotice("Ingresá nombre y URL / deep link (ej. https://... o esquema de app).");
      return;
    }
    setShortcuts((prev) => [
      ...prev,
      { id: `custom_${Date.now().toString(36)}`, name, url, enabled: true },
    ]);
    setNewAppName("");
    setNewAppUrl("");
  };

  const moveShortcut = (idx: number, delta: -1 | 1) => {
    setShortcuts((prev) => {
      const target = idx + delta;
      if (target < 0 || target >= prev.length) return prev;
      const copy = [...prev];
      const [item] = copy.splice(idx, 1);
      copy.splice(target, 0, item);
      return copy;
    });
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      await api.updateAndroidTvRemoteConfig(tvId, {
        preset_id: presetId,
        enabled_buttons: desktopBtns,
        same_buttons_on_remote: sameOnRemote,
        remote_enabled_buttons: sameOnRemote ? desktopBtns : remoteBtns,
        show_numpad_drawer: showNumpad,
        app_shortcuts: shortcuts,
      });
      await onSaved();
      onNotice(`Configuración de botones guardada para "${tvName}".`);
      onClose();
    } catch (err) {
      onNotice(err instanceof Error ? err.message : "No se pudo guardar la configuración de botones.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onKeyDown={(e) => {
        if (e.key === "Escape" && !saving) onClose();
      }}
    >
      <div className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-border bg-surface shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between border-b border-border px-6 py-4">
          <div>
            <h2 className="text-lg font-semibold text-text-primary">
              Configurar botones · {tvName}
            </h2>
            <p className="mt-0.5 text-xs text-text-muted">
              Elegí una plantilla o personalizá qué teclas extra y atajos de apps mostrar en Escritorio y Remoto móvil.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-text-muted hover:bg-canvas hover:text-text-primary"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5">
          {/* 1. Plantillas de 1 clic */}
          <div className="space-y-2.5">
            <p className="text-xs font-semibold uppercase tracking-wider text-text-muted">
              Plantillas rápidas (1 clic)
            </p>
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
              {catalog.presets.map((p) => {
                const active = presetId === p.id;
                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => applyPreset(p)}
                    className={`rounded-xl border p-3 text-left transition ${
                      active
                        ? "border-accent bg-accent/15 text-text-primary"
                        : "border-border bg-canvas/70 text-text-secondary hover:border-accent/50 hover:text-text-primary"
                    }`}
                  >
                    <p className="text-xs font-semibold">{p.name}</p>
                    <p className="mt-1 text-[11px] leading-snug text-text-muted">{p.description}</p>
                  </button>
                );
              })}
            </div>
          </div>

          {/* 2. Opciones generales */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="flex items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-4 py-3">
              <div>
                <p className="text-xs font-semibold text-text-primary">Usar los mismos en Remoto móvil</p>
                <p className="text-[11px] text-text-muted">
                  Si lo apagás, podés elegir una lista independiente para el celular.
                </p>
              </div>
              <ToggleSwitch
                size="sm"
                checked={sameOnRemote}
                onChange={(next) => {
                  setSameOnRemote(next);
                  if (next) setRemoteBtns([...desktopBtns]);
                }}
                ariaLabel="Usar los mismos botones en Remoto móvil"
              />
            </div>

            <div className="flex items-center justify-between gap-3 rounded-xl border border-border bg-canvas/70 px-4 py-3">
              <div>
                <p className="text-xs font-semibold text-text-primary">Panel desplegable 123 + Colores</p>
                <p className="text-[11px] text-text-muted">
                  Agrupa teclado numérico (0–9) y los 4 botones de color en un botón compacto.
                </p>
              </div>
              <ToggleSwitch
                size="sm"
                checked={showNumpad}
                onChange={setShowNumpad}
                ariaLabel="Mostrar panel desplegable 123 y colores"
              />
            </div>
          </div>

          {/* Nota de firmware */}
          <p className="rounded-xl border border-amber-500/25 bg-amber-500/10 px-3.5 py-2 text-[11px] text-amber-200/90">
            La disponibilidad de algunas teclas (como Input, Ajustes, TV o Búsqueda) depende del firmware de cada modelo. Usá el botón <strong>Probar</strong> para verificar cada una en tu TV.
          </p>

          {/* 3. Catálogo de botones extra */}
          <div className="space-y-2.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold uppercase tracking-wider text-text-muted">
                Botones extra ({catalog.buttons.length})
              </span>
              <span className="text-[11px] text-text-muted">
                {sameOnRemote ? "Escritorio + Remoto" : "Escritorio / Remoto móvil"}
              </span>
            </div>

            <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
              {catalog.buttons.map((b) => {
                const inDesk = desktopBtns.includes(b.key);
                const inRem = sameOnRemote ? inDesk : remoteBtns.includes(b.key);
                return (
                  <div
                    key={b.key}
                    className="flex items-center justify-between gap-2 rounded-xl border border-border bg-canvas/70 px-3.5 py-2.5"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-xs font-semibold text-text-primary">{b.label}</p>
                      <p className="text-[10px] text-text-muted">
                        {b.group} · <code>{b.key}</code>
                      </p>
                    </div>

                    <div className="flex shrink-0 items-center gap-2.5">
                      <div className="flex items-center gap-1.5">
                        {!sameOnRemote && <span className="text-[10px] text-text-muted">PC</span>}
                        <ToggleSwitch
                          size="sm"
                          checked={inDesk}
                          onChange={(next) => toggleDesktopBtn(b.key, next)}
                          ariaLabel={`Activar ${b.label} en Escritorio`}
                        />
                      </div>

                      {!sameOnRemote && (
                        <div className="flex items-center gap-1.5">
                          <span className="text-[10px] text-text-muted">Móvil</span>
                          <ToggleSwitch
                            size="sm"
                            checked={inRem}
                            onChange={(next) => toggleRemoteBtn(b.key, next)}
                            ariaLabel={`Activar ${b.label} en Remoto móvil`}
                          />
                        </div>
                      )}

                      <button
                        type="button"
                        disabled={testingKey !== null}
                        onClick={() => void testKey(b.key, b.label)}
                        className="flex items-center gap-1 rounded-lg border border-border bg-surface px-2 py-1 text-[11px] text-text-secondary hover:border-accent hover:text-accent disabled:opacity-50"
                      >
                        <Play className="h-3 w-3" />
                        <span>{testingKey === b.key ? "..." : "Probar"}</span>
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* 4. Atajos de apps por deep link */}
          <div className="space-y-3">
            <p className="text-xs font-semibold uppercase tracking-wider text-text-muted">
              Atajos de apps (deep links)
            </p>
            <div className="space-y-2">
              {shortcuts.map((s, idx) => (
                <div
                  key={s.id}
                  className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-canvas/70 px-3.5 py-2.5"
                >
                  <ToggleSwitch
                    size="sm"
                    checked={s.enabled}
                    onChange={(next) =>
                      setShortcuts((prev) =>
                        prev.map((item) => (item.id === s.id ? { ...item, enabled: next } : item))
                      )
                    }
                    ariaLabel={`Activar atajo ${s.name}`}
                  />
                  <input
                    type="text"
                    value={s.name}
                    onChange={(e) =>
                      setShortcuts((prev) =>
                        prev.map((item) => (item.id === s.id ? { ...item, name: e.target.value } : item))
                      )
                    }
                    className="w-32 rounded-lg border border-border bg-surface px-2.5 py-1 text-xs font-medium text-text-primary outline-none focus:border-accent"
                  />
                  <input
                    type="text"
                    value={s.url}
                    onChange={(e) =>
                      setShortcuts((prev) =>
                        prev.map((item) => (item.id === s.id ? { ...item, url: e.target.value } : item))
                      )
                    }
                    className="min-w-[180px] flex-1 rounded-lg border border-border bg-surface px-2.5 py-1 text-xs text-text-secondary outline-none focus:border-accent"
                  />
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => moveShortcut(idx, -1)}
                      disabled={idx === 0}
                      className="rounded-lg border border-border bg-surface p-1 text-text-muted hover:text-text-primary disabled:opacity-30"
                      title="Subir"
                    >
                      <ArrowUp className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => moveShortcut(idx, 1)}
                      disabled={idx === shortcuts.length - 1}
                      className="rounded-lg border border-border bg-surface p-1 text-text-muted hover:text-text-primary disabled:opacity-30"
                      title="Bajar"
                    >
                      <ArrowDown className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      disabled={testingKey !== null}
                      onClick={() => void testApp(s)}
                      className="flex items-center gap-1 rounded-lg border border-border bg-surface px-2 py-1 text-[11px] text-text-secondary hover:border-accent hover:text-accent disabled:opacity-50"
                    >
                      <ExternalLink className="h-3 w-3" />
                      <span>Probar</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setShortcuts((prev) => prev.filter((item) => item.id !== s.id))}
                      className="rounded-lg p-1 text-text-muted hover:text-rose-400"
                      title="Eliminar atajo"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>

            {/* Agregar atajo custom (ej. Web, TCL Channel, etc.) */}
            <div className="flex flex-wrap items-center gap-2 rounded-xl border border-dashed border-border bg-canvas/40 p-3">
              <input
                type="text"
                value={newAppName}
                onChange={(e) => setNewAppName(e.target.value)}
                placeholder="Nombre (ej. Web, TCL Channel)"
                className="w-44 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary outline-none focus:border-accent"
              />
              <input
                type="text"
                value={newAppUrl}
                onChange={(e) => setNewAppUrl(e.target.value)}
                placeholder="URL o deep link (ej. https://...)"
                className="min-w-[200px] flex-1 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs text-text-primary outline-none focus:border-accent"
              />
              <button
                type="button"
                onClick={addCustomShortcut}
                className="flex items-center gap-1 rounded-xl border border-accent/50 bg-accent/15 px-3 py-1.5 text-xs font-semibold text-accent hover:bg-accent/25"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>Agregar atajo</span>
              </button>
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-2.5 border-t border-border px-6 py-4">
          <button
            type="button"
            disabled={saving}
            onClick={onClose}
            className="rounded-xl border border-border bg-canvas px-4 py-2 text-xs font-medium text-text-secondary hover:text-text-primary"
          >
            Cancelar
          </button>
          <button
            type="button"
            disabled={saving}
            onClick={() => void handleSave()}
            className="flex items-center gap-1.5 rounded-xl bg-accent px-5 py-2 text-xs font-semibold text-slate-950 hover:bg-accent-hover disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" />
            <span>{saving ? "Guardando..." : "Guardar"}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
