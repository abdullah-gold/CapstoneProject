export type Section = { heading: string; paragraphs?: string[]; items?: string[] };
export type PageContent = { title: string; intro: string; sections: Section[] };

export const repoUrl = "https://github.com/abdullah-gold/cryptovarse";

export const about: PageContent = {
  title: "About CryptoVerse",
  intro: "A research project that brings price forecasts, news and social sentiment for crypto assets into one place.",
  sections: [
    { heading: "What it is", paragraphs: ["CryptoVerse combines forecasting models with news and social sentiment so you can see how the market looks and how uncertain that view is. Prices are shown in Tether (USDT)."] },
    { heading: "What it is not", items: ["It is not an exchange and it does not hold or move real money.", "Trading on the platform is paper trading only.", "Nothing here is financial advice."] },
    { heading: "How it is built", paragraphs: ["The website is a Next.js application. Forecasting and sentiment run in a separate backend service. Any number that is simulated is labelled Demo data."] },
    { heading: "Project", paragraphs: ["The source code and documents are public on GitHub."] },
  ],
};

export const security: PageContent = {
  title: "Security",
  intro: "How the research platform is designed to keep you and your data safe.",
  sections: [
    { heading: "No real funds", paragraphs: ["The platform uses paper trading. No real money can be deposited, traded or withdrawn."] },
    { heading: "A read-only assistant", paragraphs: ["The AI assistant reads market, forecast and sentiment data through tools. It cannot place orders or move funds."] },
    { heading: "Spam and manipulation", paragraphs: ["Posts that look like spam or pump schemes are flagged and receive almost no weight in sentiment scores."] },
    { heading: "Protect yourself", items: ["Never share your password or a recovery phrase with anyone.", "Be careful with messages that promise guaranteed returns.", "Use a unique password for every service."] },
    { heading: "Reporting a problem", paragraphs: ["A private security contact will be published here before the public launch."] },
  ],
};

export const legal: PageContent = {
  title: "Legal and privacy",
  intro: "This is a research demo. Final legal documents will be published before any public launch.",
  sections: [
    { heading: "Terms of use", paragraphs: ["The final Terms of Use will appear on this page. Until then, treat the site as a demonstration."] },
    { heading: "Privacy policy", paragraphs: ["The final Privacy Policy will appear on this page. Until then, please do not enter real personal or financial information."] },
    { heading: "No financial advice", paragraphs: ["Crypto assets are volatile and you can lose money. Forecasts are uncertain estimates, not recommendations."] },
  ],
};

export const research: PageContent = {
  title: "Research and methodology",
  intro: "How forecasts and sentiment are produced, and how we show their quality.",
  sections: [
    { heading: "Update cycle", paragraphs: ["Forecasts and sentiment refresh every 4 hours. Each page shows when the last update ran and when the next one is due."] },
    {
      heading: "Forecast quality metrics",
      items: [
        "SMAPE: the average size of forecast errors as a percentage. Lower is better.",
        "Directional accuracy: how often the forecast got the direction (up or down) right.",
        "80% range coverage: how often the real price landed inside the shaded 80% range.",
        "Backtest net return: the return of a simple strategy after fees and slippage.",
      ],
    },
    {
      heading: "Source credibility",
      items: [
        "Tier 1, Exchange: official exchange reports and data.",
        "Tier 2, Analyst and news: analyst desks and news outlets.",
        "Tier 3, Community: posts from regular users.",
        "Tier 4, Flagged: likely spam or manipulation, given almost no weight.",
      ],
    },
    { heading: "Limits", paragraphs: ["Forecasts are estimates with uncertainty. Past accuracy does not guarantee future accuracy, and nothing here is financial advice."] },
  ],
};

export const faq: { q: string; a: string }[] = [
  { q: "Is this real money?", a: "No. The platform uses paper trading, so no real funds are involved." },
  { q: "Where do the prices come from?", a: "In demo mode prices are simulated and labelled Demo data. In live mode they come from the CryptoVerse data service." },
  { q: "How often do forecasts update?", a: "Every 4 hours. Each forecast shows its last update time." },
  { q: "Are forecasts financial advice?", a: "No. They are uncertain estimates for research and learning." },
  { q: "Why was a post flagged as spam?", a: "Posts that look like pump schemes, promise guaranteed returns or come from suspicious accounts are flagged and get almost no weight in sentiment." },
  { q: "How do I create an account?", a: "Use Sign up in the top bar. Account pages arrive in the next build phase." },
];

export const plans = [
  { name: "Research", price: "Free", note: "Demo access", features: ["Markets and coin pages", "Learn hub and glossary", "News with sentiment labels"] },
  { name: "CryptoVerse One", price: "To be announced", note: "Planned membership", features: ["Zero paper-trading fees", "Boosted rewards", "Priority support"] },
] as const;
