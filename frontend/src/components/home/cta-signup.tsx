import { CoinIcon } from "@/components/market/coin-icon";
import { buttonVariants } from "@/components/ui/button";
import { Container } from "@/components/ui/container";

export function CtaSignup() {
  return (
    <section className="py-10 md:py-16">
      <Container className="grid items-center gap-8 md:grid-cols-2 md:gap-12">
        <div>
          <h2 className="mb-3.5 text-[clamp(2.125rem,5vw,3.625rem)] leading-[1.05] font-medium tracking-tight">
            Take control of your money
          </h2>
          <p className="mb-5 text-lg">Start your portfolio today and discover crypto</p>
          <form action="/signup" method="get" className="flex flex-wrap gap-2.5">
            <label htmlFor="cta-email" className="sr-only">Email address</label>
            <input
              id="cta-email"
              name="email"
              type="email"
              required
              autoComplete="email"
              placeholder="you@example.com"
              className="h-12 min-w-[200px] flex-1 rounded-xl border border-border bg-background px-4"
            />
            <button type="submit" className={buttonVariants({ size: "lg" })}>Sign up</button>
          </form>
        </div>
        <div aria-hidden="true" className="grid grid-cols-3 place-items-center gap-4">
          {["BTC", "ETH", "SOL", "XRP", "DOGE", "ADA"].map((s) => (
            <CoinIcon key={s} symbol={s} className="size-20 text-lg sm:size-24" />
          ))}
        </div>
      </Container>
    </section>
  );
}
