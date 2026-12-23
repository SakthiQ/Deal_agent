import type { SealedLiveQuery } from "@neon/realtime/client";
import type { LiveRow } from "../lib/live";
import type { Report } from "../types/domain";

export interface Health {
  status: string;
  provider: string;
  model: string;
  accepts_uploads: boolean;
  auth_url?: string | null;
  realtime_url?: string | null;
}
export interface SampleInfo {
  name: string;
  has_report: boolean;
}
export interface PolicyRule {
  id: string;
  title: string;
  category: string;
  severity_if_fail: string;
}
export interface AuditLine {
  ts: string;
  run_id: string;
  node: string;
  mode?: string | null;
  status: "ok" | "error";
  error?: string | null;
  seconds: number;
  llm_calls: number;
  input_tokens: number;
  output_tokens: number;
}
export interface RunInfo {
  run_id: string;
  state?: RunState;
}
export type RunState = "running" | "done" | "error" | "unknown";
export type Outcome = "confirmed" | "cleared" | "more_information";
export interface Decision {
  escalation_id: string;
  outcome: Outcome;
  note: string;
  decided_at: string;
  history: { outcome: Outcome; note: string; decided_at: string }[];
}
export type Decisions = Record<string, Decision>;
export interface RunStatus {
  run_id: string;
  state: RunState;
  error: string | null;
  progress: AuditLine[];
  report: Report | null;
  decisions?: Decisions;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

let tokenSource: () => Promise<string | null> = async () => null;
/** Where to get the signed-in person's token. Without one, calls are sent as they are. */
export const setTokenSource = (source: typeof tokenSource) => {
  tokenSource = source;
};

async function signed(init?: RequestInit): Promise<RequestInit | undefined> {
  const token = await tokenSource();
  return token ? { ...init, headers: { ...init?.headers, Authorization: `Bearer ${token}` } } : init;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, init);
  } catch {
    throw new ApiError("Can't reach the API. If you run it yourself, start it with: uv run uvicorn backend.main:app --port 8000", 0);
  }
  if (!res.ok) {
    let detail = `Request failed (${res.status}).`;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* keep the generic message */
    }
    throw new ApiError(detail, res.status);
  }
  return (await res.json()) as T;
}

/** A call about somebody's own runs. */
const personal = async <T>(path: string, init?: RequestInit) => request<T>(path, await signed(init));

export const api = {
  health: () => request<Health>("/api/health"),
  samples: () => request<SampleInfo[]>("/api/samples"),
  sampleReport: (name: string) => request<Report>(`/api/samples/${encodeURIComponent(name)}/report`),
  policy: () => request<PolicyRule[]>("/api/policy"),
  listRuns: () => personal<RunInfo[]>("/api/runs"),
  getRun: (runId: string) => personal<RunStatus>(`/api/runs/${encodeURIComponent(runId)}`),
  sealRun: (runId: string) =>
    personal<SealedLiveQuery<LiveRow>>(`/api/runs/${encodeURIComponent(runId)}/live`, { method: "POST" }),
  startRun: (file: File, failInject: string, rules: File | null = null) => {
    const form = new FormData();
    form.append("file", file);
    form.append("fail_inject", failInject);
    if (rules) form.append("rules", rules);
    return personal<{ run_id: string }>("/api/runs", { method: "POST", body: form });
  },
  decide: (runId: string, escalationId: string, outcome: Outcome, note: string) =>
    personal<Decision>(`/api/runs/${encodeURIComponent(runId)}/decisions/${encodeURIComponent(escalationId)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ outcome, note }),
    }),
};
