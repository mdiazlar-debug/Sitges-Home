/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "var(--sh-bg-canvas)",
        surface: "var(--sh-bg-surface)",
        "surface-elevated": "var(--sh-bg-surface-elevated)",
        border: "var(--sh-border-subtle)",
        accent: "var(--sh-accent-primary)",
        "accent-hover": "var(--sh-accent-primary-hover)",
        active: "var(--sh-accent-active)",
        "text-primary": "var(--sh-text-primary)",
        "text-secondary": "var(--sh-text-secondary)",
        "text-muted": "var(--sh-text-muted)",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "-apple-system", "BlinkMacSystemFont", "Segoe UI", "sans-serif"],
      },
    },
  },
  plugins: [],
};
