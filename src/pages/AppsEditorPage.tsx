import { ArrowDown, ArrowLeft, ArrowUp, Pencil, Play, Plus, Trash2 } from "lucide-react";
import type { LauncherApp } from "../types/api";

interface AppsEditorPageProps {
  apps: LauncherApp[];
  onBack: () => void;
  onAdd: () => void;
  onEdit: (app: LauncherApp) => void;
  onDelete: (app: LauncherApp) => Promise<void>;
  onReorder: (orderedIds: string[]) => Promise<void>;
  onLaunch: (app: LauncherApp) => Promise<void>;
}

export function AppsEditorPage({
  apps,
  onBack,
  onAdd,
  onEdit,
  onDelete,
  onReorder,
  onLaunch,
}: AppsEditorPageProps) {
  const move = async (index: number, direction: -1 | 1) => {
    const targetIndex = index + direction;
    if (targetIndex < 0 || targetIndex >= apps.length) return;
    const next = [...apps];
    const [removed] = next.splice(index, 1);
    next.splice(targetIndex, 0, removed);
    await onReorder(next.map((a) => a.id));
  };

  return (
    <div className="mx-auto max-w-5xl space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={onBack}
            className="flex h-10 w-10 items-center justify-center rounded-xl border border-border bg-surface text-text-secondary hover:border-accent/60 hover:text-text-primary"
          >
            <ArrowLeft className="h-4 w-4" />
          </button>
          <div>
            <h1 className="text-xl font-bold text-text-primary">Editor de Apps y Accesos Web</h1>
            <p className="text-xs text-text-muted">
              Administrá el orden, modo de apertura y pantalla destino guardados en <code>apps.json</code>.
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={onAdd}
          className="flex items-center gap-2 rounded-xl bg-accent px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-accent-hover"
        >
          <Plus className="h-4 w-4" />
          <span>Nueva app</span>
        </button>
      </div>

      <div className="space-y-3">
        {apps.map((app, idx) => (
          <div
            key={app.id}
            className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-border bg-surface p-4"
          >
            <div className="flex items-center gap-4">
              <div
                className="h-10 w-1.5 rounded-full"
                style={{ backgroundColor: app.accent || "#0EA5E9" }}
              />
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="text-base font-semibold text-text-primary">{app.name}</h3>
                  <span className="rounded-md border border-border bg-canvas px-2 py-0.5 text-[11px] text-text-secondary">
                    {app.mode === "app"
                      ? `App (${app.target_display.toUpperCase()}${app.fullscreen ? " · Fullscreen" : ""})`
                      : app.mode === "default"
                        ? "Navegador"
                        : "Ejecutable"}
                  </span>
                </div>
                <p className="mt-0.5 text-xs text-text-muted">{app.target}</p>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => move(idx, -1)}
                disabled={idx === 0}
                title="Subir"
                className="rounded-lg border border-border bg-canvas p-2 text-text-secondary hover:border-accent/60 hover:text-text-primary disabled:opacity-30"
              >
                <ArrowUp className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => move(idx, 1)}
                disabled={idx === apps.length - 1}
                title="Bajar"
                className="rounded-lg border border-border bg-canvas p-2 text-text-secondary hover:border-accent/60 hover:text-text-primary disabled:opacity-30"
              >
                <ArrowDown className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => onLaunch(app)}
                title="Probar apertura"
                className="rounded-lg border border-border bg-canvas p-2 text-active hover:border-active/60"
              >
                <Play className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => onEdit(app)}
                title="Editar"
                className="rounded-lg border border-border bg-canvas p-2 text-accent hover:border-accent/60"
              >
                <Pencil className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => onDelete(app)}
                title="Eliminar"
                className="rounded-lg border border-border bg-canvas p-2 text-rose-400 hover:border-rose-500/60"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          </div>
        ))}

        {apps.length === 0 && (
          <div className="rounded-2xl border border-dashed border-border bg-surface/50 p-10 text-center text-sm text-text-muted">
            Todavía no hay aplicaciones configuradas. Usá &ldquo;Nueva app&rdquo; para agregar la primera.
          </div>
        )}
      </div>
    </div>
  );
}
