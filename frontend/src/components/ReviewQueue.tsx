import { TIER_LABELS } from "../lib/format";
import type { Escalation, ExecutiveSummary, Gap } from "../types/domain";
import { EvidenceQuote } from "./EvidenceQuote";

interface Props {
  escalations: Escalation[];
  gaps: Gap[];
  followUps: NonNullable<ExecutiveSummary["follow_ups"]>;
}

export function ReviewQueue({ escalations, gaps, followUps }: Props) {
  const sorted = [...escalations].sort((a, b) => a.tier - b.tier);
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
                    <span className="pill pill-tier">{TIER_LABELS[e.tier] ?? `Tier ${e.tier}`}</span>
                  </summary>
                  <div className="rule-body">
                    <p className="hint">Reason code: {e.reason_code}</p>
                    {(e.evidence ?? []).map((ev) => (
                      <EvidenceQuote key={`${ev.chunk_id}-${ev.quote.slice(0, 24)}`} item={ev} />
                    ))}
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
