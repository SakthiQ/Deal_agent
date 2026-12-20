import type { AuditLine } from "../api/client";
import { NODES, NODE_LABELS, formatSeconds } from "../lib/format";

export function Progress({ runId, progress }: { runId: string; progress: AuditLine[] }) {
  const done = new Map(progress.map((p) => [p.node, p]));
  const next = NODES.find((n) => !done.has(n));
  return (
    <section className="sheet" aria-live="polite" aria-label="Review in progress">
      <h2 className="sheet-title">Reviewing the deal</h2>
      <p className="hint mono">{runId}</p>
      <ol className="steps">
        {NODES.map((n) => {
          const line = done.get(n);
          const state = line ? (line.status === "error" ? "failed" : "done") : n === next ? "active" : "waiting";
          return (
            <li key={n} className={`step step-${state}`}>
              <span className="step-name">{NODE_LABELS[n]}</span>
              <span className="step-note">
                {state === "done" && `Done in ${formatSeconds(line?.seconds)}, ${line?.llm_calls ?? 0} model calls`}
                {state === "failed" && "Failed. The review continues with this step marked for a person."}
                {state === "active" && "Working…"}
                {state === "waiting" && "Waiting"}
              </span>
            </li>
          );
        })}
      </ol>
      <p className="hint">The free model can take about a minute. This page updates by itself.</p>
    </section>
  );
}
