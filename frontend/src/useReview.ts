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

const messageOf = (e: unknown): string => (e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong.");

/** Loads a saved sample, an old run, or starts a new run and follows it until the report is ready. */
export function useReview() {
  const [state, setState] = useState<ReviewState>({ phase: "idle" });
  const ticket = useRef(0); // a newer request makes older polls stop
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const cancel = useCallback(() => {
    ticket.current += 1;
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
      const tick = async () => {
        try {
          const run = await api.getRun(runId);
          if (mine !== ticket.current) return;
          if (run.state === "running") {
            setState({ phase: "running", runId, progress: run.progress });
            timer.current = setTimeout(tick, POLL_MS);
          } else if (run.state === "done" && run.report) {
            setState({ phase: "ready", report: run.report, source: `Run ${runId}`, runId, decisions: run.decisions ?? {} });
          } else {
            setState({ phase: "error", message: run.error ?? "That run has no report. It may have been interrupted." });
          }
        } catch (e) {
          if (mine === ticket.current) setState({ phase: "error", message: messageOf(e) });
        }
      };
      void tick();
    },
    [],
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
