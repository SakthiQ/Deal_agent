import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type AuditLine, type Decisions } from "./api/client";
import type { Report } from "./types/domain";

export type ReviewState =
  | { phase: "idle" }
  | { phase: "loading"; label: string }
  | { phase: "running"; runId: string; progress: AuditLine[] }
  | { phase: "ready"; report: Report; source: string; runId?: string; decisions?: Decisions }
  | { phase: "error"; message: string };

const POLL_MS = 2500;
const POLL_LIVE_MS = 30_000; // a safety net while live updates are arriving

const messageOf = (e: unknown): string => (e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong.");

/** Loads a saved sample, an old run, or starts a new run and follows it until the report is ready. */
export function useReview(realtimeUrl?: string | null) {
  const [state, setState] = useState<ReviewState>({ phase: "idle" });
  const ticket = useRef(0); // a newer request makes older polls stop
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const stopLive = useRef<(() => void) | undefined>(undefined);

  const cancel = useCallback(() => {
    ticket.current += 1;
    stopLive.current?.();
    stopLive.current = undefined;
    clearTimeout(timer.current);
    return ticket.current;
  }, []);

  useEffect(
    () => () => {
      cancel();
    },
    [cancel],
  );

  const follow = useCallback(
    (runId: string, mine: number) => {
      let live = false;
      let watching = false;
      const watch = async (url: string) => {
        watching = true;
        try {
          const { watchRun } = await import("./lib/live");
          if (mine !== ticket.current) return;
          stopLive.current = watchRun(
            url,
            () => api.sealRun(runId),
            (rows) => {
              if (mine !== ticket.current) return;
              live = true;
              clearTimeout(timer.current);
              if (rows[0]!.state !== "running") return void tick(); // finished: fetch the report
              setState({ phase: "running", runId, progress: rows.flatMap((r) => (r.line ? [r.line] : [])) });
              timer.current = setTimeout(tick, POLL_LIVE_MS);
            },
            () => {
              if (mine !== ticket.current || !live) return;
              live = false; // back to asking every few seconds
              clearTimeout(timer.current);
              timer.current = setTimeout(tick, POLL_MS);
            },
          );
        } catch {
          /* polling is already running */
        }
      };
      const tick = async () => {
        try {
          const run = await api.getRun(runId);
          if (mine !== ticket.current) return;
          if (run.state === "running") {
            setState({ phase: "running", runId, progress: run.progress });
            clearTimeout(timer.current);
            timer.current = setTimeout(tick, live ? POLL_LIVE_MS : POLL_MS);
            if (realtimeUrl && !watching) void watch(realtimeUrl);
            return;
          }
          cancel();
          if (run.state === "done" && run.report) {
            setState({ phase: "ready", report: run.report, source: `Run ${runId}`, runId, decisions: run.decisions ?? {} });
          } else {
            setState({ phase: "error", message: run.error ?? "That run has no report. It may have been interrupted." });
          }
        } catch (e) {
          if (mine !== ticket.current) return;
          cancel();
          setState({ phase: "error", message: messageOf(e) });
        }
      };
      void tick();
    },
    [cancel, realtimeUrl],
  );

  const openSample = useCallback(async (name: string) => {
    const mine = cancel();
    setState({ phase: "loading", label: `Loading ${name}` });
    try {
      const report = await api.sampleReport(name);
      if (mine === ticket.current) setState({ phase: "ready", report, source: `Saved sample: ${name}` });
    } catch (e) {
      if (mine === ticket.current) setState({ phase: "error", message: messageOf(e) });
    }
  }, [cancel]);

  const openRun = useCallback(
    (runId: string) => {
      const mine = cancel();
      setState({ phase: "loading", label: `Loading run ${runId}` });
      follow(runId, mine);
    },
    [cancel, follow],
  );

  const startRun = useCallback(
    async (file: File, failInject: string, rules: File | null) => {
      const mine = cancel();
      setState({ phase: "loading", label: `Uploading ${file.name}` });
      try {
        const { run_id } = await api.startRun(file, failInject, rules);
        if (mine !== ticket.current) return;
        setState({ phase: "running", runId: run_id, progress: [] });
        follow(run_id, mine);
      } catch (e) {
        if (mine === ticket.current) setState({ phase: "error", message: messageOf(e) });
      }
    },
    [cancel, follow],
  );

  return { state, openSample, openRun, startRun };
}
