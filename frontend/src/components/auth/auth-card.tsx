import type { ReactNode } from "react";
import { dataMode } from "@/lib/config";
import { CryptoLogoStrip } from "@/components/market/crypto-logo-strip";

export function AuthCard({ title, intro, footer, children }: { title: string; intro: string; footer: ReactNode; children: ReactNode }) {
  return (
    <div className="mx-auto w-full max-w-md px-5 py-12">
      <CryptoLogoStrip className="mb-4" />
      <h1 className="text-[clamp(1.75rem,4vw,2.25rem)] leading-tight font-medium tracking-tight">{title}</h1>
      <p className="mt-2 text-muted">{intro}</p>
      {dataMode === "demo" && (
        <p role="note" className="mt-4 rounded-xl border border-border bg-surface p-3 text-sm text-muted">
          <b className="text-foreground">Demo mode.</b> Any email works and nothing is stored. Do not enter a real password.
        </p>
      )}
      <div className="mt-6">{children}</div>
      <p className="mt-6 text-center text-sm text-muted">{footer}</p>
    </div>
  );
}
