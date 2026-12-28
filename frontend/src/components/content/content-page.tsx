import type { ReactNode } from "react";
import type { PageContent } from "@/lib/content/pages";
import { Container } from "@/components/ui/container";
import { PageHeader } from "@/components/ui/page-header";

export function ContentPage({ content, children }: { content: PageContent; children?: ReactNode }) {
  return (
    <Container className="py-10">
      <PageHeader title={content.title} intro={content.intro} />
      <div className="max-w-3xl space-y-8">
        {content.sections.map((s) => (
          <section key={s.heading} aria-labelledby={s.heading.replace(/\W+/g, "-").toLowerCase()}>
            <h2 id={s.heading.replace(/\W+/g, "-").toLowerCase()} className="mb-2 text-2xl font-semibold">
              {s.heading}
            </h2>
            {s.paragraphs?.map((p) => (
              <p key={p} className="mb-3 leading-relaxed text-muted">{p}</p>
            ))}
            {s.items && (
              <ul className="list-disc space-y-1.5 pl-5 text-muted">
                {s.items.map((i) => (
                  <li key={i}>{i}</li>
                ))}
              </ul>
            )}
          </section>
        ))}
        {children}
      </div>
    </Container>
  );
}
