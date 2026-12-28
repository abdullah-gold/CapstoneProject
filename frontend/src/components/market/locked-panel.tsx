import Link from "next/link";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export function LockedPanel({ title, body }: { title: string; body: string }) {
  return (
    <div className="rounded-card border border-dashed border-border bg-surface p-6">
      <p className="font-semibold">{title}</p>
      <p className="mt-1 text-sm text-muted">{body}</p>
      <Link href="/signup" className={cn(buttonVariants({ size: "sm" }), "mt-4")}>
        Create free account
      </Link>
    </div>
  );
}
