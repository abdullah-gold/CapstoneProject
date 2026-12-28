import { defaultLogoSymbols } from "@/lib/crypto-logos";
import { cn } from "@/lib/utils";
import { CoinIcon } from "./coin-icon";

export function CryptoLogoStrip({
  symbols = defaultLogoSymbols,
  className,
  iconClassName,
}: {
  symbols?: readonly string[];
  className?: string;
  iconClassName?: string;
}) {
  return (
    <span aria-hidden="true" className={cn("inline-flex flex-none items-center -space-x-1.5", className)}>
      {symbols.map((symbol) => (
        <CoinIcon key={symbol} symbol={symbol} className={cn("size-6", iconClassName)} />
      ))}
    </span>
  );
}
