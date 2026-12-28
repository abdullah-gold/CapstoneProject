// Local crypto brand SVGs from cryptocurrency-icons v0.18.1 (CC0-1.0).
export const cryptoLogoPaths: Record<string, string> = {
  BTC: "/crypto-logos/btc.svg",
  ETH: "/crypto-logos/eth.svg",
  USDT: "/crypto-logos/usdt.svg",
  BNB: "/crypto-logos/bnb.svg",
  XRP: "/crypto-logos/xrp.svg",
  SOL: "/crypto-logos/sol.svg",
  DOGE: "/crypto-logos/doge.svg",
  ADA: "/crypto-logos/ada.svg",
};

export const defaultLogoSymbols = ["BTC", "ETH", "SOL", "USDT"] as const;

export function getCryptoLogo(symbol: string) {
  return cryptoLogoPaths[symbol.toUpperCase()];
}
