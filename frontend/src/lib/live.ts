import { createRealtimeClient, type RealtimeClient, type SealedLiveQuery } from "@neon/realtime/client";
import type { AuditLine, RunState } from "../api/client";

/** One row for each finished step, or a single row with no line before the first step. */
export interface LiveRow {
  run_id: string;
  state: RunState;
  step: number;
  line: AuditLine | null;
}

let client: RealtimeClient | undefined;

/** Watches one run through Neon Realtime. Returns a function that stops watching. */
export function watchRun(
  url: string,
  seal: () => Promise<SealedLiveQuery<LiveRow>>,
  onRows: (rows: readonly LiveRow[]) => void,
  onLost: () => void,
): () => void {
  client ??= createRealtimeClient({ url });
  const sub = client.subscribe<LiveRow>({ sealer: { seal } });
  sub.autoRenew(); // a sealed query lasts a minute
  sub.onChange((now) => {
    if (now.status === "live" && now.data?.length) onRows(now.data);
  });
  sub.onStateChange((now) => {
    if (now.status !== "live" && now.status !== "connecting") onLost();
    if (now.status === "error") client = undefined; // an error is final, so the next run starts afresh
  });
  return () => sub.unsubscribe();
}
