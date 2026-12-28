import Link from "next/link";
import { buttonVariants } from "@/components/ui/button";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-[1180px] px-5 py-20">
      <h1 className="text-3xl font-semibold">Page not found</h1>
      <p className="mt-2 text-muted">This page does not exist, or it is planned for an upcoming phase.</p>
      <Link href="/" className={`${buttonVariants()} mt-6`}>
        Back to home
      </Link>
    </div>
  );
}
