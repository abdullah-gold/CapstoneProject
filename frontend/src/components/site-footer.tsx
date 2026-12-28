import Link from "next/link";
import { footerGroups } from "@/lib/nav";
import { DemoBadge } from "./demo-badge";
import { Container } from "./ui/container";

export function SiteFooter() {
  return (
    <footer className="mt-16 bg-surface pb-[max(2rem,env(safe-area-inset-bottom))] pt-12">
      <Container>
        <div className="grid grid-cols-2 gap-6 sm:grid-cols-3 lg:grid-cols-5">
          {footerGroups.map((g) => (
            <nav key={g.title} aria-label={g.title}>
              <p className="mb-2 text-sm font-bold">{g.title}</p>
              <ul>
                {g.links.map((l) => (
                  <li key={l.href}>
                    <Link href={l.href} className="block py-0.5 text-sm text-muted hover:text-foreground">
                      {l.label}
                    </Link>
                  </li>
                ))}
              </ul>
            </nav>
          ))}
        </div>
        <p className="mt-10 max-w-2xl text-sm text-muted">
          CryptoVerse is a research project. Crypto assets are volatile and you can lose money.
          Nothing here is financial advice.
        </p>
        <p className="mt-3 flex flex-wrap items-center gap-2 text-sm text-muted">
          © 2026 CryptoVerse research demo <DemoBadge />
        </p>
      </Container>
    </footer>
  );
}
