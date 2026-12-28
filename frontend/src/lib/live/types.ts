import type { Result } from "@/lib/data";
import type { Platform } from "./url";

export type Stream = {
  id: string;
  platform: Platform;
  title: string;
  channel?: string;
  url?: string;
  /** null means the status has not been checked */
  live: boolean | null;
  viewers?: number;
  coin?: string;
  sample?: boolean;
  mine?: boolean;
};

/** Live status and viewer counts must come from the platforms through the backend. */
export interface LiveProvider {
  getStreams(token: string): Promise<Result<Stream[]>>;
  addStream(token: string, input: { url: string; title?: string }): Promise<Result<Stream>>;
  removeStream(token: string, id: string): Promise<Result<{ id: string }>>;
}
