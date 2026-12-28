import type { Result, Sentiment } from "@/lib/data";

/** 1 Exchange, 2 Analyst or news, 3 Community. Flagged posts are shown as Tier 4. */
export type SourceTier = 1 | 2 | 3;
export const tierLabels: Record<SourceTier, string> = { 1: "Exchange", 2: "Analyst", 3: "Community" };

export type Post = {
  id: string;
  handle: string;
  tier: SourceTier;
  isBot: boolean;
  body: string;
  coin?: string;
  sentiment: Sentiment;
  flagged: boolean;
  likes: number;
  likedByMe: boolean;
  mine: boolean;
  createdAt: string;
};

export type PollOption = { id: string; label: string; votes: number };
export type Poll = { id: string; question: string; options: PollOption[]; myVote?: string };

export const MAX_POST_LENGTH = 500;

/** Demo and live implement this. The backend decides spam flags, tiers and sentiment. */
export interface CommunityProvider {
  getFeed(token: string): Promise<Result<Post[]>>;
  createPost(token: string, input: { body: string; coin?: string }): Promise<Result<Post>>;
  toggleLike(token: string, postId: string): Promise<Result<Post>>;
  getPolls(token: string): Promise<Result<Poll[]>>;
  vote(token: string, pollId: string, optionId: string): Promise<Result<Poll>>;
}
