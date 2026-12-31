import { Puzzle, Shield, Sparkles } from "lucide-react";
import type { FixtureInfo } from "../types/api";

interface FixturesPageProps {
  fixtures: FixtureInfo[];
  onToggle: (fixtureId: string, enabled: boolean) => Promise<void>;
}

export function FixturesPage({ fixtures, onToggle }: FixturesPageProps) {
  return (
    <div className="mx-auto max-w-5xl space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-text-primary">Fixtures Modulares</h1>
        <p className="mt-1 text-sm text-text-secondary">
          Módulos cargados dinámicamente desde <code>backend/fixtures/*/manifest.json</code>. Podés
          activar o desactivar cada módulo en caliente sin reiniciar la aplicación.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {fixtures.map((fixture) => (
          <div
            key={fixture.id}
            className="flex flex-col justify-between rounded-2xl border border-border bg-surface p-5"
          >
            <div>
              <div className="flex items-start justify-between gap-4">
                <div className="flex items-center gap-3">
                  <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-accent/15 text-accent">
                    <Puzzle className="h-5 w-5" />
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="text-base font-semibold text-text-primary">{fixture.name}</h3>
                      <span className="rounded bg-canvas px-1.5 py-0.5 text-[11px] text-text-muted">
                        v{fixture.version}
                      </span>
                    </div>
                    <p className="text-xs text-text-muted">
                      ID: <code>{fixture.id}</code> · Categoría: {fixture.category}
                    </p>
                  </div>
                </div>

                {/* Switch */}
                <button
                  type="button"
                  role="switch"
                  aria-checked={fixture.enabled}
                  onClick={() => onToggle(fixture.id, !fixture.enabled)}
                  className={`relative inline-flex h-7 w-12 shrink-0 items-center rounded-full transition ${
                    fixture.enabled ? "bg-active" : "bg-canvas ring-1 ring-border"
                  }`}
                >
                  <span
                    className={`inline-block h-5 w-5 transform rounded-full bg-white transition ${
                      fixture.enabled ? "translate-x-6" : "translate-x-1"
                    }`}
                  />
                </button>
              </div>

              <p className="mt-3 text-sm leading-relaxed text-text-secondary">
                {fixture.description}
              </p>

              {fixture.error && (
                <p className="mt-3 rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
                  {fixture.error}
                </p>
              )}
            </div>

            <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border pt-3 text-[11px] text-text-muted">
              <span className="inline-flex items-center gap-1 rounded-md bg-canvas px-2 py-1">
                <Sparkles className="h-3 w-3 text-accent" />
                {fixture.tools_count} tools IA
              </span>
              {fixture.permissions.map((perm) => (
                <span
                  key={perm}
                  className="inline-flex items-center gap-1 rounded-md bg-canvas px-2 py-1"
                >
                  <Shield className="h-3 w-3 text-slate-400" />
                  {perm}
                </span>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
