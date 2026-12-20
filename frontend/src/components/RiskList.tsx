import { priorityRank } from "../lib/format";
import type { RiskItem } from "../types/domain";
import { EvidenceQuote } from "./EvidenceQuote";

export function RiskList({ risks }: { risks: RiskItem[] }) {
  if (risks.length === 0) return <p className="empty">No risks were recorded for this deal.</p>;
  const sorted = [...risks].sort((a, b) => priorityRank(a.priority) - priorityRank(b.priority) || b.severity * b.likelihood - a.severity * a.likelihood);
  return (
    <ul className="ledger">
      {sorted.map((r) => (
        <li key={r.risk_id}>
          <details className={`rule prio-${(r.priority ?? "Low").toLowerCase()}`}>
            <summary>
              <span className="rule-id mono">{r.risk_id}</span>
              <span className="rule-title">{r.title}</span>
              <span className="pill pill-prio">{r.priority ?? "Low"}</span>
            </summary>
            <div className="rule-body">
              <p>{r.description}</p>
              <p className="hint">
                Severity {r.severity} of 5, likelihood {r.likelihood} of 5, score {r.score ?? r.severity * r.likelihood}. Category: {r.category}.
              </p>
              {r.mitigation && (
                <p>
                  <strong>Suggested action:</strong> {r.mitigation} {r.owner_role ? `(${r.owner_role})` : ""}
                </p>
              )}
              {(r.evidence ?? []).slice(0, 3).map((e) => (
                <EvidenceQuote key={`${e.chunk_id}-${e.quote.slice(0, 24)}`} item={e} />
              ))}
            </div>
          </details>
        </li>
      ))}
    </ul>
  );
}
