import type { Metadata } from "next";
import { Container } from "@/components/ui/container";
import { PageHeader } from "@/components/ui/page-header";

export const metadata: Metadata = { title: "Developers" };

const endpoints = [
  ["GET /v1/markets/assets", "Assets with price, 24h change and recent series"],
  ["GET /v1/markets/overview", "Market cap, volume, BTC dominance, Fear and Greed"],
  ["GET /v1/news/top", "Top stories with a sentiment label"],
  ["GET /v1/forecast/{symbol}?horizon=4h|1d|7d", "Median, 80% range, metrics, model and cycle times (signed in)"],
  ["GET /v1/sentiment/{symbol}", "Score, 3-day shift, flagged posts, per-platform scores (signed in)"],
  ["GET /v1/portfolio", "Paper balance, 24h change and series (signed in)"],
  ["GET /v1/trading/account", "Wallet holdings (spot, funding, earn) and the fee rate (signed in)"],
  ["GET and POST /v1/trading/orders", "List orders, place a market, limit or stop-limit order (signed in)"],
  ["DELETE /v1/trading/orders/{id}", "Cancel an open order (signed in)"],
  ["GET /v1/trading/orderbook/{symbol}", "Bids and asks"],
  ["POST /v1/wallet/deposit | transfer | convert", "Paper deposit, move between wallets, convert assets (signed in)"],
  ["GET and PUT /v1/watchlist", "The user's watchlist symbols (signed in)"],
  ["GET and POST /v1/community/posts", "Feed (with tier, bot, spam flag, sentiment) and new post (signed in)"],
  ["POST /v1/community/posts/{id}/like", "Toggle a like (signed in)"],
  ["GET /v1/community/polls | POST .../{id}/vote", "Polls and a single vote per user (signed in)"],
  ["POST /v1/assistant/chat", "Chat with tool calls. Read-only, no trading tools (signed in)"],
  ["GET and POST /v1/live/streams", "Stream cards with live status and viewers, add a link (signed in)"],
  ["DELETE /v1/live/streams/{id}", "Remove a link you added (signed in)"],
  ["POST /v1/auth/register", "Creates an account, returns an access token and the user"],
  ["POST /v1/auth/login", "Checks credentials, returns an access token and the user"],
  ["GET /v1/auth/me", "Returns the signed-in user for a bearer token"],
];

export default function DevelopersPage() {
  return (
    <Container className="py-10">
      <PageHeader title="Developers" intro="The website reads everything through a small data API. This is the planned contract and it may change." />
      <div className="max-w-3xl overflow-x-auto">
        <table className="w-full border-collapse text-left">
          <caption className="sr-only">Planned API endpoints</caption>
          <thead>
            <tr className="text-sm text-muted">
              <th scope="col" className="py-3 pr-4 font-semibold">Endpoint</th>
              <th scope="col" className="py-3 font-semibold">Returns</th>
            </tr>
          </thead>
          <tbody>
            {endpoints.map(([e, d]) => (
              <tr key={e} className="border-t border-border">
                <td className="py-3 pr-4 font-mono text-sm whitespace-nowrap">{e}</td>
                <td className="py-3 text-muted">{d}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Container>
  );
}
