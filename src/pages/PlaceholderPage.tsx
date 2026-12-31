import { CalendarClock, Lightbulb, Mic, Smartphone } from "lucide-react";

interface PlaceholderPageProps {
  section: "domotica" | "scenes" | "voice_ai" | "remote";
}

const META = {
  domotica: {
    icon: Lightbulb,
    phase: "Fase 3",
    title: "Domótica nativa",
    description:
      "Control local sin virtualización ni Home Assistant obligatorio: Tuya LAN, Sonoff/eWeLink, Google TV / TCL (pairing por PIN), Wake-on-LAN y puente opcional a Home Assistant.",
    items: [
      "Descubrimiento y tarjetas de dispositivos por habitación",
      "Control directo LAN de baja latencia",
      "Integración con comandos de voz y escenas",
    ],
  },
  scenes: {
    icon: CalendarClock,
    phase: "Fase 3",
    title: "Escenas y Horarios",
    description:
      "Combiná acciones de distintos fixtures (ej. 'Modo Cine') y programá rutinas por horario, días de la semana, amanecer/atardecer local o temporizadores creados por voz.",
    items: [
      "Editor visual de secuencias multi-fixture",
      "APScheduler persistido en SQLite (hub.db)",
      "Cálculo solar automático (amanecer y atardecer)",
    ],
  },
  voice_ai: {
    icon: Mic,
    phase: "Fase 2",
    title: "Voz e Inteligencias Artificiales",
    description:
      "Palabra de activación editable en caliente (Vosk dynamic grammar), transcripción local con faster-whisper, TTS configurable y conectores BYOK para Gemini, Groq, OpenAI, xAI Grok y Ollama.",
    items: [
      "Ruteador híbrido: Capa 1 local (0 tokens) + Capa 2 Function Calling",
      "Prefijos explícitos por voz ('preguntale a Gemini...', 'en Groq...', 'en Ollama...')",
      "Descarga guiada de modelos y ventana overlay de voz en la TV",
    ],
  },
  remote: {
    icon: Smartphone,
    phase: "Fase 4",
    title: "Remoto móvil LAN (PWA)",
    description:
      "Panel web liviano servido en tu red local para controlar Sitges Home desde el celular o tablet con emparejamiento por código QR y PIN.",
    items: [
      "Escucha en 127.0.0.1 por defecto; acceso LAN bajo activación explícita",
      "Botón pulsar-para-hablar, apps, escenas y switches de domótica",
      "Compatible con acceso remoto futuro vía Tailscale",
    ],
  },
};

export function PlaceholderPage({ section }: PlaceholderPageProps) {
  const info = META[section];
  const Icon = info.icon;

  return (
    <div className="mx-auto flex max-w-3xl flex-col items-start justify-center py-8">
      <div className="w-full rounded-2xl border border-border bg-surface p-8">
        <div className="flex items-center gap-4">
          <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-accent/15 text-accent">
            <Icon className="h-7 w-7" />
          </div>
          <div>
            <span className="rounded-md bg-accent/15 px-2.5 py-0.5 text-xs font-semibold text-accent">
              Planificado para {info.phase}
            </span>
            <h1 className="mt-1 text-2xl font-bold text-text-primary">{info.title}</h1>
          </div>
        </div>

        <p className="mt-5 text-sm leading-relaxed text-text-secondary">{info.description}</p>

        <ul className="mt-6 space-y-2.5 border-t border-border pt-5">
          {info.items.map((item) => (
            <li key={item} className="flex items-center gap-3 text-sm text-text-secondary">
              <span className="h-2 w-2 rounded-full bg-active" />
              <span>{item}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
