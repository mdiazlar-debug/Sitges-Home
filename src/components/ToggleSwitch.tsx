interface ToggleSwitchProps {
  checked: boolean;
  onChange: (next: boolean) => void;
  disabled?: boolean;
  size?: "sm" | "md";
  ariaLabel?: string;
}

export function ToggleSwitch({
  checked,
  onChange,
  disabled = false,
  size = "md",
  ariaLabel,
}: ToggleSwitchProps) {
  const isSm = size === "sm";
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={ariaLabel}
      disabled={disabled}
      onClick={(e) => {
        e.stopPropagation();
        if (!disabled) onChange(!checked);
      }}
      className={`relative inline-flex shrink-0 items-center rounded-full transition focus:outline-none focus:ring-2 focus:ring-accent/60 disabled:cursor-not-allowed disabled:opacity-45 ${
        isSm ? "h-5 w-9" : "h-6 w-11"
      } ${checked ? "bg-active" : "bg-surface ring-1 ring-border"}`}
    >
      <span
        className={`inline-block transform rounded-full bg-white shadow-sm transition-transform ${
          isSm
            ? `h-3.5 w-3.5 ${checked ? "translate-x-[18px]" : "translate-x-0.5"}`
            : `h-4 w-4 ${checked ? "translate-x-6" : "translate-x-1"}`
        }`}
      />
    </button>
  );
}
