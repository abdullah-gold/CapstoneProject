import type { ReactNode } from "react";
import Link from "next/link";
import { CryptoLogoStrip } from "@/components/market/crypto-logo-strip";
import { buttonVariants } from "@/components/ui/button";
import { Container } from "@/components/ui/container";

export function FeatureSection({
  chip,
  logos,
  title,
  body,
  cta,
  href,
  panel,
  panelClassName = "",
  panelStyle,
  panelRight = false,
}: {
  chip?: string;
  logos?: readonly string[];
  title: string;
  body: string;
  cta: string;
  href: string;
  panel: ReactNode;
  panelClassName?: string;
  panelStyle?: React.CSSProperties;
  panelRight?: boolean;
}) {
  return (
    <section className="py-10 md:py-16">
      <Container className="grid grid-cols-1 items-center gap-8 md:grid-cols-2 md:gap-12">
        <div
          style={panelStyle}
          className={`grid min-h-[300px] place-items-center rounded-[36px] p-6 text-center md:min-h-[340px] ${panelClassName} ${panelRight ? "md:order-2" : ""}`}
        >
          {panel}
        </div>
        <div>
          {(logos || chip) && (
            <div className="mb-3.5 flex flex-wrap items-center gap-3">
              {logos && <CryptoLogoStrip symbols={logos} />}
              {chip && (
                <span className="inline-block rounded-lg border border-border bg-background px-3 py-1 text-xs tracking-wider">
                  {chip}
                </span>
              )}
            </div>
          )}
          <h2 className="mb-3.5 text-[clamp(1.75rem,4vw,2.75rem)] leading-[1.1] font-medium tracking-tight">{title}</h2>
          <p className="mb-5 text-lg text-muted">{body}</p>
          <Link href={href} className={buttonVariants({ variant: "inverse" })}>
            {cta}
          </Link>
        </div>
      </Container>
    </section>
  );
}
