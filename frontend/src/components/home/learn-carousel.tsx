"use client";

import { useEffect, useRef, useState } from "react";
import type { Article } from "@/lib/content/learn";

export function LearnCarousel({ articles }: { articles: Article[] }) {
  const scroller = useRef<HTMLDivElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const [active, setActive] = useState<Article | null>(null);

  useEffect(() => {
    const d = dialog.current;
    if (!d) return;
    if (active && !d.open) d.showModal();
    if (!active && d.open) d.close();
  }, [active]);

  const scrollBy = (dir: 1 | -1) =>
    scroller.current?.scrollBy({ left: 280 * dir, behavior: "smooth" });

  return (
    <div>
      <div
        ref={scroller}
        className="flex snap-x snap-mandatory gap-4 overflow-x-auto pb-1.5 [scrollbar-width:none]"
      >
        {articles.map((a) => (
          <button
            key={a.slug}
            type="button"
            onClick={() => setActive(a)}
            style={{ background: a.gradient }}
            className="flex h-[210px] w-[min(270px,78%)] flex-none snap-start flex-col items-start justify-end gap-1 rounded-3xl p-[18px] text-left text-white transition-transform hover:-translate-y-1.5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
          >
            <small className="text-[11px] font-semibold tracking-widest uppercase opacity-90">{a.minutes} min read</small>
            <b className="text-lg">{a.title}</b>
            <span className="text-[13px] leading-snug opacity-95">{a.blurb}</span>
          </button>
        ))}
      </div>
      <div className="mt-3 flex gap-2">
        <button type="button" aria-label="Scroll left" onClick={() => scrollBy(-1)} className="grid size-10 place-items-center rounded-full bg-surface text-lg hover:bg-border">
          <span aria-hidden="true">‹</span>
        </button>
        <button type="button" aria-label="Scroll right" onClick={() => scrollBy(1)} className="grid size-10 place-items-center rounded-full bg-surface text-lg hover:bg-border">
          <span aria-hidden="true">›</span>
        </button>
      </div>

      <dialog
        ref={dialog}
        aria-labelledby="learn-title"
        onClose={() => setActive(null)}
        onClick={(e) => {
          if (e.target === dialog.current) setActive(null);
        }}
        className="m-auto max-h-[85vh] w-[calc(100%-2rem)] max-w-lg overflow-y-auto rounded-3xl bg-background p-7 text-foreground backdrop:bg-black/60"
      >
        {active && (
          <div className="flex flex-col gap-3">
            <p className="text-xs tracking-wider text-muted uppercase">{active.minutes} min read</p>
            <h3 id="learn-title" className="text-2xl font-semibold">{active.title}</h3>
            <p className="leading-relaxed">{active.body}</p>
            <button
              type="button"
              onClick={() => setActive(null)}
              className="mt-2 h-11 rounded-full bg-primary font-semibold text-primary-foreground"
            >
              Close
            </button>
          </div>
        )}
      </dialog>
    </div>
  );
}
