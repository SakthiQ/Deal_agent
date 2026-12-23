import type { Report } from "../types/domain";

export interface Health {
  status: string;
  provider: string;
  model: string;
  accepts_uploads: boolean;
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

export const api = {
  health: () => request<Health>("/api/health"),
  samples: () => request<SampleInfo[]>("/api/samples"),
  sampleReport: (name: string) => request<Report>(`/api/samples/${encodeURIComponent(name)}/report`),
  policy: () => request<PolicyRule[]>("/api/policy"),
  listRuns: () => request<{ run_id: string }[]>("/api/runs"),
  getRun: (runId: string) => request<RunStatus>(`/api/runs/${encodeURIComponent(runId)}`),
  startRun: (file: File, failInject: string, rules: File | null = null) => {
    const form = new FormData();
    form.append("file", file);
    form.append("fail_inject", failInject);
    if (rules) form.append("rules", rules);
    return request<{ run_id: string }>("/api/runs", { method: "POST", body: form });
  },
  decide: (runId: string, escalationId: string, outcome: Outcome, note: string) =>
    request<Decision>(`/api/runs/${encodeURIComponent(runId)}/decisions/${encodeURIComponent(escalationId)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ outcome, note }),
    }),
};
