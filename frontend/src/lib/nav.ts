export type NavItem = { label: string; href: string };

// Public (before login) navigation. Routes are added phase by phase.
export const publicNav: NavItem[] = [
  { label: "Markets", href: "/markets" },
  { label: "Learn", href: "/learn" },
  { label: "News", href: "/news" },
  { label: "Research", href: "/research" },
  { label: "Pricing", href: "/pricing" },
];

// After-login navigation. Flip `built` to true as each phase ships its page.
export const appNav: (NavItem & { built: boolean })[] = [
  { label: "Dashboard", href: "/dashboard", built: true },
  { label: "Markets", href: "/markets", built: true },
  { label: "Trade", href: "/trade", built: true },
  { label: "Wallet", href: "/wallet", built: true },
  { label: "News", href: "/news", built: true },
  { label: "Community", href: "/community", built: true },
  { label: "AI Assistant", href: "/assistant", built: true },
  { label: "Live", href: "/live", built: true },
];

export const footerGroups: { title: string; links: NavItem[] }[] = [
  { title: "Company", links: [{ label: "About", href: "/about" }, { label: "Security", href: "/security" }, { label: "Legal and privacy", href: "/legal" }] },
  { title: "Products", links: [{ label: "Markets", href: "/markets" }, { label: "Research", href: "/research" }, { label: "Pricing and fees", href: "/pricing" }] },
  { title: "Learn", links: [{ label: "Learn hub", href: "/learn" }, { label: "News", href: "/news" }, { label: "Glossary", href: "/learn/glossary" }] },
  { title: "Developers", links: [{ label: "API", href: "/developers" }, { label: "Status", href: "/status" }] },
  { title: "Support", links: [{ label: "Help center", href: "/help" }, { label: "Contact us", href: "/contact" }, { label: "Create account", href: "/signup" }] },
];
