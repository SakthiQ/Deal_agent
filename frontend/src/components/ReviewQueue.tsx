import type { Decision, Decisions } from "../api/client";
import { TIER_LABELS } from "../lib/format";
import type { Escalation, ExecutiveSummary, Gap } from "../types/domain";
import { DecisionForm, OUTCOME_LABELS } from "./DecisionForm";
import { EvidenceQuote } from "./EvidenceQuote";

interface Props {
  escalations: Escalation[];
  gaps: Gap[];
  followUps: NonNullable<ExecutiveSummary["follow_ups"]>;
  runId?: string;
  decisions: Decisions;
  onDecided: (d: Decision) => void;
}

export function ReviewQueue({ escalations, gaps, followUps, runId, decisions, onDecided }: Props) {
  const sorted = [...escalations].sort((a, b) => a.tier - b.tier);
  const settled = escalations.filter((e) => ["confirmed", "cleared"].includes(decisions[e.escalation_id]?.outcome ?? "")).length;
  return (
    <div className="stack-lg">
      <section>
        <h3>Follow-ups for the credit team</h3>
        {followUps.length === 0 ? (
          <p className="empty">Nothing to follow up.</p>
        ) : (
          <ol className="followups">
            {followUps.map((f) => (
              <li key={f.n}>
                {f.action} <span className="hint">({f.owner_role})</span>
              </li>
            ))}
          </ol>
        )}
      </section>
      <section>
        <h3>Items sent to a person</h3>
        {sorted.length > 0 && (
          <p className="hint queue-status" role="status">
            {runId
              ? `${settled} of ${sorted.length} settled. Decisions are saved beside the report, which is not changed.`
              : "This is a saved sample, so decisions cannot be recorded on it."}
          </p>
        )}
        {sorted.length === 0 ? (
          <p className="empty">Nothing was escalated.</p>
        ) : (
          <ul className="ledger">
            {sorted.map((e) => (
              <li key={e.escalation_id}>
                <details className="rule">
                  <summary>
                    <span className="rule-id mono">{e.target_ref}</span>
                    <span className="rule-title">{e.summary}</span>
                    <span className="pill pill-tier">
                      {decisions[e.escalation_id]
                        ? OUTCOME_LABELS[decisions[e.escalation_id]!.outcome]
                        : (TIER_LABELS[e.tier] ?? `Tier ${e.tier}`)}
                    </span>
                  </summary>
                  <div className="rule-body">
                    <p className="hint">Reason code: {e.reason_code}</p>
                    {(e.evidence ?? []).map((ev) => (
                      <EvidenceQuote key={`${ev.chunk_id}-${ev.quote.slice(0, 24)}`} item={ev} />
                    ))}
                    {runId && (
                      <DecisionForm
                        runId={runId}
                        escalationId={e.escalation_id}
                        current={decisions[e.escalation_id]}
                        onDecided={onDecided}
                      />
                    )}
                  </div>
                </details>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section>
        <h3>Information gaps</h3>
        {gaps.length === 0 ? (
          <p className="empty">No term was missing, ambiguous or conflicting.</p>
        ) : (
          <ul className="plain gaps">
            {gaps.map((g) => (
              <li key={g.gap_id}>
                <span className="pill pill-review">{g.kind}</span> <span className="mono">{g.term_id}</span>: {g.description}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
