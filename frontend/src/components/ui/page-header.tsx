import type { ReactNode } from "react";
import { CryptoLogoStrip } from "@/components/market/crypto-logo-strip";

export function PageHeader({
  title,
  intro,
  badge,
  logos,
}: {
  title: string;
  intro?: string;
  badge?: ReactNode;
  logos?: readonly string[] | false;
}) {
  return (
    <div className="mb-8">
      {logos !== false && (
        <div className="mb-3">
          <CryptoLogoStrip symbols={logos} />
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-[clamp(1.75rem,4vw,2.75rem)] leading-[1.1] font-medium tracking-tight">{title}</h1>
        {badge}
      </div>
      {intro && <p className="mt-3 max-w-2xl text-lg text-muted">{intro}</p>}
    </div>
  );
}
