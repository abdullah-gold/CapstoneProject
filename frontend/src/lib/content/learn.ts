export type Article = {
  slug: string;
  title: string;
  minutes: number;
  blurb: string;
  body: string;
  gradient: string;
};

export const learnArticles: Article[] = [
  {
    slug: "bitcoin-basics",
    title: "Bitcoin basics",
    minutes: 4,
    blurb: "The basics of the first cryptocurrency.",
    body: "Bitcoin is a digital currency that runs on a network of computers instead of a bank. Anyone can send or receive it, and every transaction is recorded on a public ledger called the blockchain. Its supply is capped at 21 million coins, which is one reason many people compare it to digital gold.",
    gradient: "linear-gradient(135deg,#000,#1a2a6c)",
  },
  {
    slug: "how-wallets-work",
    title: "How wallets work",
    minutes: 5,
    blurb: "Keys, seed phrases and safe storage.",
    body: "A crypto wallet does not hold coins like a purse. It holds the private keys that prove you own coins recorded on the blockchain. Hot wallets are connected to the internet and are convenient, while cold wallets stay offline and suit larger amounts. Never share your recovery phrase with anyone.",
    gradient: "linear-gradient(135deg,#0052ff,#00c2ff)",
  },
  {
    slug: "stablecoins-explained",
    title: "Stablecoins explained",
    minutes: 4,
    blurb: "Why some coins stay at one dollar.",
    body: "Stablecoins are tokens designed to hold a steady value, usually one US dollar, and are backed by reserves such as cash or short-term bonds. Traders use them to move money between exchanges without big price swings. Check who issues a stablecoin and how it is backed before relying on it.",
    gradient: "linear-gradient(135deg,#2b2b2b,#00aa77)",
  },
  {
    slug: "reading-sentiment",
    title: "Reading sentiment",
    minutes: 3,
    blurb: "How online mood moves markets.",
    body: "Sentiment is the overall mood of people talking about a coin. Positive posts from trusted sources can signal rising interest, while fear and doubt can signal selling pressure. CryptoVerse weighs sources by credibility, so an exchange report counts for more than an anonymous post.",
    gradient: "linear-gradient(135deg,#7a4bd6,#e0457b)",
  },
  {
    slug: "spotting-fake-accounts",
    title: "Spotting fake accounts",
    minutes: 3,
    blurb: "Red flags that give scams away.",
    body: "Fake and spam accounts try to pump coins with promises like guaranteed returns. Warning signs include brand-new accounts, copied posts, large follower counts with little engagement and requests to message privately. CryptoVerse flags such posts and gives them almost no weight.",
    gradient: "linear-gradient(135deg,#f7931a,#c2410c)",
  },
];
