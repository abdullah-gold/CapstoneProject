import Link from "next/link";
import { logoutAction } from "@/lib/auth/actions";
import { getSession } from "@/lib/auth/session";
import { appNav, publicNav } from "@/lib/nav";
import { ThemeToggle } from "./theme-toggle";
import { buttonVariants } from "./ui/button";

export async function SiteHeader() {
  const user = await getSession();
  const items = user ? appNav.filter((i) => i.built) : publicNav;

  return (
    <header className="sticky top-0 z-20 border-b border-border bg-background/95 pt-[env(safe-area-inset-top)] backdrop-blur">
      <div className="mx-auto flex h-[68px] max-w-[1180px] items-center gap-2 px-5 sm:gap-3">
        <Link href={user ? "/dashboard" : "/"} className="flex flex-none items-center gap-2 text-lg font-extrabold">
          <span
            aria-hidden="true"
            className="grid size-8 place-items-center rounded-full bg-primary text-primary-foreground"
          >
            C
          </span>
          CryptoVerse
        </Link>
        <nav aria-label="Primary" className="flex flex-1 gap-1 overflow-x-auto [scrollbar-width:none]">
          {items.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className="rounded-full px-3.5 py-2 text-sm font-semibold whitespace-nowrap hover:bg-surface"
            >
              {item.label}
            </Link>
          ))}
        </nav>
        <ThemeToggle />
        {user ? (
          <>
            <span
              role="img"
              aria-label={`Signed in as ${user.name}`}
              className="grid size-9 flex-none place-items-center rounded-full bg-primary font-bold text-primary-foreground"
            >
              {user.name.charAt(0).toUpperCase()}
            </span>
            <form action={logoutAction}>
              <button type="submit" className={buttonVariants({ variant: "secondary", size: "sm" })}>
                Log out
              </button>
            </form>
          </>
        ) : (
          <>
            <Link href="/login" className={buttonVariants({ variant: "secondary", size: "sm" })}>
              Sign in
            </Link>
            <Link href="/signup" className={buttonVariants({ size: "sm" })}>
              Sign up
            </Link>
          </>
        )}
      </div>
    </header>
  );
}
