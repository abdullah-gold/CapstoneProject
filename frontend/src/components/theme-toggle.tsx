"use client";

import { useSyncExternalStore } from "react";
import { useTheme } from "next-themes";

const noop = () => () => {};

export function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  // false on the server and during hydration, true afterwards: avoids a hydration mismatch.
  const mounted = useSyncExternalStore(noop, () => true, () => false);
  const dark = mounted && resolvedTheme === "dark";

  return (
    <button
      type="button"
      aria-label={dark ? "Switch to light mode" : "Switch to night mode"}
      onClick={() => setTheme(dark ? "light" : "dark")}
      className="grid size-10 flex-none place-items-center rounded-full bg-surface text-lg transition-colors hover:bg-border focus-visible:outline-2 focus-visible:outline-primary"
    >
      <span aria-hidden="true">{dark ? "☀" : "☾"}</span>
    </button>
  );
}
