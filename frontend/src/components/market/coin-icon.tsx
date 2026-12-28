import Image from "next/image";
import { coinColors } from "@/lib/coin-colors";
import { getCryptoLogo } from "@/lib/crypto-logos";
import { cn } from "@/lib/utils";

function readableInk(hex: string) {
  const channels = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const linear = channels.map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  const luminance = 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
  return luminance > 0.179 ? "#0a0b0d" : "#ffffff";
}

export function CoinIcon({ symbol, className }: { symbol: string; className?: string }) {
  const normalized = symbol.toUpperCase();
  const logo = getCryptoLogo(normalized);

  if (logo) {
    return (
      <span
        aria-hidden="true"
        className={cn("inline-grid size-9 flex-none place-items-center overflow-hidden rounded-full", className)}
      >
        <Image src={logo} alt="" width={64} height={64} unoptimized className="size-full" />
      </span>
    );
  }

  const background = coinColors[normalized];

  return (
    <span
      aria-hidden="true"
      className={cn("grid size-9 flex-none place-items-center rounded-full text-[11px] font-bold", className)}
      style={{
        background: background ?? "var(--primary)",
        color: background ? readableInk(background) : "var(--primary-foreground)",
      }}
    >
      {normalized.slice(0, 3)}
    </span>
  );
}
