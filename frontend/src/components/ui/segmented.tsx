"use client";

import { cn } from "@/lib/utils";

type Variant = "underline" | "pill" | "pill-on-dark";

const base =
  "whitespace-nowrap font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary";

const styles: Record<Variant, { wrap: string; item: string; active: string; idle: string }> = {
  underline: {
    wrap: "gap-5 overflow-x-auto [scrollbar-width:none]",
    item: "border-b-[3px] border-transparent py-1.5",
    active: "border-accent text-foreground",
    idle: "text-muted hover:text-foreground",
  },
  pill: {
    wrap: "flex-wrap gap-2",
    item: "rounded-full px-4 py-2 text-sm",
    active: "bg-inverse text-inverse-foreground",
    idle: "bg-surface text-foreground hover:bg-border",
  },
  "pill-on-dark": {
    wrap: "flex-wrap gap-1.5",
    item: "rounded-full px-4 py-2.5 text-sm",
    active: "bg-white/15 text-panel-foreground",
    idle: "text-panel-foreground/80 hover:bg-white/10",
  },
};

type Option<T extends string> = { value: T; label: string };

export function Segmented<T extends string>({
  options,
  value,
  onChange,
  label,
  variant = "pill",
  className,
}: {
  options: Option<T>[];
  value: T;
  onChange: (value: T) => void;
  label: string;
  variant?: Variant;
  className?: string;
}) {
  const s = styles[variant];
  return (
    <div role="group" aria-label={label} className={cn("flex", s.wrap, className)}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={o.value === value}
          onClick={() => onChange(o.value)}
          className={cn(base, s.item, o.value === value ? s.active : s.idle)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
